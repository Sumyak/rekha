"""R-DONE (section 05, moment 3): the agent never finishes with failing checks. When the agent stops,
run the stack's fast check (tools/guard/stack.toml `[stop] command`, `make verify-fast`) on the repo
the session works in, and keep it working while it fails.

- Blocks at most `max_blocks` (3) times in a turn, counted in .rekha/logs/stop-<session>.json; then
  it lets the agent stop and tells the owner the failure must be reported. Claude Code's own cap of 8
  resets whenever Claude calls a tool, so it can't end a fix-and-retry loop (claude-code-facts F25).
- A new turn (`stop_hook_active` false) starts counting again.
- Runs within `cap_s` (60 s). On a timeout it continues the turn once with a note to run the check by
  hand (F24), then lets the agent stop: a Stop hook can't allow and talk to Claude at once (F20).
- Runs nothing when nothing changed: a clean tree with no commits ahead of origin/main, or the same
  tree it last passed. Outside a git repo, or when the command can't start, it allows with a note.
- A turn that ends by asking the owner may end red (2026-12-19, try 3): the last line of the agent's message
  is `Waiting for your answer: <a question>?` (asks()). The checks still run, the owner is told they are red
  and that the work isn't finished, the stop isn't one of the tries, and the next stop needs green as ever.
- A service the checks need that is down (Docker; stack.toml [stop.service]) isn't a failing test: the agent
  is told once, uncounted, then the turn may end and the owner is told what to start. Only when the step that
  stopped the run never started and the service's own probe fails too.
Its own failure never blocks (onFailure has no effect on Stop, F7): pre-push and CI are the backstop."""

from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from guard import check_output, log, paths
from guard.config import Config, StopService
from guard.message import broken
from guard.model import ALLOW, Decision

RULE = "R-DONE"
PROBE_S = 5  # seconds for a service's probe
ASKING = "Waiting for your answer:"
# a question that asks for nothing the work waits on: the work is being handed in, or could simply go on
EMPTY = re.compile(
    r"\b(?:any|some)thing else\b|\bwhat(?:'s| is) next\b|\bwhat (?:should|shall|do|can) (?:i|we) do (?:next|now)\b"
    r"|\b(?:should|shall|can|may) (?:i|we) (?:continue|carry on|keep going|go on|finish|stop|wrap up)"
    r"(?: (?:now|here|then|on|with|it|this|that|the|rest|work|task))*\s*\?",
    re.IGNORECASE,
)
FIX_ASK = (
    f"if you can't go on without the owner's answer, end with a last line `{ASKING} <your question>?` (that "
    "line alone, if the question is already asked): the turn may then end, and the owner is told the checks are red"
)
STATE_EXCLUDE = ":(exclude).rekha/logs"  # the guard's own logs are not the agent's changes

Runner = Callable[..., subprocess.CompletedProcess[str]]


def _state_path(root: Path, session: str) -> Path:
    return Path(root) / log.LOG_DIR / f"stop-{session}.json"


def _load(path: Path) -> dict[str, Any]:
    try:
        data = json.loads(path.read_text())
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _save(path: Path, state: dict[str, Any]) -> None:
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(state, sort_keys=True) + "\n")
    except OSError:
        pass  # a counter that can't be written must not change the answer


def _signature(top: Path, cfg: Config) -> tuple[str, bool] | None:
    """A fingerprint of the work in `top` (HEAD, the changed and new files, and their sizes and times),
    and whether there is any work at all (changed files, or commits ahead of origin/main). None when
    git can't say."""
    try:
        status = paths.run_git(top, "status", "--porcelain=v1", "-z", "--untracked-files=all", "--", ".", STATE_EXCLUDE)
        head = paths.run_git(top, "rev-parse", "-q", "--verify", "HEAD")
    except paths.GitUnavailable:
        return None
    if status.returncode != 0:
        return None
    digest = hashlib.sha256(head.stdout.encode())
    entries = [e for e in status.stdout.split("\0") if e]
    for entry in entries:
        digest.update(entry.encode())
        try:
            st = os.lstat(top / entry[3:])
            digest.update(f"{st.st_size}:{st.st_mtime_ns}".encode())
        except OSError:
            digest.update(b"gone")
    work = bool(entries)
    if not work and head.returncode == 0:
        try:
            ref = paths.main_ref(top, cfg.protected_branches)
            if ref is not None:
                ahead = paths.run_git(top, "rev-list", "--count", f"{ref}..HEAD")
                work = ahead.returncode != 0 or ahead.stdout.strip() not in ("", "0")
        except paths.GitUnavailable:
            return None
    return digest.hexdigest(), work


def asks(message: object) -> bool:
    """Whether the agent's message ends by asking the owner: its last line is `Waiting for your answer:` and
    a question. A fixed line, not any question mark: "All done. Anything else?" hands work in."""
    if not isinstance(message, str):
        return False
    lines = [line for line in message.splitlines() if line.strip()]
    last = re.sub(r"[*_`]", "", lines[-1]).strip() if lines else ""
    if not last.lower().startswith(ASKING.lower()):
        return False
    question = last[len(ASKING) :].replace("’", "'").strip()
    return question.endswith("?") and len(question.split()) >= 3 and EMPTY.search(question) is None


