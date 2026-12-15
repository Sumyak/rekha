"""The AI module's public functions: the only file other modules import from `ai`.

Every AI job has versioned prompts in `prompts/<job>/v<N>.md` and eval cases in
`eval_cases/<job>.json`. A job runs only at the version `live.toml` names, and at the settings it
names for the job (model, temperature, tools): both are set after its evals pass at those settings.
AI proposes; code and people decide: nothing an AI job returns is written to the database or sent to
a person without a check by the caller.
"""

import re
import tomllib
from pathlib import Path

from modules.ai.adapters import LiveSettings, ModelAdapter

AI_DIR = Path(__file__).resolve().parent
PROMPTS_DIR = AI_DIR / "prompts"
LIVE_FILE = AI_DIR / "live.toml"
JOB_NAME = re.compile(r"^[a-z][a-z0-9_]*$")

__all__ = ["JobNotLive", "LiveSettings", "live_settings", "live_version", "load_prompt", "run"]


class JobNotLive(Exception):
    """The job has no live version. Fix: run its evals, then set it live with the go-live wrapper."""


def _live(live_file: Path | None) -> dict:
    return tomllib.loads((live_file or LIVE_FILE).read_text(encoding="utf-8"))


def live_version(job: str, live_file: Path | None = None) -> int:
    jobs = _live(live_file).get("jobs", {})
    version = jobs.get(job)
    if not isinstance(version, int):
        raise JobNotLive(f"The AI job `{job}` has no live version. Fix: run its evals, then set it live.")
    return version


def live_settings(job: str, live_file: Path | None = None) -> LiveSettings:
    """The model, temperature and tools the job's live version was evaluated at, and so runs at."""
    settings = _live(live_file).get("settings", {}).get(job)
    if not isinstance(settings, dict):
        raise JobNotLive(f"The AI job `{job}` has no live settings. Fix: set it live with the go-live wrapper.")
    model, temperature, tools = settings.get("model"), settings.get("temperature"), settings.get("tools", [])
    unusable = JobNotLive(f"The AI job `{job}` has unusable live settings. Fix: set it live with the go-live wrapper.")
    if not isinstance(model, str) or not model or isinstance(temperature, bool):
        raise unusable
    if not isinstance(temperature, int | float) or not isinstance(tools, list):
        raise unusable
    if not all(isinstance(t, str) for t in tools):
        raise unusable
    return LiveSettings(model=model, temperature=float(temperature), tools=tuple(tools))


def load_prompt(job: str, version: int, prompts_dir: Path | None = None) -> str:
    if not JOB_NAME.fullmatch(job):
        raise ValueError(f"{job!r} isn't a job name. Fix: use lower-case letters, digits and _.")
    return ((prompts_dir or PROMPTS_DIR) / job / f"v{version}.md").read_text(encoding="utf-8")


def run(job: str, text: str) -> str:
    """Run the job's live prompt on `text`, at its live settings, and return the model's reply (a
    proposal, not a decision)."""
    prompt = load_prompt(job, live_version(job))
    return ModelAdapter.build().complete(prompt, text, live_settings(job))
