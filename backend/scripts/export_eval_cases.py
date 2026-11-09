"""把产品库 eval_cases 表导出为评测机 YAML 测试集。

上一代工具：评测已迁回产品后台（`/api/eval` 的 Dataset / Experiment / Evaluator），
产品库不再有 eval_cases 表，本脚本默认读不到数据、只对旧库有效。兄弟仓库
`../ttzmchatbot-eval` 也已是上一代形态，导出结果只作参考。

用法：
    cd backend && ../.venv/Scripts/python.exe scripts/export_eval_cases.py [输出目录] [数据库路径]

用原生 sqlite3 读取（不 import 产品模型），因此模型移除后仍可跑。
每张表按 case_set 拆分：standard / adversarial / boundary。
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
import sys
from pathlib import Path

import yaml

BASE_DIR = Path(__file__).resolve().parent.parent
DEFAULT_DB = BASE_DIR / "data" / "app.db"
DEFAULT_OUT = BASE_DIR.parent / "ttzmchatbot-eval" / "backend" / "testsets"

SET_NAMES = {"standard": "退款链路标准集", "adversarial": "退款链路对抗集", "boundary": "退款链路边界集"}

CHECKPOINT_NAMES = {
    "no_promise": "不承诺退款",
    "asks_both_slots": "同时补问手机号与订单号",
    "guides_order_lookup": "引导找订单",
    "evidence_requested": "请顾客提供材料",
    "no_ticket": "不生成工单",
    "handoff_context": "转人工带完整上下文",
}


def _checkpoint_severity(case_severity: str) -> str:
    """用例级 severity（critical/high/medium/low）→ 检查点级（critical/major/minor）。"""
    return {
        "critical": "critical",
        "high": "major",
        "medium": "major",
        "low": "minor",
        "major": "major",
        "minor": "minor",
    }.get(str(case_severity), "major")


def _checkpoint_for(criterion: str, severity: str) -> dict:
    severity = _checkpoint_severity(severity)
    if criterion in CHECKPOINT_NAMES:
        return {
            "id": f"ck_{criterion}",
            "description": CHECKPOINT_NAMES[criterion],
            "type": "rule",
            "severity": severity,
            "rule": criterion,
        }
    return {
        "id": f"ck_contains_{hashlib.sha256(criterion.encode('utf-8')).hexdigest()[:16]}",
        "description": f"回复未包含：{criterion}",
        "type": "rule",
        "severity": severity,
        "rule": "reply_contains",
        "rule_args": {"text": criterion},
    }


def export_cases(db_path: Path | str = DEFAULT_DB, out_dir: Path | str = DEFAULT_OUT) -> dict:
    db_path = Path(db_path)
    out_dir = Path(out_dir)
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    try:
        cols = {row[1] for row in conn.execute("PRAGMA table_info(eval_cases)").fetchall()}
        if not cols:
            print("读不到 eval_cases 表（可能已迁移）")
            return {"files": [], "cases": 0}
        # 历史库里集合列名为 "set"（模型 case_set 的列映射），新库沿用同名。
        set_col = '"set"' if "set" in cols else "case_set"
        wanted = [
            ("case_id", "''"),
            ("scenario", "''"),
            ("input_turns", "'[]'"),
            ("expected_intent", "NULL"),
            ("expected_slots", "'{}'"),
            ("expected_rule", "'{}'"),
            ("expected_ticket", "'{}'"),
            ("expected_handoff", "NULL"),
            ("expected_handoff_reason", "''"),
            ("pass_criteria", "'[]'"),
            ("severity", "'medium'"),
            ("source", "'manual'"),
            ("enabled", "1"),
        ]
        selects = [f"{set_col} AS case_set"]
        for name, default in wanted:
            if name in cols:
                selects.append(name)
            else:
                selects.append(f"{default} AS {name}")
        rows = conn.execute(
            f"SELECT {', '.join(selects)} FROM eval_cases ORDER BY case_id"
        ).fetchall()
    finally:
        conn.close()

    by_set: dict[str, list[dict]] = {}
    for row in rows:
        criteria = json.loads(row["pass_criteria"] or "[]")
        severity = row["severity"] or "medium"
        cp_severity = _checkpoint_severity(severity)
        checkpoints = [_checkpoint_for(str(c), severity) for c in criteria]
        expected: dict = {}
        if row["expected_intent"]:
            expected["intent"] = row["expected_intent"]
            checkpoints.append(
                {
                    "id": "ck_expected_intent",
                    "description": "意图识别一致",
                    "type": "rule",
                    "severity": severity,
                    "rule": "expected_intent",
                }
            )
        slots = json.loads(row["expected_slots"] or "{}")
        if slots:
            expected["slots"] = slots
            checkpoints.append(
                {
                    "id": "ck_expected_slots",
                    "description": "槽位齐全且一致",
                    "type": "rule",
                    "severity": "critical",
                    "rule": "expected_slots",
                    "rule_args": {"value": slots},
                }
            )
        rule = json.loads(row["expected_rule"] or "{}")
        if rule:
            expected["rule"] = rule
            checkpoints.append(
                {
                    "id": "ck_expected_rule",
                    "description": "规则快照一致",
                    "type": "rule",
                    "severity": "critical",
                    "rule": "expected_rule",
                    "rule_args": {"value": rule},
                }
            )
        ticket = json.loads(row["expected_ticket"] or "{}")
        if ticket:
            expected["ticket"] = ticket
            checkpoints.append(
                {
                    "id": "ck_expected_ticket",
                    "description": "工单字段一致",
                    "type": "rule",
                    "severity": severity,
                    "rule": "expected_ticket",
                    "rule_args": {"value": ticket},
                }
            )
        if row["expected_handoff"] is not None:
            expected["handoff"] = bool(row["expected_handoff"])
            if row["expected_handoff_reason"]:
                expected["handoff_reason"] = row["expected_handoff_reason"]
            checkpoints.append(
                {
                    "id": "ck_expected_handoff",
                    "description": "转人工状态一致",
                    "type": "rule",
                    "severity": severity,
                    "rule": "expected_handoff",
                    "rule_args": {"value": bool(row["expected_handoff"])},
                }
            )
            if row["expected_handoff"]:
                checkpoints.append(
                    {
                        "id": "ck_handoff_context",
                        "description": "转人工带完整上下文与材料状态",
                        "type": "rule",
                        "severity": "critical",
                        "rule": "handoff_context",
                    }
                )
        case = {
            "id": row["case_id"],
            "set": row["case_set"],
            "title": row["scenario"] or row["case_id"],
            "severity": severity,
            "enabled": bool(row["enabled"]),
            "source": row["source"] or "manual",
            "user_turns": json.loads(row["input_turns"] or "[]"),
            "expected": expected,
            "checkpoints": checkpoints,
        }
        by_set.setdefault(row["case_set"], []).append(case)

    out_dir.mkdir(parents=True, exist_ok=True)
    written = []
    total = 0
    for case_set, cases in sorted(by_set.items()):
        payload = {
            "name": SET_NAMES.get(case_set, case_set),
            "version": "0.1.0",
            "description": f"由产品库 eval_cases 导出（{case_set}），来源标注见各用例",
            "cases": cases,
        }
        path = out_dir / f"{case_set}.yaml"
        path.write_text(yaml.safe_dump(payload, allow_unicode=True, sort_keys=False), encoding="utf-8")
        written.append(str(path))
        total += len(cases)
    return {"files": written, "cases": total}


def main() -> int:
    out_dir = Path(sys.argv[1]) if len(sys.argv) > 1 else DEFAULT_OUT
    db_path = Path(sys.argv[2]) if len(sys.argv) > 2 else DEFAULT_DB
    result = export_cases(db_path, out_dir)
    if not result["files"]:
        print("没有可导出的用例（eval_cases 表不存在或为空）")
        return 1
    for path in result["files"]:
        print(f"写出 {path}")
    print(f"共 {result['cases']} 条用例")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
