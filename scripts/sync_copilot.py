r"""把 Copilot 配置页与工作台建议条同步到原始开发项目。

用途：
- 桌面副本是产品化工作区；原始项目是开发源。两边都要有同一份 Copilot 代码。
- 只同步 Copilot 相关的「新增文件 + 接入点」，不覆盖原始项目里的 demo / 测试改动。

用法：
  ..\.venv\Scripts\python.exe scripts\sync_copilot.py
  ..\.venv\Scripts\python.exe scripts\sync_copilot.py --check
  ..\.venv\Scripts\python.exe scripts\sync_copilot.py --target "D:\path\to\project"
"""

from __future__ import annotations

import argparse
import shutil
import sys
from datetime import datetime
from pathlib import Path

OPS_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_TARGET = Path(r"C:\Users\linzhenghao\DeskBox\我的桌面 (2)\本地宝客服chatbot")

# 这些文件在原项目里除了 Copilot 之外没有别的差异，可以整文件同步。
COPY_FILES = [
    "backend/app/api/copilot.py",
    "backend/tests/test_copilot_config.py",
    "frontend/src/admin/pages/CopilotConfig.tsx",
    "frontend/src/admin/pages/copilot-config.css",
    "frontend/src/admin/pages/DeveloperConsole.tsx",
    "frontend/src/admin/admin-routes.tsx",
    "frontend/src/admin/nav.ts",
    # 工作台建议条：组件、装配函数、配置 hook、样式
    "frontend/src/components/workbench/CopilotSuggestion.tsx",
    "frontend/src/components/workbench/copilot-suggest.ts",
    "frontend/src/components/workbench/copilot.css",
    "frontend/src/components/workbench/useCopilot.ts",
    "frontend/src/components/workbench/usePolicyEvidence.ts",
    "frontend/src/components/workbench/CasePanel.tsx",
    "frontend/src/components/workbench/AgentWorkbench.tsx",
    "frontend/src/components/workbench/MessageStream.tsx",
    "frontend/src/components/workbench/SupervisorLive.tsx",
]


def read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="\n")


def patch_main(path: Path) -> bool:
    """只插入 Copilot 的 import 与 router，保留原项目的 demo 路由。"""
    text = read(path)
    original = text

    if "    copilot,\n" not in text:
        anchor = "    conversations,\n"
        if anchor not in text:
            raise RuntimeError(f"{path} 里找不到 import 锚点：{anchor!r}")
        text = text.replace(anchor, anchor + "    copilot,\n", 1)

    if "app.include_router(copilot.router" not in text:
        anchor = "app.include_router(conversations.agents_router, dependencies=guard)\n"
        if anchor not in text:
            raise RuntimeError(f"{path} 里找不到 router 锚点：{anchor!r}")
        text = text.replace(
            anchor,
            anchor + "app.include_router(copilot.router, dependencies=guard)\n",
            1,
        )

    if text != original:
        write(path, text)
        return True
    return False


def main() -> int:
    parser = argparse.ArgumentParser(description="同步 Copilot 配置页到原始项目")
    parser.add_argument("--target", type=Path, default=DEFAULT_TARGET)
    parser.add_argument("--check", action="store_true", help="只检查是否有差异，不写文件")
    args = parser.parse_args()

    target = args.target.resolve()
    if not target.exists():
        print(f"目标项目不存在：{target}")
        return 2
    if target == OPS_ROOT:
        print("目标不能是当前项目本身。")
        return 2

    changes: list[str] = []
    for relative in COPY_FILES:
        source = OPS_ROOT / relative
        destination = target / relative
        if not source.exists():
            print(f"缺少源文件：{source}")
            return 2
        if not destination.exists() or read(destination) != read(source):
            changes.append(relative)
            if not args.check:
                if destination.exists():
                    backup = target / ".sync-backups" / datetime.now().strftime("%Y%m%d-%H%M%S") / relative
                    backup.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(destination, backup)
                destination.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(source, destination)

    main_py = target / "backend/app/main.py"
    if not main_py.exists():
        print(f"缺少目标文件：{main_py}")
        return 2
    main_text = read(main_py)
    needs_main_patch = (
        "    copilot,\n" not in main_text
        or "app.include_router(copilot.router" not in main_text
    )
    if needs_main_patch:
        changes.append("backend/app/main.py")
        if not args.check:
            patch_main(main_py)

    gitignore = target / ".gitignore"
    if gitignore.exists() and ".sync-backups/" not in read(gitignore):
        changes.append(".gitignore（忽略同步备份）")
        if not args.check:
            write(gitignore, read(gitignore).rstrip("\n") + "\n.sync-backups/\n")

    if args.check:
        if changes:
            print("有差异：")
            for item in changes:
                print(f"  - {item}")
            return 1
        print("已同步：没有差异。")
        return 0

    if not changes:
        print("已同步：没有需要更新的文件。")
        return 0
    print("已同步：")
    for item in changes:
        print(f"  - {item}")
    print(f"目标：{target}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
