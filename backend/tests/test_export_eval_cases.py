from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path


SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "export_eval_cases.py"


def _checkpoint_id(criterion: str, hash_seed: str) -> str:
    code = (
        "import runpy\n"
        f"module = runpy.run_path({str(SCRIPT)!r})\n"
        f"print(module['_checkpoint_for']({criterion!r}, 'high')['id'])\n"
    )
    env = os.environ.copy()
    env["PYTHONHASHSEED"] = hash_seed
    result = subprocess.run(
        [sys.executable, "-c", code],
        check=True,
        capture_output=True,
        text=True,
        env=env,
    )
    return result.stdout.strip()


def test_exported_checkpoint_ids_are_stable_across_process_hash_seeds():
    criterion = "回复应说明材料提交后的审核路径"
    assert _checkpoint_id(criterion, "1") == _checkpoint_id(criterion, "2")
    assert _checkpoint_id(criterion, "1") != _checkpoint_id("另一个检查条件", "1")
