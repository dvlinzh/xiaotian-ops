"""Agent 观察窗的数据来源。

两类数据：

- **进行中**：``run_chat`` 开始时登记、每个节点进出时更新，按会话存在进程内存里。
  只用于「现在正在做什么」，进程重启即清空；读不到就回退到轨迹回放。
- **已完成 / 失败**：读该会话最后一条 ``AgentTrace``（节点耗时在 ``reply_meta.debug.nodes``）
  或失败事件 ``turn_failed`` 里留存的节点快照。

本模块只做数据整形，不判断权限、不写库；状态与文案由前端按 ``status`` 渲染。
"""

from __future__ import annotations

import threading
from datetime import datetime, timezone
from time import perf_counter

# 观察窗固定的五步。节点名到步骤的归并只在这里发生，
# 客服看到的永远是这五步，不需要认识 safety / fast_retrieve 这类技术名。
STAGES: tuple[tuple[str, str], ...] = (
    ("safety", "安全检查"),
    ("understand", "理解诉求"),
    ("tool", "查订单"),
    ("verify", "核对规则"),
    ("reply", "生成回复"),
)
STAGE_LABELS = dict(STAGES)

NODE_STAGE = {
    "safety": "safety",
    "route": "understand",
    "fast_retrieve": "understand",
    "fast_guard": "understand",
    "think": "understand",
    "act": "tool",
    "verify": "verify",
    "respond": "reply",
    "handoff": "reply",
    # 旧图的节点名：历史会话的轨迹仍按这几档归并，别让老会话没东西可看。
    "安全": "safety",
    "理解": "understand",
    "改写": "understand",
    "分流": "understand",
    "规划": "understand",
    "检索": "understand",
    "执行": "tool",
    "核对": "verify",
    "生成": "reply",
}

# 工具名 → 客服看得懂的动作。未登记的新工具退回「调用工具」。
TOOL_LABELS = {
    "get_order": "查订单",
    "list_orders": "找订单",
    "get_product": "查产品",
    "quote_refund": "算退款",
    "check_availability": "查余位",
    "get_ticket_status": "查工单",
    "search_knowledge": "查制度",
    "create_refund_ticket": "提交退款",
    "cancel_refund_ticket": "撤回退款",
    "search_products": "找产品",
}


def tool_label(tool: str) -> str:
    return TOOL_LABELS.get(tool or "", "调用工具")


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


_lock = threading.Lock()
_live: dict[str, dict] = {}


# --- 进行中：写 ---


def begin(session_id: str, *, message: str = "") -> None:
    with _lock:
        _live[session_id] = {
            "session_id": session_id,
            "message": message,
            "started": perf_counter(),
            "started_at": _now_iso(),
            "current": "",
            "current_started": 0.0,
            "current_tool": "",
            "current_args": {},
            "stages": {},
            "tool": "",
            "tool_ok": None,
        }


def node_started(session_id: str | None, name: str) -> None:
    if not session_id:
        return
    with _lock:
        live = _live.get(session_id)
        if live is None:
            return
        live["current"] = name
        live["current_started"] = perf_counter()
        stage = NODE_STAGE.get(name)
        if stage and stage not in live["stages"]:
            live["stages"][stage] = {"ms": 0.0, "runs": 0}


def note_tool(session_id: str | None, *, tool: str, args: dict | None = None) -> None:
    """act 节点开始前记下这次要调的工具，用来说明「正在做什么」。"""
    if not session_id:
        return
    with _lock:
        live = _live.get(session_id)
        if live is None:
            return
        live["current_tool"] = tool or ""
        live["current_args"] = dict(args or {})


def node_finished(
    session_id: str | None,
    name: str,
    ms: float,
    *,
    tool: str = "",
    ok: bool | None = None,
) -> None:
    if not session_id:
        return
    with _lock:
        live = _live.get(session_id)
        if live is None:
            return
        stage = NODE_STAGE.get(name)
        if stage:
            entry = live["stages"].setdefault(stage, {"ms": 0.0, "runs": 0})
            entry["ms"] += float(ms or 0)
            entry["runs"] += 1
        if tool:
            live["tool"] = tool
            live["tool_ok"] = ok
        live["current"] = ""
        live["current_started"] = 0.0


