#!/usr/bin/env python3
"""The guard: before a tool runs, refuse the few things that can't be undone. Everything else runs.

It refuses: reading or copying a secrets file; pushing to a protected branch, or force-pushing over one;
touching production; deleting a database, a volume or files outside this work; and switching the guard off.
There is no approval inside it: what it refuses, the owner does in their own terminal.

It stops honest mistakes. It is not a wall against someone who wants past it: that is branch protection,
and keeping production keys off this computer. A command it can't read runs, unless its text plainly asks
for one of the things above. Settings are in guard.json beside this file.

Claude Code, Codex, Cursor (now Grok Build), Gemini CLI and Antigravity all run this one file. Each has its own names
for the same tools; `calls_in` puts them into Claude Code's.
"""

from __future__ import annotations

import ast
import fnmatch
import json
import os
import re
import shlex
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
START = [Path.cwd()]  # the folder the call started in
OWNER = "Tell the owner what you need and why, and let them do it in their own terminal."
SAFE_ENV = (".example", ".sample", ".template", ".dist", ".test")
# Programs that name a file without showing what is in it.
NAMES_ONLY = {
    "ls",
    "test",
    "[",
    "[[",
    "stat",
    "touch",
    "echo",
    "printf",
    "mkdir",
    "basename",
    "dirname",
    "realpath",
    "readlink",
    "file",
    "wc",
    "du",
    "chmod",
    "chown",
    "cd",
    "export",
    "unset",
    "true",
    "false",
    "which",
}
PATTERN_FIRST = {"grep", "egrep", "fgrep", "rg", "ag", "sed", "awk", "gawk", "jq", "perl"}
WRAPPERS = {"sudo", "command", "nohup", "time", "exec", "nice", "stdbuf", "builtin", "setsid", "ionice", "caffeinate"}
SHELLS = {"bash", "sh", "zsh", "dash", "ksh"}
SQL_CLIENTS = {"psql", "mysql", "mariadb", "sqlite3", "pgcli", "cockroach"}
DESTROY_SQL = re.compile(
    r"\b(drop\s+(database|schema|table|owned)\b|truncate\s+(table\s+)?[\"\w]|delete\s+from\s+[\"\w.]+\s*(;|$|[\"']))",
    re.I,
)
DROP_DB = re.compile(r"\bdrop\s+database\s+(?:if\s+exists\s+)?[\"'`]?([\w{}$-]+)", re.I)


class Refuse(Exception):
    """A hard stop, with the reason the agent reads."""


class BadSettings(Exception):
    """guard.json can't be read: the stops every project has still hold, and the owner is told."""


def load_config() -> dict:
    config = {
        "protected_branches": ["main", "master"],
        "owner_merges": True,
        "production": [],
        "secret_files": [],
        "open_files": [],  # env files the repo itself holds: everybody who has it has read them
        "owner_commands": [],
        "live_reads": False,  # the owner lets agents read the live database, in a session that can't write
        "scratch_databases": ["test_*", "*_test", "*_test_*", "tmp_*", "*_tmp", "*scratch*"],
    }
    try:
        settings = json.loads((HERE / "guard.json").read_text())
        if not isinstance(settings, dict):
            raise TypeError("it holds no settings")
        for key in config.keys() & settings.keys():
            if type(settings[key]) is not type(config[key]):
                raise TypeError(f"{key} can't be {json.dumps(settings[key])}")
        config.update(settings)
    except FileNotFoundError:
        pass
    except (OSError, ValueError, TypeError) as error:  # the marks of a merge that stopped half way, for one
        config["owner_commands"] = ["make merge"]
        config["unread"] = f"{type(error).__name__}: {error}"
    if not config["owner_merges"] and owner_merges_on_main(config["protected_branches"]):
        config["owner_merges"] = True
        config["owner_commands"] = [*config["owner_commands"], "make merge"]
    return config


def owner_merges_on_main(branches: list[str]) -> bool:
    """That agents may merge counts once the owner has merged it: a branch can't give itself the right."""
    for main in [f"{at}{branch}" for branch in branches for at in ("origin/", "")]:
        run = subprocess.run(
            ["git", "-C", str(HERE), "show", f"{main}:./guard.json"], capture_output=True, text=True, timeout=10
        )
        if run.returncode == 0:
            try:
                return json.loads(run.stdout).get("owner_merges", True) is True
            except (ValueError, AttributeError):
                return True
    return False


# ---- secrets files --------------------------------------------------------------------------------------------

HOME_SECRETS = (
    "~/.ssh/*",
    "~/.aws/*",
    "~/.netrc",
    "~/.pgpass",
    "~/.git-credentials",
    "~/.npmrc",
    "~/.pypirc",
    "~/.docker/config.json",
    "~/.claude/.credentials.json",
    "~/.codex/auth.json",
    "~/.gemini/oauth_creds.json",
    "~/.grok/auth.json",
    "~/.config/gh/*",
    "~/.railway/*",
    "~/.fly/*",
)


def is_secret(word: str, config: dict, cwd: Path | None = None) -> bool:
    word = word.removeprefix("@")
    word = word.split("=", 1)[1] if re.match(r"^--?[\w-]+=", word) else word
    word = word.rsplit(":", 1)[-1] if re.search(r":[^/]*\.env", word) else word  # HEAD:.env, box:/srv/.env
    name = os.path.basename(word.rstrip("/"))
    full = os.path.expanduser(word.replace("$HOME", "~").replace("${HOME}", "~"))
    full = os.path.normpath(cwd / full) if cwd else full
    if re.fullmatch(r"\.env(rc)?|\.env[.*?\[].*|\*\.env|[\w-]+\.env", name):
        return not name.endswith(SAFE_ENV) and full not in [str(HERE.parents[1] / p) for p in config["open_files"]]
    if full.endswith(".pub") or name in ("known_hosts", "config") and "/.ssh/" in full:
        return False
    return any(fnmatch.fnmatch(full, os.path.expanduser(p)) for p in (*HOME_SECRETS, *config["secret_files"]))


def secret_stop(what: str) -> Refuse:
    return Refuse(
        f"{what} would show, copy or overwrite a secrets file. To see which settings it has, without their values: "
        f"grep -oE '^[A-Za-z_]+=' .env. If a value is missing or wrong, {OWNER[0].lower()}{OWNER[1:]}"
    )


# ---- reading a command ----------------------------------------------------------------------------------------


