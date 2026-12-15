"""No empty rules (section 05): every active rule's paths still name files, so a renamed folder
can't switch a rule off without anyone noticing. `tools/checks/run.py empty` prints each one.
Written by Rekha."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]


def test_every_rules_paths_name_files():
    done = subprocess.run(
        [sys.executable, "tools/checks/run.py", "empty"], cwd=ROOT, text=True, capture_output=True, check=False
    )
    assert done.returncode == 0, done.stdout + done.stderr
