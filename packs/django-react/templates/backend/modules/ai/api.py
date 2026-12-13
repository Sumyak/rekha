"""The AI module's public functions: the only file other modules import from `ai`.

Every AI job has versioned prompts in `prompts/<job>/v<N>.md` and eval cases in
`eval_cases/<job>.json`. A job runs only at the version `live.toml` names, which is set after its
evals pass. AI proposes; code and people decide: nothing an AI job returns is written to the
database or sent to a person without a check by the caller.
"""

import re
import tomllib
from pathlib import Path

from modules.ai.adapters import ModelAdapter

AI_DIR = Path(__file__).resolve().parent
PROMPTS_DIR = AI_DIR / "prompts"
LIVE_FILE = AI_DIR / "live.toml"
JOB_NAME = re.compile(r"^[a-z][a-z0-9_]*$")

__all__ = ["JobNotLive", "live_version", "load_prompt", "run"]


class JobNotLive(Exception):
    """The job has no live version. Fix: run its evals, then set it live with the go-live wrapper."""


def live_version(job: str, live_file: Path | None = None) -> int:
    jobs = tomllib.loads((live_file or LIVE_FILE).read_text(encoding="utf-8")).get("jobs", {})
    version = jobs.get(job)
    if not isinstance(version, int):
        raise JobNotLive(f"The AI job `{job}` has no live version. Fix: run its evals, then set it live.")
    return version


def load_prompt(job: str, version: int, prompts_dir: Path | None = None) -> str:
    if not JOB_NAME.fullmatch(job):
        raise ValueError(f"{job!r} isn't a job name. Fix: use lower-case letters, digits and _.")
    return ((prompts_dir or PROMPTS_DIR) / job / f"v{version}.md").read_text(encoding="utf-8")


def run(job: str, text: str) -> str:
    """Run the job's live prompt on `text` and return the model's reply (a proposal, not a decision)."""
    prompt = load_prompt(job, live_version(job))
    return ModelAdapter.build().complete(prompt, text)