def split_heredocs(text: str) -> tuple[str, list[tuple[str, str]]]:
    """The command without its here-doc bodies, and each body with the line that opened it."""
    lines, kept, bodies = text.split("\n"), [], []
    i = 0
    while i < len(lines):
        line = lines[i]
        kept.append(line)
        i += 1
        for m in re.finditer(r"<<-?\s*(['\"]?)([A-Za-z_][\w.-]*)\1", line):
            body = []
            while i < len(lines) and lines[i].strip() != m.group(2):
                body.append(lines[i])
                i += 1
            i += 1
            bodies.append((line, "\n".join(body)))
    return "\n".join(kept), bodies


def without_comments(text: str) -> str:
    """The command without its comments: an apostrophe in one (`# don't`) would read as a quote that never closes.
    As it was when its quotes and brackets don't add up: nothing is left out of what this can't follow."""
    out, open_, starts, i = "", [], True, 0  # open_: the quotes and brackets around this place; starts: a word may
    while i < len(text):
        c, two, inside = text[i], text[i : i + 2], open_[-1] if open_ else ""
        step, deep = 1, len(open_)
        if inside == "'":
            if c == "'":
                open_.pop()
        elif c == "\\":
            out += two
            i += 2
            starts = starts and two == "\\\n"  # a line that goes on is still the same word
            continue
        elif inside == "$'":
            if c == "'":
                open_.pop()
        elif two in ("$(", "${") or (two == "$'" and inside != '"'):
            open_.append(two)
            step = 2
        elif c == "`":
            if "`" in open_:
                del open_[open_.index("`") :]
            else:
                open_.append(c)
        elif inside == '"':
            if c == '"':
                open_.pop()
        elif c == '"' or (c == "'" and not (inside == "${" and '"' in open_)):
            open_.append(c)
        elif inside == "${":
            if c == "}":
                open_.pop()
        elif c == "(":
            open_.append(c)
        elif c == ")":
            if inside in ("(", "$("):
                open_.pop()
        elif c == "#" and starts:
            ends = [text.find(end, i) for end in ("\n", "`") if end == "\n" or "`" in open_]
            i = min((e for e in ends if e >= 0), default=len(text))
            continue
        out += text[i : i + step]
        i += step
        ended = c in ")`" and len(open_) < deep and inside != "("  # `$(ls)#x` is one word, `(ls)#x` isn't
        starts = (c in " \t\n;&|()`" or two == "$(") and not ended
    return text if open_ else out


def simple_commands(text: str) -> list[list[str]] | None:
    """Each simple command as its words, substitutions included. None when the text can't be read."""
    out: list[list[str]] = []
    for m in re.finditer(r"\$\(((?:[^()]|\([^()]*\))*)\)|`([^`]*)`", text):
        out += simple_commands(m.group(1) or m.group(2) or "") or []
    lexer = shlex.shlex(re.sub(r"(\\\\)|\\\n", r"\1", text), posix=True, punctuation_chars=";&|()<>\n")
    lexer.whitespace = " \t\r"  # a new line ends a command, and stays as it is inside quotes: `bash -c` reads it
    lexer.whitespace_split = True
    lexer.commenters = ""
    try:
        words = list(lexer)
    except ValueError:
        return None
    current: list[str] = []
    skip = False
    for word in words:
        if word and set(word) <= set(";&|()\n"):
            out.append(current)
            current = []
        elif word and set(word) <= set("<>&") and word:
            current.append(word)  # a redirect: the word after it is a file
        elif not skip:
            current.append(word)
    out.append(current)
    return [c for c in out if c]


def unwrap(words: list[str]) -> list[str]:
    """Without `X=1`, `env`, `sudo`, `timeout 5`, `xargs`, and the shell's own words, so the program comes first."""
    while words:
        head = os.path.basename(words[0])
        if re.match(r"^\w+=", words[0]) or head in WRAPPERS or head in ("do", "then", "else", "!", "{", "if", "while"):
            words = words[1:]
        elif head in ("env", "timeout", "xargs"):
            words = words[1:]
            while words and (words[0].startswith("-") or re.match(r"^(\w+=|\d+(\.\d+)?[smh]?$)", words[0])):
                words = words[2:] if words[0] in ("-n", "-I", "-P", "-L", "-u", "-k", "-s") else words[1:]
        elif head in ("uv", "poetry", "pipenv") and words[1:2] == ["run"]:
            words = words[2:]
            while words and words[0].startswith("-"):
                words = words[1:]
        else:
            break
    return words


# ---- the hard stops -------------------------------------------------------------------------------------------


def check_secrets(words: list[str], cwd: Path, config: dict) -> None:
    program = os.path.basename(words[0])
    args = words[1:]
    for op, target in zip(words, words[1:]):  # noqa: B905 (strict= needs Python 3.10)
        if is_secret(target, config, cwd) and (op.startswith("<") or (op.startswith(">") and (cwd / target).exists())):
            raise secret_stop(f"`{' '.join(words)[:80]}`")
    if program in ("cp", "mv") and args and is_secret(args[-1], config, cwd) and not (cwd / args[-1]).exists():
        args = args[:-1]  # making the first .env from the example
    if program in NAMES_ONLY or program in ("source", "."):
        return  # loading the settings into a command uses them and shows nothing
    if program in ("grep", "egrep") and shows_no_value(args):
        return
    if cuts_the_values(program, args) and all(one_setting_a_line(cwd / a) for a in args if is_secret(a, config, cwd)):
        return
    if program == "find" and not any(a in ("-exec", "-execdir", "-delete") for a in args):
        return
    if program == "git" and args and args[0] in ("status", "check-ignore", "ls-files", "log", "rm", "commit"):
        return
    if program in ("docker", "docker-compose", "podman") and "--env-file" in " ".join(args):
        args = [a for i, a in enumerate(args) if not a.startswith("--env-file") and args[i - 1] != "--env-file"]
    if program in PATTERN_FIRST and not any(a in ("-e", "-f", "--regexp") for a in args):
        first = next((i for i, a in enumerate(args) if not a.startswith("-")), None)
        args = args if first is None else args[:first] + args[first + 1 :]
    skip_next = False
    for a in args:
        if skip_next:
            skip_next = False
            continue
        if a in ("--exclude", "--ignore", "-m", "--message", "-F", "--body", "--title"):
            skip_next = True
            continue
        if a.startswith(("--exclude=", "--glob=!", "!", "--ignore=")):
            continue
        if is_secret(a, config, cwd):
            raise secret_stop(f"`{' '.join(words)[:80]}`")
    if program in ("grep", "egrep", "fgrep") and re.search(r"(^|\s)(-[a-zA-Z]*[rR]|--recursive)", " ".join(args)):
        if "--exclude" in " ".join(args) or "--include" in " ".join(args):
            return
        for a in [a for a in args if not a.startswith("-")] or ["."]:
            if (cwd / os.path.expanduser(a) / ".env").is_file():
                raise Refuse(
                    "This search would read the secrets file .env and print lines of it. Use `git grep`, "
                    "or add --exclude='.env*'."
                )


