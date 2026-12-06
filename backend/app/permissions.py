"""按人配权限：功能清单 + 三级权限 + 默认矩阵。

级别只有三种：
  edit  可编辑（能看能改）
  view  仅可见（能看，不能改）
  缺失  无权限（连菜单都不出现）

两条硬规则（不是配置项，代码里写死）：
  1. 只读功能没有 edit 这一档：传进来 edit 一律降成 view。
     天生只能看的东西挂个「编辑」开关，等于给用户一个假选项。
  2. 系统必需功能按角色锁死：给了角色就一定是 edit，前端不给关、后端也不接受删。
     典型是开发者的「账号与权限」——它管着所有权限，它自己不能被权限关掉。

账号默认按角色给一套，之后可以在「账号与权限」里单独调某个人。
"""

from __future__ import annotations

EDIT = "edit"
VIEW = "view"
LEVELS = (EDIT, VIEW)

# 功能清单：菜单按这个顺序渲染，权限页也按这个顺序出列。
# writable=False 的功能只有「无 / 查看」两档。
FEATURES = [
    {"key": "overview", "label": "数据看板", "writable": False},
    {"key": "customer", "label": "顾客端", "writable": True},
    {"key": "workbench", "label": "工作台", "writable": True},
    {"key": "sessions", "label": "会话规则", "writable": True},
    {"key": "orders", "label": "订单", "writable": True},
    {"key": "knowledge", "label": "知识库", "writable": False},
    {"key": "knowledge_admin", "label": "知识库管理", "writable": True},
    {"key": "observe", "label": "历史会话", "writable": False},
    {"key": "diagnosis", "label": "会话问题诊断", "writable": True},
    # 信号管理：运营主管维护信号目录、阈值、词表和启停；命中后自动进诊断。
    {"key": "signals", "label": "信号管理", "writable": True},
    # 动作型权限：没有独立页面，只管「能不能把诊断结果转成评测用例」。
    {"key": "diagnosis_eval", "label": "加入评测集", "writable": True},
    {"key": "evaluation", "label": "评测体系", "writable": True},
    # 发布管理：配置上线的唯一入口；默认只给开发者编辑，主管只读。
    {"key": "release", "label": "发布管理", "writable": True},
    # 外部接口：飞书与企业微信客服的凭证、回调、调用流水；主管默认只读。
    {"key": "integrations", "label": "外部接口", "writable": True},
    {"key": "developer_tools", "label": "开发者后台", "writable": True},
    # 问题反馈：系统和 Agent 的问题/建议统一进开发者后台，只给开发者。
    {"key": "feedback", "label": "问题反馈", "writable": True},
    {"key": "config", "label": "配置", "writable": True},
    {"key": "admin", "label": "账号与权限", "writable": True},
    {"key": "audit", "label": "操作审计", "writable": False},
]

# 只读功能：只出「无 / 查看」两档。
READONLY_FEATURES = frozenset(item["key"] for item in FEATURES if not item["writable"])

# 系统必需功能：按角色锁死，给了就必须是 edit，谁也关不掉。
LOCKED_FEATURES: dict[str, tuple[str, ...]] = {
    "developer": (
        "admin",
        "config",
        "signals",
        "evaluation",
        "release",
        "integrations",
        "feedback",
    ),
}

FEATURE_KEYS = [item["key"] for item in FEATURES]
FEATURE_LABELS = {item["key"]: item["label"] for item in FEATURES}