def fail(session_id: str, *, error: str) -> dict:
    """本轮抛异常：把当前进度取出来交给调用方落事件，并清掉内存态。"""
    with _lock:
        live = _live.pop(session_id, None) or {}
        # 卡住的那个节点没跑完，也把它已经花掉的时间记上，别显示 0 秒。
        stage_key = NODE_STAGE.get(live.get("current") or "", "")
        started = live.get("current_started")
        if stage_key and started:
            entry = live["stages"].setdefault(stage_key, {"ms": 0.0, "runs": 0})
            entry["ms"] += (perf_counter() - started) * 1000
            entry["runs"] = max(1, entry["runs"])
    nodes = []
    for key, _label in STAGES:
        entry = (live.get("stages") or {}).get(key)
        if entry:
            nodes.append({"stage": key, "ms": round(entry["ms"], 1), "runs": entry["runs"]})
    return {
        "error": (error or "内部错误")[:200],
        "nodes": nodes,
        "failed_node": live.get("current") or "",
        "failed_stage": NODE_STAGE.get(live.get("current") or "", ""),
        "tool": live.get("current_tool") or live.get("tool") or "",
        "message": live.get("message") or "",
        "started_at": live.get("started_at") or _now_iso(),
    }


def end(session_id: str) -> None:
    with _lock:
        _live.pop(session_id, None)


def live_of(session_id: str) -> dict | None:
    with _lock:
        live = _live.get(session_id)
        if live is None:
            return None
        stages = {key: dict(value) for key, value in live["stages"].items()}
        return {
            "started_at": live["started_at"],
            "elapsed_ms": round((perf_counter() - live["started"]) * 1000),
            "current": live["current"],
            "current_tool": live["current_tool"],
            "current_args": dict(live["current_args"]),
            "stages": stages,
            "tool": live["tool"],
            "tool_ok": live["tool_ok"],
        }


# --- 已完成：步骤整形 ---


def stages_from_nodes(nodes: list[dict]) -> list[dict]:
    """把节点耗时归并成五步。

    两种来源：轨迹里的 ``{"name": "safety", "ms": ...}``，以及失败事件里
    ``fail()`` 存下的 ``{"stage": "safety", "ms": ...}``。
    """
    totals: dict[str, float] = {}
    runs: dict[str, int] = {}
    for node in nodes or []:
        if not isinstance(node, dict):
            continue
        stage = node.get("stage") or NODE_STAGE.get(str(node.get("name") or ""))
        if stage not in STAGE_LABELS:
            continue
        try:
            ms = float(node.get("ms") or 0)
        except (TypeError, ValueError):
            ms = 0.0
        totals[stage] = totals.get(stage, 0.0) + ms
        runs[stage] = runs.get(stage, 0) + int(node.get("runs") or 1)
    return [
        {"key": key, "label": label, "ms": round(totals.get(key, 0.0), 1), "runs": runs.get(key, 0)}
        for key, label in STAGES
        if runs.get(key)
    ]


def stages_from_events(events: list[dict]) -> list[dict]:
    """没有轨迹时退回审计事件：只按事件类型出步骤，不带耗时。"""
    order = ["safety", "understand", "tool", "verify", "reply"]
    seen: dict[str, int] = {}
    for event in events or []:
        kind = str(event.get("type") or "")
        if kind == "screening":
            seen["safety"] = seen.get("safety", 0) + 1
        elif kind in ("route_decision", "think_decision"):
            seen["understand"] = seen.get("understand", 0) + 1
        elif kind in ("tool_call", "tool_result"):
            seen["tool"] = seen.get("tool", 0) + 1
        elif kind == "verify":
            seen["verify"] = seen.get("verify", 0) + 1
        elif kind in ("respond", "handoff"):
            seen["reply"] = seen.get("reply", 0) + 1
    return [
        {"key": key, "label": STAGE_LABELS[key], "ms": 0.0, "runs": seen[key]}
        for key in order
        if seen.get(key)
    ]


def _fmt_seconds(ms: float) -> str:
    return f"{ms / 1000:.1f}".rstrip("0").rstrip(".")


def current_text(name: str, tool: str, args: dict) -> str:
    """「正在做什么」的一句话：动作 + 这次操作的对象。"""
    label = STAGE_LABELS.get(NODE_STAGE.get(name, ""), "") or ""
    if name == "act":
        label = tool_label(tool)
        target = ""
        for key in ("order_no", "phone", "product_id", "date", "query", "ticket_no"):
            value = (args or {}).get(key)
            if value:
                target = str(value)
                break
        return f"{label}：{target}" if target else label
    if name in ("route", "fast_retrieve", "fast_guard"):
        return "读懂顾客这句话要办什么"
    if name == "think":
        return "决定下一步要不要查、要不要转人"
    if name == "verify":
        return "拿回复和制度、事实逐条核对"
    if name == "safety":
        return "先过一遍安全与合规筛查"
    if name == "respond":
        return "组织成顾客能看懂的回复"
    if name == "handoff":
        return "整理交接信息，转给人工"
    return label or "处理中"


