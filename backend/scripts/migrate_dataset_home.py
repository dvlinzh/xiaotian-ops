"""dataset 化搬家（幂等）：一场景一集 + 标签，对齐 LangSmith。

    cd backend && ../.venv/Scripts/python.exe scripts/migrate_dataset_home.py

- 数据集：7 个旧分组（eval_dataset_splits）里 5 个转正进 eval_datasets
  （退款 / 改期 / 售前 / 查单开票 / 安全对抗），S-NOPROMISE、S-NOFALSE 降级为标签；
  G-MAIN 容器退役，eval_dataset_splits 整表删除。
- 用例：split_ids → 一例一集（dataset_id=家，按 HOME_PRIORITY 认领）+ tags
  （非家归属按名称降级为标签，与既有标签合并），随后删 split_ids 列。
- 评估器：split_ids 列改名 dataset_ids，值里的横切归属舍弃。
- 幂等：列/表/行已迁移的跳过，跑两次第二次零变更。
"""
from __future__ import annotations

import json
import sqlite3
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.eval_engine.contracts import (  # noqa: E402
    DATASETS,
    DATASET_IDS,
    HOME_PRIORITY,
    SPLIT_NAME_MAP,
)

DB_PATH = Path(__file__).resolve().parents[1] / "data" / "app.db"


def _columns(conn: sqlite3.Connection, table: str) -> set[str]:
    return {row[1] for row in conn.execute(f"PRAGMA table_info({table})")}


def _tables(conn: sqlite3.Connection) -> set[str]:
    return {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}


def migrate(db_path: Path = DB_PATH) -> dict:
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    result = {"datasets": 0, "examples": 0, "evaluators": 0, "dropped": []}
    try:
        tables = _tables(conn)
        # 1. 旧分组名表（转正后删表）；没有就用契约里的名字。
        names = dict(SPLIT_NAME_MAP)
        if "eval_dataset_splits" in tables:
            for row in conn.execute("SELECT id, name FROM eval_dataset_splits"):
                names.setdefault(str(row["id"]), str(row["name"]))

        # 2. 5 个数据集进 eval_datasets（G-MAIN 等旧行先留着，等用例搬完再删）。
        have = {str(row["id"]) for row in conn.execute("SELECT id FROM eval_datasets")}
        for index, item in enumerate(DATASETS):
            if item["id"] in have:
                continue
            conn.execute(
                "INSERT INTO eval_datasets (id, name, description, revision, created_at, updated_at) "
                "VALUES (?, ?, '', 1, datetime('now', ?), datetime('now', ?))",
                (item["id"], item["name"], f"-{len(DATASETS) - index} minutes", "0 minutes"),
            )
            result["datasets"] += 1

        # 3. 用例归家 + 标签降级。
        if "eval_examples" in tables and "split_ids" in _columns(conn, "eval_examples"):
            for row in conn.execute("SELECT id, dataset_id, split_ids, tags FROM eval_examples"):
                old_splits = [str(s) for s in (json.loads(row["split_ids"] or "[]") if isinstance(row["split_ids"], str) else (row["split_ids"] or []))]
                old_tags = [str(t) for t in (json.loads(row["tags"] or "[]") if isinstance(row["tags"], str) else (row["tags"] or []))]
                home = next((sid for sid in HOME_PRIORITY if sid in old_splits), "")
                if not home:
                    current = str(row["dataset_id"] or "")
                    # 没挂过旧分组的：自建集里的留原地，G-MAIN/空的给个家。
                    home = current if current and current != "G-MAIN" else DATASET_IDS[0]
                tags = list(old_tags)
                for sid in old_splits:
                    if sid == home:
                        continue
                    label = names.get(sid, sid)
                    if label not in tags:
                        tags.append(label)
                conn.execute(
                    "UPDATE eval_examples SET dataset_id = ?, tags = ? WHERE id = ?",
                    (home, json.dumps(tags, ensure_ascii=False), row["id"]),
                )
                result["examples"] += 1
            conn.execute("ALTER TABLE eval_examples DROP COLUMN split_ids")
            result["dropped"].append("eval_examples.split_ids")

        # 4. 评估器列改名 + 横切归属舍弃。
        if "eval_evaluators" in tables:
            cols = _columns(conn, "eval_evaluators")
            if "split_ids" in cols and "dataset_ids" not in cols:
                conn.execute("ALTER TABLE eval_evaluators RENAME COLUMN split_ids TO dataset_ids")
                cols = _columns(conn, "eval_evaluators")
            elif "split_ids" in cols:
                conn.execute("UPDATE eval_evaluators SET dataset_ids = split_ids WHERE dataset_ids IS NULL OR dataset_ids = '[]'")
                conn.execute("ALTER TABLE eval_evaluators DROP COLUMN split_ids")
                result["dropped"].append("eval_evaluators.split_ids")
            for row in conn.execute("SELECT id, dataset_ids FROM eval_evaluators"):
                raw = row["dataset_ids"]
                values = [str(v) for v in (json.loads(raw or "[]") if isinstance(raw, str) else (raw or []))]
                mapped = [sid for sid in dict.fromkeys(values) if sid in DATASET_IDS]
                if mapped != values:
                    conn.execute(
                        "UPDATE eval_evaluators SET dataset_ids = ? WHERE id = ?",
                        (json.dumps(mapped, ensure_ascii=False), row["id"]),
                    )
                    result["evaluators"] += 1

        # 5. 容器 G-MAIN 退役、旧分组表删除（自建数据集留着，用户自己管）。
        conn.execute("DELETE FROM eval_datasets WHERE id = 'G-MAIN'")
        if "eval_dataset_splits" in tables:
            conn.execute("DROP TABLE eval_dataset_splits")
            result["dropped"].append("eval_dataset_splits")
        conn.commit()
    finally:
        conn.close()
    return result


if __name__ == "__main__":
    print(migrate())