def _down(service: StopService | None, failure: check_output.Failure, top: Path, runner: Runner) -> bool:
    """Whether the run stopped because `service` is down: the step never started and said so, and the service
    itself doesn't answer. The words alone are never enough: any check can print them."""
    if service is None or failure.ran or not service.says or not service.probe:
        return False
    if service.says not in f"{failure.shown}\n{failure.step}":
        return False
    try:
        probe = runner(
            list(service.probe),
            cwd=top,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=PROBE_S,
            stdin=subprocess.DEVNULL,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return True
    return probe.returncode != 0


def run(
    payload: dict[str, Any],
    cfg: Config,
    root: Path,
    *,
    runner: Runner = subprocess.run,
    clock: Callable[[], float] = time.monotonic,
) -> Decision:
    started = clock()
    if not cfg.stop.enabled:
        return ALLOW
    session = log.safe_name(payload.get("session_id"))
    state_path = _state_path(root, session)
    state = _load(state_path)
    if payload.get("stop_hook_active") is not True:  # a new turn
        state.update(blocks=0, timed_out=False, service_down=False)
    command = list(cfg.stop.command)
    shown = " ".join(command) or "the fast check"
    blocks = int(state.get("blocks", 0) or 0)
    if blocks >= cfg.stop.max_blocks:
        return Decision(
            "allow",
            RULE,
            f"R-DONE: {shown} still failed after {cfg.stop.max_blocks} tries; the agent must report the "
            "failure to the owner instead of saying it is done.",
        )
    cwd = payload.get("cwd")
    top = paths.repo_top(Path(cwd) if isinstance(cwd, str) and cwd else Path(root))
    if top is None:
        return Decision("allow", RULE, "R-DONE: the session is not in a git repo, so the Stop hook checked nothing.")
    signature = _signature(top, cfg)
    if signature is None:
        return Decision("allow", RULE, "R-DONE: git couldn't list the changes, so the Stop hook checked nothing.")
    fingerprint, work = signature
    if not work or state.get("passed") == fingerprint:
        return ALLOW
    if not command:
        return Decision("allow", RULE, "R-DONE: tools/guard/stack.toml sets no Stop command, so nothing was checked.")

    asking = asks(payload.get("last_assistant_message"))
    asked = "The agent stopped here to ask you the question above. Once you answer, the checks run again."
    remaining = cfg.stop.cap_s - (clock() - started)
    try:
        if remaining <= 0:
            raise subprocess.TimeoutExpired(command, cfg.stop.cap_s)
        result = runner(
            command,
            cwd=top,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,  # in the order it was printed
            text=True,
            timeout=remaining,
            stdin=subprocess.DEVNULL,
            check=False,
        )
    except subprocess.TimeoutExpired:
        if asking:
            what = f"{shown} couldn't finish in {cfg.stop.cap_s} s, so the work isn't finished or checked yet"
            return Decision("allow", RULE, f"R-DONE: {what}. {asked}")
        if state.get("timed_out"):
            return Decision(
                "allow", RULE, f"R-DONE: {shown} ran past {cfg.stop.cap_s} s again; the agent was asked to run it."
            )
        state["timed_out"] = True
        _save(state_path, state)
        note = (
            f"R-DONE: {shown} took longer than {cfg.stop.cap_s} s, so the Stop hook couldn't finish it. Run "
            f"{shown} yourself, fix what it reports, and only then say you're done."
        )
        return Decision("allow", RULE, "", context=note)
    except OSError as e:
        return Decision(
            "allow",
            RULE,
            f"R-DONE: couldn't run {shown} ({type(e).__name__}: {e.strerror or e}), so nothing was checked. "
            "Tell the owner and paste them this message.",
        )

    if result.returncode == 0:
        _save(state_path, {"blocks": 0, "timed_out": False, "passed": fingerprint})
        return ALLOW

    failure = check_output.read(result.stdout or "", cfg.stop.noise)
    state["passed"] = None
    service = cfg.stop.service
    # the agent can stop a service itself, so a red run before it isn't forgotten
    earlier = "; the last time they all could run, they failed" if blocks else ""
    if service is not None and _down(service, failure, top, runner):
        down = f"R-DONE: {service.name} isn't running, so {shown} couldn't run all its checks"
        if asking or state.get("service_down"):
            _save(state_path, state)
            return Decision("allow", RULE, f"{down} and the work isn't checked yet{earlier}. To fix it: {service.fix}.")
        state["service_down"] = True
        _save(state_path, state)
        note = (
            f"{down}{earlier}. That isn't a failing test and isn't one of your tries. Go on with what doesn't need "
            f"it. Then say which checks haven't run and ask the owner to {service.fix}, ending with the line `{ASKING} "
            "<your question>?`."
        )
        return Decision("allow", RULE, "", context=note)
    if asking:
        _save(state_path, state)
        at = f" at {failure.name}" if failure.name else ""
        return Decision("allow", RULE, f"R-DONE: the checks are red, so the work isn't finished ({shown}{at}). {asked}")

    blocks += 1
    state["blocks"] = blocks
    _save(state_path, state)
    what = f"{shown} fails (try {blocks} of {cfg.stop.max_blocks})"
    fix = f"fix what it reports, then finish; {FIX_ASK}"
    if blocks >= cfg.stop.max_blocks:
        fix += "; this was the last try: if it still fails, stop and report the failure to the owner"
    first, rest = broken(RULE, str(top), None, what, fix).split("\n", 1)
    if failure.step:
        said = f"It stopped at: {failure.step}\nWhat that step printed, its end:\n{failure.shown}"
    else:
        said = f"Its output ends with:\n{failure.shown}"
    return Decision("block", RULE, f"{first}\n{said}\n{rest}")
