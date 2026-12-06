"""接口层的功能权限：按请求路径找到功能，再按这个人配的级别判断。

读接口要 view，写接口要 edit。没配这个功能就是无权限。
"""

from __future__ import annotations

import json

from fastapi import Depends, HTTPException, Request

from .models import User
from .permissions import EDIT, WRITE_METHODS, clean_permissions, feature_for_path, level_of
from .security import get_current_user


def _levels(user: User) -> dict[str, str]:
    raw = user.permissions
    if not raw:
        return {}
    try:
        return json.loads(raw) or {}
    except ValueError:
        return {}


def permission_guard(
    request: Request,
    user: User = Depends(get_current_user),
) -> None:
    path = request.url.path
    # 提示词与节点参数由主管维护，接口内部已按 supervisor 角色校验；
    # 模型连接配置仍走「配置」功能权限，只有开发者能改。
    if path.startswith("/api/settings/llm-nodes") or path.startswith(
        "/api/settings/llm-node-config-drafts"
    ):
        return
    # 历史会话里「转评测用例」和「人工标注」都是动作权限，挂在 observe 路径下
    # 但按 diagnosis_eval 判，不能因为 observe 只有查看档就被路径门禁挡住。
    if path.startswith("/api/observe/sessions/") and (
        path.endswith("/eval-example") or path.endswith("/annotations")
    ):
        feature = "diagnosis_eval"
    # 评分项维护同样属于评测动作，supervisor 默认有 diagnosis_eval 编辑权。
    elif path.startswith("/api/observe/rubrics"):
        feature = "diagnosis_eval"
    # 评审队列的入队与流转也是 supervisor 的评测动作。
    elif path.startswith("/api/observe/queue"):
        feature = "diagnosis_eval"
    # 信号管理挂在 /api/observe 下，但按独立的「信号管理」功能判，
    # 不能按 observe 的只读档拦住运营主管。
    elif path.startswith("/api/observe/signals"):
        feature = "signals"
    else:
        feature = feature_for_path(path)
    if feature is None:
        return
    level = level_of(clean_permissions(_levels(user), user.role), feature)
    if not level:
        raise HTTPException(status_code=403, detail="没有这个功能的权限")
    if request.method.upper() in WRITE_METHODS and level != EDIT:
        # 知识库的「已读」是每个人自己的阅读状态，不算改制度：有 view 就能标。
        is_knowledge_read = (
            feature == "knowledge"
            and request.method.upper() == "POST"
            and request.url.path.endswith("/read")
        )
        if not is_knowledge_read:
            raise HTTPException(status_code=403, detail="只有查看权限，不能修改")