def shows_no_value(args: list[str]) -> bool:
    """grep that answers yes or no, counts, or prints only the settings' names."""
    flags = "".join(a[1:] for a in args if re.fullmatch(r"-[a-zA-Z]+", a))
    pattern = next((a for a in args if not a.startswith("-")), "")
    return (
        "q" in flags or "c" in flags or ("o" in flags and re.fullmatch(r"\^\[[\w-]+\]\\?[+*]=?", pattern) is not None)
    )


def cuts_the_values(program: str, args: list[str]) -> bool:
    """`cut -d= -f1`, `awk -F= '{print $1}'` or `sed 's/=.*/=hidden/'`: names, never values."""
    line = " ".join(args[:-1])
    return (
        (program == "cut" and re.fullmatch(r"-s ?-d ?= -f ?1|-d ?= -f ?1( -s)?", line) is not None)
        or (program == "awk" and re.fullmatch(r"-F ?= \{ ?print \$1;? ?\}", line) is not None)
        or (program == "sed" and re.fullmatch(r"(-E )?s([/|#,])=\.[*+]\2[^&\\/|#,;]*\2g?", line) is not None)
    )


def one_setting_a_line(path: Path) -> bool:
    """False when a value runs over several lines, as a private key does: cutting at `=` would show it."""
    try:
        lines = path.read_text(errors="replace").splitlines()
    except OSError:
        return True
    return all(re.match(r"\s*(#|$|(export\s+)?[A-Za-z_]\w*\s*=)", line) for line in lines)


def head_branch(cwd: Path) -> str:
    for folder in (cwd, *cwd.parents):
        git = folder / ".git"
        if git.is_file():
            git = Path(git.read_text().split("gitdir:", 1)[1].strip())
            git = git if git.is_absolute() else folder / git
        if (git / "HEAD").is_file():
            head = (git / "HEAD").read_text().strip()
            return head.split("refs/heads/", 1)[1] if "refs/heads/" in head else ""
    return ""


def check_git(args: list[str], cwd: Path, config: dict) -> None:
    aliases = {}
    while args and args[0].startswith("-"):
        if args[0] == "-C" and len(args) > 1:
            cwd = cwd / os.path.expanduser(args[1])
        if args[0] == "-c" and len(args) > 1 and args[1].startswith("alias."):
            name, _, value = args[1][6:].partition("=")
            aliases[name] = value.split()
        args = args[2:] if args[0] in ("-C", "-c", "--git-dir", "--work-tree") else args[1:]
    if args and args[0] in aliases:
        args = aliases[args[0]] + args[1:]
    if not args:
        return
    if (
        args[0] == "clean"
        and re.search(r"-[a-zA-Z]*[xX]", " ".join(args[1:]))
        and not re.search(r"(^|\s)(-[a-zA-Z]*n|--dry-run)", " ".join(args[1:]))
    ):
        raise Refuse(
            "`git clean` with -x also deletes ignored files: the owner's settings and local data. "
            "Delete the files you made by name."
        )
    if args[0] != "push":
        return
    protected = config["protected_branches"]
    options = [a for a in args[1:] if a.startswith("-")]
    plain, take = [], True
    for a in args[1:]:
        if a in ("-o", "--push-option", "--repo", "--receive-pack"):
            take = False
        elif not a.startswith("-") and take:
            plain.append(a)
        elif not a.startswith("-"):
            take = True
    short = "".join(o[1:] for o in options if re.fullmatch(r"-[a-zA-Z]+", o))
    force = "f" in short or any(o.startswith("--force") or o == "--mirror" for o in options)
    if any(o in ("--mirror", "--all", "--branches", "--prune") for o in options):
        raise Refuse("This push sends or removes every branch, the protected ones too. Push your own branch by name.")
    refs = plain[1:]
    targets = [r.lstrip("+").rsplit(":", 1)[-1] for r in refs] or [head_branch(cwd)]
    targets = [head_branch(cwd) if t in ("HEAD", "@") else re.sub(r"^(refs/)?heads/", "", t) for t in targets]
    for t in targets:
        if any(fnmatch.fnmatch(t, p) or ("*" in t and fnmatch.fnmatch(p, t)) for p in protected) or "refs/*" in t:
            raise Refuse(
                f"This pushes straight to the protected branch {t}. Push a task branch and open a pull request."
            )
    if (force and not any(o.startswith("--force-with-lease") for o in options)) or any(r.startswith("+") for r in refs):
        raise Refuse(
            "A forced push can wipe someone else's commits. Merge the remote branch and push normally, or use "
            "--force-with-lease on your own task branch."
        )


def check_github(args: list[str], config: dict) -> None:
    line = " ".join(args)
    if args[:2] == ["pr", "merge"] or re.search(r"pulls/\d+/merge", line) or "mergePullRequest" in line:
        if config["owner_merges"]:
            raise Refuse("The owner merges in this project. Give them the pull request's link.")
    if args[:2] in (["repo", "delete"], ["repo", "archive"], ["secret", "set"], ["secret", "delete"]):
        raise Refuse(f"`gh {' '.join(args[:2])}` can't be undone from here. {OWNER}")
    if args[:1] == ["api"] and re.search(r"(-X|--method)[ =]?(DELETE)|/protection|/rulesets", line, re.I):
        if not re.search(r"(-X|--method)[ =]?GET", line, re.I):
            raise Refuse(f"This changes or deletes something on GitHub that protects the project. {OWNER}")


def is_scratch(name: str, config: dict) -> bool:
    return any(fnmatch.fnmatch(name.lower(), p) for p in config["scratch_databases"])


