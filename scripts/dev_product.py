"""产品开发启动脚本：一次拉起后端 :8000 与前端 :5173。

用法（仓库根目录）：
    python scripts/dev_product.py

评测机另用 ../ttzmchatbot-eval/scripts/dev_eval.py（ADR-009：不做 dev_all）。
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BACKEND = ROOT / "backend"
FRONTEND = ROOT / "frontend"
VENV_PY = ROOT / ".venv" / "Scripts" / "python.exe"

MSG = "启动产品前后端（Ctrl-C 退出）"
if os.name == "nt":
    os.system(f"title {MSG}")


def _python() -> str:
    """从 venv 启动时保持原样；否则优先用仓库 .venv。"""
    current = Path(sys.executable).resolve()
    if ".venv" in current.parts:
        return str(current)
    return str(VENV_PY) if VENV_PY.exists() else sys.executable


def main() -> int:
    procs: list[subprocess.Popen] = []
    try:
        backend_cmd = [_python(), "-m", "uvicorn", "app.main:app", "--reload", "--port", "8000"]
        print("[dev_product] 后端：", " ".join(backend_cmd))
        procs.append(subprocess.Popen(backend_cmd, cwd=BACKEND))

        npm = shutil.which("npm") or "npm"
        print("[dev_product] 前端：", npm, "run dev")
        procs.append(
            subprocess.Popen(
                [npm, "run", "dev", "--", "--host", "127.0.0.1"],
                cwd=FRONTEND,
                shell=os.name == "nt",
            )
        )

        for proc in procs:
            proc.wait()
    except KeyboardInterrupt:
        print("\n[dev_product] 正在停止…")
    finally:
        for proc in procs:
            if proc.poll() is None:
                proc.terminate()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