def build_activity(
    *,
    session,
    messages: list,
    agent_events: list,
    traces: list,
    active_task,
    pending_reason: str,
    waiting_seconds: int,
    read_only: bool,
) -> dict:
    """组装观察窗需要的全部字段；不抛错，缺数据就降级成空态。"""
    mode = getattr(session, "handling_mode", "") or ""
    last_bot = next((m for m in reversed(messages) if m.role == "bot"), None)
    last_user = next((m for m in reversed(messages) if m.role == "user"), None)
    last_bot_id = last_bot.id if last_bot else 0

    failed_event = None
    for event in reversed(agent_events):
        if event.type == "turn_failed":
            payload = event.payload or {}
            if int(payload.get("message_id") or 0) > last_bot_id:
                failed_event = event
            break

    live = live_of(session.session_id) if mode == "ai" else None
    last_trace = traces[-1] if traces else None
    debug = ((last_trace.reply_meta or {}).get("debug") if last_trace else None) or {}
    trace_nodes = debug.get("nodes") or []

    if mode == "closed":
        status = "closed"
    elif live is not None:
        status = "running"
    elif failed_event is not None:
        status = "failed"
    elif mode == "waiting_human":
        status = "waiting"
    elif last_user is not None and (last_bot_id == 0 or last_user.id > last_bot_id):
        # 顾客说完、AI 还没回：可能刚发来，也可能上一轮就被打断了。
        status = "queued"
    elif last_bot_id:
        status = "done"
    else:
        status = "empty"

    # 场景与把握度只对「已经跑完的那一轮」有意义；进行中/排队中挂在卡片上
    # 会拿上一轮的数字冒充这一轮，宁可不显示。
    replay = status in ("waiting", "done", "closed")

    # 五步：进行中读内存，失败读事件快照，其余读最后一条轨迹。
    if status == "running":
        raw = [{"key": key, "ms": value["ms"], "runs": value["runs"], "label": STAGE_LABELS[key]}
               for key, value in live["stages"].items()]
        stages = [
            {"key": key, "label": label, "ms": next((s["ms"] for s in raw if s["key"] == key), 0.0),
             "runs": next((s["runs"] for s in raw if s["key"] == key), 0), "state": "todo"}
            for key, label in STAGES
        ]
        current_stage = NODE_STAGE.get(live["current"] or "", "")
        if not current_stage and raw:
            current_stage = raw[-1]["key"]
        for stage in stages:
            if stage["key"] == current_stage:
                stage["state"] = "active"
            elif stage["runs"]:
                stage["state"] = "done"
    elif status == "failed":
        payload = failed_event.payload or {}
        base = stages_from_nodes(payload.get("nodes") or [])
        failed_stage = str(payload.get("failed_stage") or "")
        if not failed_stage:
            # 没记到具体节点时，把最后一个有数据的步骤标成失败，别空着。
            failed_stage = base[-1]["key"] if base else ""
        stages = []
        for key, label in STAGES:
            entry = next((item for item in base if item["key"] == key), None)
            if key == failed_stage:
                state = "failed"
            elif entry is not None:
                state = "done"
            else:
                state = "todo"
            stages.append(
                {
                    "key": key,
                    "label": label,
                    "ms": entry["ms"] if entry else 0.0,
                    "runs": entry["runs"] if entry else 0,
                    "state": state,
                }
            )
    elif status in ("waiting", "done", "closed"):
        base = stages_from_nodes(trace_nodes) or stages_from_events(
            [
                {
                    "type": event.type,
                    "payload": event.payload,
                }
                for event in agent_events
            ]
        )
        stages = [
            {
                "key": key,
                "label": next((item["label"] for item in base if item["key"] == key), label),
                "ms": next((item["ms"] for item in base if item["key"] == key), 0.0),
                "runs": next((item["runs"] for item in base if item["key"] == key), 0),
                "state": "done" if any(item["key"] == key for item in base) else "todo",
            }
            for key, label in STAGES
        ]
        if not base:
            # 一帧数据都没有就别摆五个空步骤，空着比假装强。
            stages = []
    else:
        stages = []

    # 第三步按实际调过的工具改名：调的是查制度就别写「查订单」。
    last_tool = ""
    if status == "running" and live:
        last_tool = str(live.get("tool") or live.get("current_tool") or "")
    elif status == "failed":
        last_tool = str((failed_event.payload or {}).get("tool") or "")
    elif replay:
        for event in debug.get("events") or []:
            if str(event.get("type") or "") == "tool_call":
                last_tool = str((event.get("payload") or {}).get("tool") or "")
    if last_tool:
        for stage in stages:
            if stage["key"] == "tool":
                stage["label"] = tool_label(last_tool)

    if replay:
        # 回放只留真跑过的步骤，不用「未执行」占位；进行中才需要看还剩几步。
        stages = [stage for stage in stages if stage["state"] in ("done", "active", "failed")]

    total_steps = len(stages)
    current_index = len([stage for stage in stages if stage["state"] == "done"])
    active = next((stage for stage in stages if stage["state"] == "active"), None)
    if active is not None:
        current_index = stages.index(active) + 1
    elif status == "failed":
        failed_step = next(
            (stage for stage in stages if stage["state"] == "failed"), None
        )
        if failed_step is not None:
            current_index = stages.index(failed_step) + 1

    total_ms = round(sum(stage["ms"] for stage in stages), 1)
    elapsed_ms = int(live["elapsed_ms"]) if status == "running" and live else int(total_ms)

    waited = int(waiting_seconds or 0)
    if status == "queued" and last_user is not None and last_user.created_at:
        try:
            # 库里存的是本地时间，别拿 utcnow 相减，否则永远是 0。
            waited = max(0, int((datetime.now() - last_user.created_at).total_seconds()))
        except (TypeError, ValueError):
            waited = 0

    goal = (active_task.goal or "").strip() if active_task is not None else ""
    goal_source = "task"
    if not goal:
        goal = (getattr(session, "request_summary", "") or "").strip()
        goal_source = "request"
    if not goal and last_user is not None:
        # 还没跑出任务、也没写诉求时，直接把顾客这句话当诉求，别让卡片空着。
        goal = (last_user.content or "").strip()[:80]
        goal_source = "request"

    # 场景与把握度只对「已经跑完的那一轮」有意义。
    scene = ""
    if replay and last_trace is not None and last_trace.scenario:
        scene = str(last_trace.scenario)
    elif active_task is not None and getattr(active_task, "scenario", ""):
        scene = str(active_task.scenario)

    confidence = None
    if replay and last_trace is not None and last_trace.confidence is not None:
        try:
            confidence = int(round(float(last_trace.confidence) * 100))
        except (TypeError, ValueError):
            confidence = None

    note = None
    if status == "failed":
        payload = failed_event.payload or {}
        failed_stage = str(payload.get("failed_stage") or "")
        label = STAGE_LABELS.get(failed_stage, "执行")
        note = {
            "kind": "danger",
            "title": "失败原因",
            "text": f"第 {current_index} 步「{label}」没有跑完：{payload.get('error') or '内部错误'}",
            "hint": "可以直接重试这一轮，也可以转人工接手。",
        }
    elif status == "waiting" and pending_reason:
        note = {
            "kind": "warn",
            "title": "卡在这里",
            "text": pending_reason,
            "hint": "确认情况后再决定要不要回复顾客。",
        }

    current = None
    if status == "running" and live:
        text = current_text(live["current"], live["current_tool"], live["current_args"])
        stage_key = NODE_STAGE.get(live["current"] or "", "")
        entry = (live["stages"] or {}).get(stage_key) if stage_key else None
        current = {"text": text, "ms": round(entry["ms"], 1) if entry else 0}

    return {
        "status": status,
        "mode": mode,
        "goal": goal,
        "goal_source": goal_source,
        "scene": scene,
        "confidence": confidence,
        "steps": stages,
        "total_steps": total_steps,
        "current_index": current_index,
        "elapsed_ms": elapsed_ms,
        "waited_seconds": waited,
        "current": current,
        "note": note,
        "turn_elapsed_text": _fmt_seconds(total_ms),
        "can_retry": status == "failed" and mode != "closed" and not read_only,
        "can_takeover": status in ("running", "queued", "waiting", "failed", "done", "empty")
        and mode not in ("closed", "human")
        and not read_only,
        "read_only": bool(read_only),
    }