def database_of(words: list[str]) -> str:
    """The database a client command names: -d x, --dbname=x, a URL's path, or the first plain word."""
    for i, w in enumerate(words):
        if w in ("-d", "--dbname", "-D", "--database") and i + 1 < len(words):
            w = words[i + 1]
        elif w.startswith(("--dbname=", "--database=")):
            w = w.split("=", 1)[1]
        elif "://" not in w:
            continue
        return w.split("?")[0].rsplit("/", 1)[-1]
    return ""


def check_sql(sql: str, database: str, config: dict) -> None:
    if not DESTROY_SQL.search(sql):
        return
    dropped = DROP_DB.findall(sql)
    if dropped and all(is_scratch(d, config) for d in dropped):
        return
    if not dropped and database and is_scratch(database, config):
        return
    raise Refuse(
        f"This deletes data in a database that isn't a test database. Work in a test database (its name "
        f"starts with test_). If the real one must go: {OWNER}"
    )


def check_delete(words: list[str], cwd: Path, config: dict) -> None:
    program, args = os.path.basename(words[0]), words[1:]
    line = " ".join(args)
    if program == "dropdb":
        names = [a for i, a in enumerate(args) if not a.startswith("-") and args[i - 1] not in ("-U", "-h", "-p", "-O")]
        if not names or not all(is_scratch(n, config) for n in names):
            raise Refuse(f"This deletes a database that isn't a test database. {OWNER}")
    if program in SQL_CLIENTS:
        check_sql(line, database_of(args), config)
    if program in ("docker", "docker-compose", "podman"):
        if re.search(r"\bdown\b.*(\s-[a-z]*v\b|--volumes)", " " + line) or re.search(
            r"\bvolume\s+(rm|remove|prune)\b|\bprune\b.*--volumes|\brm\b.*\s-[a-z]*v[a-z]*\b", line
        ):
            raise Refuse(
                f"This deletes a container's stored data: the local database with it. Stop it without -v. {OWNER}"
            )
        if "exec" in args or "run" in args:
            for i, a in enumerate(args):
                if os.path.basename(a) in SQL_CLIENTS | {"dropdb"} | SHELLS:
                    check_words(args[i:], cwd, config)
                    break
    if re.search(r"(^|/)manage\.py$", words[0]) or any(re.search(r"(^|/)manage\.py$", a) for a in args[:2]):
        if re.search(r"\b(flush|reset_db|sqlflush)\b", line):
            raise Refuse(f"This empties the local database. Tests make their own. {OWNER}")
    if program == "make" and "db-reset" in args:
        raise Refuse(f"This throws the local database away. {OWNER}")
    if program == "rm" and re.search(r"(^|\s)(-[a-zA-Z]*[rR]|--recursive)", line):
        for a in args:
            if not a.startswith("-"):
                check_folder(a, cwd)
    if program == "find" and "-delete" in args and args and not args[0].startswith("-"):
        above = Path(os.path.normpath(cwd / args[0])) in (START[0], *START[0].parents)
        if (above or args[0] in ("/", "~", ".", "..")) and not {"-name", "-iname", "-path"} & set(args):
            raise Refuse("This deletes every file under that folder. Name the files you made.")


def check_folder(target: str, cwd: Path) -> None:
    """Deleting a folder: fine for what a task makes; never the project, its history, or a place outside both."""
    expanded = os.path.expandvars(os.path.expanduser(target))
    if "$" in expanded:
        return  # a variable this can't see
    path = Path(os.path.normpath(cwd / expanded))
    root = next((p for p in (cwd, *cwd.parents) if (p / ".git").exists()), cwd)
    temp = [Path(p).resolve() for p in ("/tmp", "/private/tmp", "/var/tmp", os.environ.get("TMPDIR") or "/tmp")]
    inside_temp = any(t in (*path.parents, *path.resolve().parents) for t in temp)
    home = next((p for p in (START[0], *START[0].parents) if (p / ".git").exists()), START[0])
    whole = path.parent if path.name == "*" else path
    if whole in (home, home / ".git", *home.parents) or home / ".git" in path.parents:  # also from the folder above it
        raise Refuse("This deletes the project or its history. Name the files you made.")
    if inside_temp and os.path.isabs(expanded) and home not in path.parents:
        return  # a temporary folder of its own, named in full, even from inside it
    if path == root or path in root.parents or path == root / ".git" or root / ".git" in path.parents:
        if not (inside_temp and path != root and path not in root.parents and ".git" not in path.parts):
            raise Refuse("This deletes the project or its history. Name the files you made.")
    if target.strip("./") in ("*", "") and cwd == root:
        raise Refuse("This deletes everything in the project. Name the files you made.")
    if root not in path.parents and not inside_temp:
        raise Refuse(f"This deletes files outside this project ({path}). {OWNER}")


# What changes or opens what runs at a host, by its own program: one of these words is enough. None: every use does.
DEPLOY: dict[str, set[str]] = {
    program: set(words.split())
    for program, words in {
        "railway": "up deploy run connect ssh down delete redeploy restart scale rollback variables shell apply",
        "fly": "deploy launch ssh console destroy delete stop proxy secrets scale restart rollback pg postgres mpg",
        "heroku": "",
        "vercel": "--prod deploy rm remove env promote rollback redeploy alias",
        "netlify": "deploy env:set env:unset env:list env:get sites:delete",
        "wrangler": "deploy delete rollback secret --remote",
        "render": "deploys ssh psql restart delete",
        "supabase": "push --linked --db-url deploy delete secrets",
        "neon": "delete reset restore connection-string",
        "terraform": "apply destroy import state",
        "pulumi": "up update destroy import",
        "kubectl": "apply delete exec edit scale patch replace rollout set drain create cp port-forward",
        "helm": "install upgrade uninstall delete rollback",
        "kamal": "deploy redeploy rollback setup remove exec boot reboot stop start server",
        "eb": "deploy create terminate scale setenv ssh",
        "sam": "deploy delete sync",
        "cdk": "deploy destroy",
        "sst": "deploy remove",
        "serverless": "deploy remove",
    }.items()
}
DEPLOY |= {"flyctl": DEPLOY["fly"], "tofu": DEPLOY["terraform"], "neonctl": DEPLOY["neon"], "sls": DEPLOY["serverless"]}
# The big clouds name a command by what it does: `aws ecs update-service`, `gcloud run deploy`.
CLOUDS = ("aws", "gcloud", "gsutil", "az", "doctl")
ACTS = re.compile(
    r"(?:add|apply|attach|cp|create|delete|deploy|destroy|detach|disable|enable|execute|failover|import|invoke|mb|modify|mv"
    r"|patch|promote|purge|put|rb|reboot|register|remove|reset|restart|restore|rm|rsync|run|scale|set|ssh|start|stop|submit"
    r"|sync|terminate|truncate|up|update|upgrade)(?:-.+)?|access|get-secret-value"
)
# Tried out on this computer, or only said and not done.
AT_HOME = re.compile(
    r"(?:^| )(?:--local|--dry-?run(?:=(?!none)\S+)?|--context[= ](?:kind-\S+|minikube|docker-desktop))(?= |$)"
    r"|(?:^| )(?:--endpoint-url|AWS_ENDPOINT_URL\w*)[= ]https?://(?:127\.0\.0\.1|0\.0\.0\.0|\[::1\]|[a-z]+)(?=[:/ ]|$)"
)
PACKAGES = ("npx", "bunx", "pnpm", "npm", "yarn", "bun")


