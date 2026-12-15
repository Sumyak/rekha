"""R-AI's go-live half: every job in backend/modules/ai/live.toml has a passing eval record at its live
settings (model, temperature, tools), several runs per case, no failed safety case, and for a manual
eval an evidence folder that exists (section 05). The ai-gate check reads the records; this test runs it
with the other tests. Written by Rekha."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]


def test_every_live_prompt_has_a_passing_eval_at_its_live_settings():
    done = subprocess.run(
        [sys.executable, str(ROOT / "tools" / "checks" / "run.py"), "ai-gate"],
        cwd=ROOT,
        text=True,
        capture_output=True,
        timeout=300,
        check=False,
    )
    assert done.returncode == 0, done.stdout + done.stderr