DEFAULT_PERMISSIONS: dict[str, dict[str, str]] = {
    "agent": {
        "overview": VIEW,
        "customer": EDIT,
        "workbench": EDIT,
        "orders": EDIT,
        "knowledge": VIEW,
        "observe": VIEW,
        "diagnosis": EDIT,
    },
    "supervisor": {
        "overview": VIEW,
        "workbench": EDIT,
        "sessions": EDIT,
        "orders": EDIT,
        "knowledge": VIEW,
        "knowledge_admin": EDIT,
        "observe": VIEW,
        "diagnosis": EDIT,
        "diagnosis_eval": EDIT,
        "signals": EDIT,
        "developer_tools": EDIT,
        "integrations": VIEW,
        "admin": EDIT,
    },
    "developer": {
        "overview": VIEW,
        "customer": VIEW,
        "workbench": VIEW,
        "sessions": EDIT,
        "orders": VIEW,
        "knowledge": VIEW,
        "knowledge_admin": EDIT,
        "observe": EDIT,
        "diagnosis": EDIT,
        "diagnosis_eval": EDIT,
        "signals": EDIT,
        "evaluation": EDIT,
        "release": EDIT,
        "integrations": EDIT,
        "developer_tools": EDIT,
        "feedback": EDIT,
        "config": EDIT,
        "admin": EDIT,
        "audit": VIEW,
    },
}

# 接口路径 → 功能。写死的顺序匹配，先命中的算数。
PATH_FEATURES: list[tuple[str, str]] = [
    ("/api/users", "admin"),
    ("/api/integrations", "integrations"),
    ("/api/eval", "evaluation"),
    # 信号接口挂在 /api/observe 下，但按独立的「信号管理」权限判。
    ("/api/observe/signals", "signals"),
    ("/api/observe", "observe"),
    ("/api/diagnosis", "diagnosis"),
    # 提交入口 /api/feedback 对所有员工开放；只有管理端路径按反馈功能校验。
    ("/api/feedback/admin", "feedback"),
    ("/api/settings", "config"),
    ("/api/release", "release"),
    ("/api/knowledge/admin/rag", "developer_tools"),
    ("/api/admin/conversation-rules", "sessions"),
    ("/api/tickets", "workbench"),
    ("/api/conversations", "workbench"),
    ("/api/agents", "workbench"),
    ("/api/orders", "orders"),
    ("/api/knowledge/admin", "knowledge_admin"),
    ("/api/knowledge", "knowledge"),
]

# 写操作不算「仅可见」；这些方法需要 edit。
WRITE_METHODS = {"POST", "PUT", "PATCH", "DELETE"}


def clean_permissions(raw: dict | None, role: str | None = None) -> dict[str, str]:
    """只保留认识的功能和合法的级别，并套上两条硬规则。

    role 传了才做「系统必需功能」兜底：锁定项一律补回 edit。
    raw 为 None 表示这套权限压根没配过，原样返回空，不凭空授权。
    """
    if raw is None:
        return {}
    cleaned: dict[str, str] = {}
    for key, value in raw.items():
        if key not in FEATURE_LABELS or value not in LEVELS:
            continue
        # 只读功能没有编辑档：降成 view，历史数据也顺手纠正。
        if key in READONLY_FEATURES and value == EDIT:
            value = VIEW
        cleaned[key] = value
    for key in LOCKED_FEATURES.get(role or "", ()):
        cleaned[key] = EDIT
    return cleaned


def is_writable(feature: str) -> bool:
    """这个功能有没有「编辑」这一档。"""
    return FEATURE_LABELS.get(feature) is not None and feature not in READONLY_FEATURES


def levels_for(feature: str) -> tuple[str, ...]:
    """这个功能在权限页上能选哪几档。"""
    return LEVELS if is_writable(feature) else (VIEW,)


ADMIN_FEATURE = "admin"


def is_admin(permissions: dict[str, str] | None) -> bool:
    """这个人能不能改「账号与权限」。"""
    return level_of(permissions, ADMIN_FEATURE) == EDIT


def defaults_for(role: str) -> dict[str, str]:
    return clean_permissions(DEFAULT_PERMISSIONS.get(role, {}), role)


def level_of(permissions: dict[str, str] | None, feature: str) -> str | None:
    return (permissions or {}).get(feature)


def feature_for_path(path: str) -> str | None:
    for prefix, feature in PATH_FEATURES:
        if path == prefix or path.startswith(f"{prefix}/"):
            return feature
    return None