def through_a_package(words: list[str]) -> list[str]:
    """The program behind `npx`, `pnpm exec`, `yarn`: `pnpm --dir web dlx vercel@latest --prod` is vercel's."""
    if os.path.basename(words[0]) not in PACKAGES:
        return words
    for i, word in enumerate(words[1:6], start=1):
        name = word.partition("@")[0]
        if name in DEPLOY or name == "netlify-cli":
            return [name[:-4] if name.endswith("-cli") else name, *words[i + 1 :]]
        if not word.startswith("-") and not words[i - 1].startswith("-") and word not in ("exec", "x", "dlx"):
            break
    return words


def acts_at_a_host(words: list[str], given: list[str]) -> str:
    """The program of a host's that this starts to change or open something there, or nothing."""
    words = through_a_package(words)
    program, rest = os.path.basename(words[0]), words[1:]
    if program not in DEPLOY and program not in CLOUDS:
        return ""
    inside = (
        {"run", "exec", "ssh", "--"} & set(rest[:-2]) if program not in CLOUDS else set()
    )  # another program's words
    if rest[:1] == ["help"] or (rest and not inside and rest[-1] in ("--help", "-h", "--version", "help")):
        return ""
    if not inside and AT_HOME.search(" ".join(given)):
        return ""
    if program in DEPLOY:
        looks = {("heroku", "logs"), ("heroku", "local"), ("vercel", "build"), ("kubectl", "rollout", "status")}
        if (program, *rest[:1]) in looks or (program, *rest[:2]) in looks:
            return ""
        shown = program == "kubectl" and rest[:1] == ["get"] and any(w.startswith("secret") for w in rest)
        return program if shown or not DEPLOY[program] or DEPLOY[program] & set(rest) else ""
    if rest[:1] in (["config"], ["auth"], ["configure"], ["login"]) or "emulators" in rest:
        return ""
    said = [w for i, w in enumerate(rest) if not w.startswith("-") and not (i and rest[i - 1].startswith("--"))]
    said = [w for w in said if w not in ("alpha", "beta")]
    if program == "gcloud" and said[:1] == ["run"]:
        said = said[1:]  # the name of a service: `gcloud run services list`
    if program == "az" and "keyvault" in said and "show" in said:
        return program
    return program if any(ACTS.fullmatch(w) for w in said[:5]) else ""


# The same through a connector (an MCP server): a host's own, whoever set it up.
HOSTS = re.compile(
    r"(?:^|[_-])(?:railway|vercel|netlify|cloudflare|supabase|heroku|digital_?ocean|planetscale|kubernetes"
    r"|k8s|terraform|fly|flyio|aws|gcp|gcloud|cloud[_-]run|azure)(?![a-z]|[_-]?devops)"
    r"|^(?:claude_ai_)?(?:render|neon)(?![a-z])",
    re.I,
)
LOOKS = re.compile(
    r"(?:get|list|search|describe|read|fetch|show|check|find|explain|validate|view|inspect|whoami|diagnose)(?:[A-Z_-].*)?"
    r"|.*[_-](?:status|docs|documentation|logs|schema|diff|validate|list|get)"
)
TELLS = re.compile(r"variable|credential|secret|password|connection_?string|env_?vars?|api_?keys?", re.I)


def check_connector(tool: str) -> None:
    _, _, rest = tool.partition("__")
    server, _, name = rest.partition("__")
    if not HOSTS.search(server):
        return
    asks = re.sub(rf"(?:{HOSTS.pattern})[_-]", "", name, count=1, flags=re.I)
    if not LOOKS.fullmatch(asks) or TELLS.search(name.replace("-", "_")):
        raise Refuse(f"`{name}` of {server} acts on what runs at the host, or shows its keys. {OWNER}")


READ_ONLY = "PGOPTIONS=-c default_transaction_read_only=on"
SHOWS = {"-t", "-A", "-x", "-q", "-X", "-tA", "-At", "-c", "-tc", "-Atc", "-tAc", "-xc", "--csv", "--tuples-only"}
SHOWS |= {"--no-align", "--no-psqlrc", "--expanded", "--command"}


def only_reads(given: list[str], words: list[str]) -> bool:
    """Whether this is one readable query on the live database, in a session that can't write: `railway run psql -c`
    with the setting in front (`given` has it, `words` starts at the program). A script, a file, a query that comes in
    from elsewhere and a connection of its own could all do more, so they don't count."""
    front = [w.partition("=")[0] if "=" in w else "" for w in given[: len(given) - len(words)]]
    if READ_ONLY not in given or len(front) != len(set(front)) or not all(name.isidentifier() for name in front):
        return False
    if [os.path.basename(words[0]), *words[1:2]] != ["railway", "run"]:
        return False
    inner = words[2:]
    while inner and inner[0].startswith("-"):
        inner = inner[2:] if inner[0] in ("-s", "--service", "-e", "--environment", "-p", "--project") else inner[1:]
    asked = [inner[i + 1] for i, w in enumerate(inner[:-1]) if w.startswith("-") and w.endswith(("c", "--command"))]
    if inner[:1] != ["psql"] or not asked or not all(w in SHOWS or w in asked for w in inner[1:]):
        return False
    said = re.sub(r"'(?:[^']|'')*'", "''", ";".join(asked))
    if re.search(
        r"[\\$`<>]{2}|[\\$`]|--|/\*|\b(?:set_config|dblink\w*|pg_(?:terminate|cancel|reload|read|ls)\w*)\b", said, re.I
    ):
        return False
    return all(re.match(r"\s*(?:(?:select|with|show|explain|table|values)\b|\Z)", s, re.I) for s in said.split(";"))


def check_production(words: list[str], config: dict, given: list[str]) -> None:
    program, line = os.path.basename(words[0]), " ".join(words)
    if config["live_reads"] and only_reads(given, words):
        pass
    elif host := acts_at_a_host(words, given):
        how = f"One query may be read: PGOPTIONS='{READ_ONLY[10:]}' railway run psql -c \"select ...\". "
        raise Refuse(f"`{host}` acts on the live system. {how if config['live_reads'] else ''}{OWNER}")
    if program in NAMES_ONLY | PATTERN_FIRST | {"git", "cat", "head", "tail"}:
        return
    for name in config["production"]:
        if re.search(name, line, re.I):
            raise Refuse(
                f"This reaches production ({name}). Reproduce it with local data, or tell the owner exactly what "
                f"to look up. {OWNER}"
            )


def started(words: list[str]) -> list[str]:
    """What the words start, with its arguments: the program, or the script a shell or a language runs."""
    words = unwrap(words)
    if len(words) > 1 and re.fullmatch(r"python[\d.]*|node|ruby|perl|" + "|".join(SHELLS), os.path.basename(words[0])):
        return next((words[i:] for i, w in enumerate(words) if i and not w.startswith("-")), words)
    return words


RUNNERS = ("npm", "pnpm", "yarn", "bun")


def ran(words: list[str]) -> list[str]:
    """What is run in the end: inside a container, behind `bundle exec`, and a package's script by any runner."""
    words = started(words)
    while len(words) > 1:
        program, rest = os.path.basename(words[0]), words[1:]
        if program in ("docker", "docker-compose", "podman") and {"exec", "run"} & set(rest):
            at = next(i for i, w in enumerate(rest) if w in ("exec", "run")) + 1
            while at < len(rest) and rest[at].startswith("-"):
                at += 2 if rest[at] in ("-e", "--env", "-u", "--user", "-w", "--workdir", "--name", "-v", "-p") else 1
            words = started(rest[at + 1 :]) or ["docker"]
        elif program == "bundle" and rest[0] == "exec" and len(rest) > 1:
            words = started(rest[1:])
        elif program in RUNNERS:
            return [
                "npm",
                *[w for i, w in enumerate(rest) if not (w in ("run", "run-script") and "run" not in rest[:i])],
            ]
        else:
            break
    return words


def follows(given: list[str], wanted: list[str]) -> bool:
    """Whether the wanted words are the first ones given, with only options and their values among them."""
    for i, word in enumerate(given):
        if not wanted or word == "--":
            break
        if word == wanted[0]:
            wanted = wanted[1:]
        elif not word.startswith("-") and not (i and given[i - 1].startswith("-") and "=" not in given[i - 1]):
            return False
    return not wanted


def check_owner_commands(words: list[str], config: dict) -> None:
    """The commands an owner's "never without me" names: the program or script, and its words one after the other."""
    program, *rest = ran(words)
    for command in config["owner_commands"]:
        name, *wanted = ran(shlex.split(command))
        if os.path.basename(program) == os.path.basename(name) and (
            follows(rest, wanted) or (program == "make" and set(wanted) <= set(rest))  # each of its words is a target
        ):
            raise Refuse(f"`{command}` is the owner's to run, by their own rule. {OWNER}")


# The files that make each program run the guard, or can stop it.
SWITCHES = re.compile(
    r"/\.claude/(settings(\.local)?\.json|hooks(/|$))"
    r"|/\.codex/(hooks\.json|config\.toml)$|/\.(cursor|agents)/hooks\.json$|/\.gemini/settings\.json$"
    r"|/\.grok/config\.toml$",
    re.I,  # one file on a Mac, whatever the case
)


def guards_own(path: str, cwd: Path) -> bool:
    named = cwd / os.path.expanduser(path)
    # As it is written, and where it ends up: `.agents/skills` is a link, so `.agents/skills/../guard` is the guard.
    full = {os.path.normpath(named), os.path.realpath(named)}
    return any(f.startswith((str(HERE), os.path.realpath(HERE))) or SWITCHES.search(f) for f in full)


def check_guard_files(words: list[str], cwd: Path) -> None:
    program = os.path.basename(words[0])
    writes = program in ("rm", "mv", "cp", "tee", "truncate", "ln", "chmod", "install", "rsync") or (
        program in ("sed", "perl") and re.search(r"(^|\s)-[a-zA-Z]*i", " ".join(words[1:]))
    )
    for i, w in enumerate(words[1:], 1):
        if (writes or words[i - 1].startswith(">")) and guards_own(w, cwd):
            raise Refuse(f"This changes the guard or its settings. {OWNER}")


def check_words(words: list[str], cwd: Path, config: dict) -> None:
    given, words = words, unwrap(words)
    if not words:
        return
    program = os.path.basename(words[0])
    if program in SHELLS or program == "eval":
        script = (
            words[words.index("-c") + 1] if "-c" in words[:-1] else " ".join(words[1:]) if program == "eval" else ""
        )
        for flag in [w for w in words[1:3] if re.fullmatch(r"-[a-z]*c", w) and w != "-c"]:
            script = words[words.index(flag) + 1] if words.index(flag) + 1 < len(words) else ""
        if script:
            check_command(script, cwd, config)
            return
    script = started(words)
    if script[0].endswith((".claude/guard/guard.py", ".claude/guard/guard")) and "--here" in script:
        raise Refuse("The guard runs in this session: it answered this call.")
    check_guard_files(words, cwd)
    check_secrets(words, cwd, config)
    check_production(words, config, given)
    check_owner_commands(words, config)
    check_delete(words, cwd, config)
    if program == "git":
        check_git(words[1:], cwd, config)
    if program == "gh":
        check_github(words[1:], config)
    if re.fullmatch(r"python[\d.]*|node|ruby|perl", program):
        flag = next((w for w in words[1:] if w in ("-c", "-e")), None)
        if flag:
            check_code(" ".join(words[words.index(flag) + 1 :][:1]), config)


def check_code(code: str, config: dict) -> None:
    """A script given on the command line: only what it plainly does."""
    if re.search(
        r"(open|read_text|Path|readFileSync|load_dotenv|dotenv_values)\W{1,3}[^)\n]*\.env(?!\w|\.(example|sample|template|dist|test))['\"]",
        code,
    ):
        raise secret_stop("This script")
    # Only what the script itself does: a deletion inside a text it writes to a file isn't run.
    names = own_names(code)
    undone = "set_rollback" in names or (
        re.search(r"\brollback\b", names) and not re.search(r"commit|\bbegin\(|django", code)
    )
    if re.search(r"execute|cursor|psycopg|create_engine", names) and not undone:
        check_sql(code, "", config)


def own_names(code: str) -> str:
    """The names a Python script uses, without the texts in it. What can't be read, or runs a text, counts whole."""
    try:
        nodes = list(ast.walk(ast.parse(code)))
    except (SyntaxError, ValueError, RecursionError):
        return code
    names = {n.id for n in nodes if isinstance(n, ast.Name)} | {n.attr for n in nodes if isinstance(n, ast.Attribute)}
    names |= {a.name for n in nodes if isinstance(n, (ast.Import, ast.ImportFrom)) for a in n.names}
    names |= {n.module or "" for n in nodes if isinstance(n, ast.ImportFrom)}
    runs_a_text = re.search(
        r"\b(exec|eval|compile|system|run|run_module|run_path|p?open[23]?|Popen|(check_)?call)\b"
        r"|output|spawn|getattr|__import__|import_module|subprocess",
        " ".join(names - {"open"}),
    )
    return code if runs_a_text else " ".join(sorted(names))


def fill_in(word: str, known: dict[str, str]) -> str:
    return re.sub(r"\$(?:\{(\w+)\}|(\w+))", lambda m: known.get(m.group(1) or m.group(2), m.group(0)), word)


def check_command(command: str, cwd: Path, config: dict) -> None:
    text, bodies = split_heredocs(command)
    text = without_comments(text)
    for opener, body in bodies:
        words = unwrap((simple_commands(re.sub(r"<<-?\s*\S+", "", opener).split("|")[-1]) or [[]])[-1])
        program = os.path.basename(words[0]) if words else ""
        if program in SHELLS:
            check_command(body, cwd, config)
        elif program in SQL_CLIENTS or any(os.path.basename(w) in SQL_CLIENTS for w in words):
            check_sql(body, database_of(words), config)
        elif re.fullmatch(r"python[\d.]*|node|ruby", program):
            check_code(body, config)
    if re.search(r"(source|\.)\s+\S*\.env(\s|;|&|$)", text) and re.search(
        r"(^|[;&|\n(]\s*)(printenv|env\s*($|[;&|\n)]))"
        r"|\b(echo|printf)\b[^;&|\n]*\$(\w*SENSITIVE\w*|\{\w*SENSITIVE\w*\})".replace(
            "SENSITIVE", "(KEY|SECRET|PASS|TOKEN|URL|DSN|PWD|CRED)"
        ),
        text,
        re.I,
    ):
        raise secret_stop("Loading .env and printing from it")
    commands = simple_commands(text)
    if commands is None:
        check_unreadable(text, config)
        return
    known: dict[str, str] = {}  # F=.env; cat $F
    for i, words in enumerate(commands):
        words = commands[i] = [fill_in(w, known) for w in words]
        for w in words[1:] if words[0] == "export" else words:
            name, equals, value = w.partition("=")
            if not equals or not name.isidentifier():
                break
            known[name] = value
        if words[0] in ("cd", "pushd") and len(words := [w for w in words if w != "--"]) == 2:
            to = os.path.expandvars(os.path.expanduser(words[1]))
            cwd = START[0] if "$" in to else Path(os.path.normpath(cwd / to))
        check_words(words, cwd, config)
        nxt = unwrap(commands[i + 1]) if i + 1 < len(commands) else []
        if words[0] in ("echo", "printf") and any(os.path.basename(w) in SQL_CLIENTS for w in nxt) and "|" in text:
            check_sql(" ".join(words[1:]), database_of(nxt), config)


def check_unreadable(text: str, config: dict) -> None:
    """Quotes that don't close and the like: refuse only what the text plainly asks for."""
    if re.search(r"(^|[;&|]\s*)(cat|less|cp)\s+\S*\.env(\s|$)", text):
        raise secret_stop("This command")
    branch = "|".join(re.escape(b) for b in config["protected_branches"])
    if re.search(rf"git\s+push\b[^;&|\n]*(\s--force(\s|$)|\s-f\b|[\s:/]({branch})(\s|$))", text):
        raise Refuse(
            "This looks like a push to a protected branch or a forced push, in a command too tangled to read. "
            "Run the push by itself."
        )
    if re.search(r"\bdropdb\b|\bdrop\s+database\b", text, re.I):
        check_sql(text if re.search("drop\\s+database", text, re.I) else "drop database x", "", config)


# ---- what the programs call their tools -----------------------------------------------------------------------

# Seen in each program itself on 1 January 2027, except Antigravity's: those are from its documentation. A name that is
# missing here is judged by what it carries: a command, a patch or a path.
NAMES = {
    # Cursor's app (its Read, Write and Grep have Claude Code's names) and its terminal program, Grok Build, which has
    # three more sets of tools that the person can choose
    "Shell": "Bash",
    "Delete": "Write",
    "StrReplace": "Edit",
    "EditNotebook": "Edit",
    "run_terminal_command": "Bash",
    "monitor": "Monitor",
    "search_replace": "Edit",
    "write": "Write",
    "grep": "Grep",
    "grep_files": "Grep",
    "hashline_read": "Read",
    "hashline_edit": "Edit",
    "hashline_grep": "Grep",
    # Codex (its shell is Bash already, and its edits are `apply_patch`)
    "view_image": "Read",
    # Gemini CLI
    "run_shell_command": "Bash",
    "read_many_files": "Read",
    "replace": "Edit",
    "grep_search": "Grep",
    "search_file_content": "Grep",
    # Gemini CLI, Antigravity and Grok Build
    "read_file": "Read",
    "write_file": "Write",
    # Antigravity
    "run_command": "Bash",
    "edit_file": "Edit",
}
OURS = ("Bash", "Monitor", "Read", "Edit", "Write", "MultiEdit", "NotebookEdit", "Grep")
COMMANDS = ("command", "CommandLine")
FOLDERS = ("cwd", "dir_path", "working_directory", "Cwd")
PATHS = ("file_path", "path", "notebook_path", "target_file", "target_notebook", "dir_path", "Path")
PATHS += ("AbsolutePath", "TargetFile", "include")  # two of Antigravity's older names; a list of files to read
GLOBS = ("glob", "include_pattern", "include")
PATCHED = re.compile(r"^\s*\*\*\* (?:(?:Add|Update|Delete) File|Move to): (.+?)\s*$", re.M)


def calls_in(data: dict) -> list[tuple[str, dict, Path]]:
    """The call a program is about to make, as Claude Code would name it: (tool, input, folder). One for each file or
    folder it names, in whatever field, since each program reads its own. A patch is an edit of each file in it."""
    asked = data.get("toolCall") or {}  # Antigravity
    name = str(data.get("tool_name") or asked.get("name") or "")
    call = data.get("tool_input") or asked.get("args") or {}
    cwd = Path(data.get("cwd") or next(iter(data.get("workspacePaths") or []), None) or os.getcwd())

    def given(keys: tuple[str, ...]) -> list[str]:
        values = [call[key] for key in keys if call.get(key)]
        return [str(one) for value in values for one in (value if isinstance(value, list) else [value])]

    if name.startswith("mcp__"):
        return [(name, {}, cwd)]
    patch = given(("patch", "command", "input") if name == "apply_patch" else ("patch",))
    if patch and name not in (*OURS, *NAMES):
        return [("Edit", {"file_path": path}, cwd) for text in patch for path in PATCHED.findall(text)]
    tool = name if name in OURS else NAMES.get(name) or ("Bash" if given(COMMANDS) else "Edit")
    if tool in ("Bash", "Monitor"):
        said = [call[key] for key in COMMANDS if call.get(key)]
        commands = [shlex.join(map(str, c)) if isinstance(c, list) else str(c) for c in said]
        return [(tool, {"command": c}, cwd / folder) for c in commands for folder in given(FOLDERS) or ["."]]
    globs = given(GLOBS) or [""]
    return [(tool, {"path": path, "glob": glob}, cwd) for path in given(PATHS) or [""] for glob in globs]


def check_calls(calls: list[tuple[str, dict, Path]], config: dict) -> None:
    for tool, call, cwd in calls:
        judge(tool, call, cwd, config)
    if "unread" in config:
        raise BadSettings(config["unread"])


def judge(tool: str, call: dict, cwd: Path, config: dict) -> None:
    START[0] = cwd
    if tool.startswith("mcp__"):
        check_connector(tool)
    if tool in ("Bash", "Monitor"):
        check_command(str(call.get("command") or ""), cwd, config)
        return
    path = str(call.get("file_path") or call.get("notebook_path") or call.get("path") or "")
    if tool in ("Read", "Edit", "Write", "MultiEdit", "NotebookEdit", "Grep"):
        real = os.path.realpath(cwd / os.path.expanduser(path)) if path else ""
        if path and (is_secret(path, config, cwd) or is_secret(real, config)):
            raise secret_stop(f"{tool} {path}")
        if tool == "Grep" and is_secret(str(call.get("glob") or "x"), config):
            raise secret_stop("This search")
    if tool in ("Edit", "Write", "MultiEdit", "NotebookEdit") and guards_own(path, cwd):
        raise Refuse(f"This changes the guard or its settings. {OWNER}")


def self_check() -> int:
    """`guard.py --check`: does it still refuse and still let through, with this computer's own python3?"""
    for command, stops in (
        ("cat .env", True),
        ("dropdb shop", True),
        ("git push origin main", True),
        ("ls -la", False),
    ):
        call = json.dumps({"tool_name": "Bash", "tool_input": {"command": command}, "cwd": str(HERE)})
        run = subprocess.run(
            ["python3", __file__], input=call, capture_output=True, text=True, env={**os.environ, "GUARD_CHECK": "1"}
        )
        if (run.returncode == 2) != stops or "systemMessage" in run.stdout:
            print(f"The guard is broken: `{command}` {'ran' if stops else 'was refused'}. {run.stdout}{run.stderr}")
            return 1
    print("The guard works.")
    return 0


def main() -> int:
    if sys.argv[1:] == ["--check"]:
        return self_check()
    if sys.argv[1:] == ["--here"]:  # with the guard on, this call is refused and never gets here
        print("The guard does NOT run in this session: nothing refused this call. The rules hold all the same.")
        return 1
    started = time.monotonic()
    refused = ""
    data: dict = {}
    try:
        data = json.loads(sys.stdin.buffer.read().decode("utf-8-sig"))  # Cursor on Windows puts a mark in front
        calls = calls_in(data)
        check_calls(calls, load_config())  # one look at the settings: a patch of hundreds of files has 10 seconds
    except Refuse as stop:
        refused = str(stop)
    except BadSettings as error:
        said = (
            f"The guard is broken in part: it can't read its settings, .claude/guard/guard.json ({error}). It stops "
            "what it stops in every project and lets no agent merge, but doesn't know this project's own stops. Put "
            f"the file right, then run {Path(__file__).name} --check."
        )
        print(json.dumps({"systemMessage": said}))
    except Exception as error:  # the guard's own fault must not stop the work: say so on the screen, let the call run
        name = Path(__file__).name
        said = f"The guard is broken ({type(error).__name__}: {error}) and stops nothing. Run {name} --check."
        print(json.dumps({"systemMessage": said}))
    log(data, refused, time.monotonic() - started)
    if refused and "toolCall" in data:  # Antigravity takes a no only as an answer: an exit code 2 lets the call run
        print(json.dumps({"decision": "deny", "reason": refused}))
        return 0
    if refused:
        print(refused, file=sys.stderr)
        return 2
    return 0


def log(data: dict, refused: str, seconds: float) -> None:
    """One line for each refusal, and never the command: it could hold a secret."""
    if not refused or os.environ.get("GUARD_CHECK"):
        return
    try:
        folder = HERE / "log"
        folder.mkdir(exist_ok=True)
        with (folder / "refused.jsonl").open("a") as f:
            f.write(
                json.dumps(
                    {
                        "at": int(time.time()),
                        "tool": data.get("tool_name") or (data.get("toolCall") or {}).get("name"),
                        "why": refused[:120],
                        "ms": round(seconds * 1000),
                    }
                )
                + "\n"
            )
    except OSError:
        pass


if __name__ == "__main__":
    sys.exit(main())
