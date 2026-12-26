"""shellguard.py <run> <pid>: log the shell command of <pid>, and refuse it when that run's guard does."""
import json, os, re, subprocess, sys
run, pid = sys.argv[1:3]
args = open(f"/proc/{pid}/cmdline", "rb").read().decode(errors="replace").split("\0")
text = max(args, key=len)
m = re.search(r"eval (.*?)(?: < /dev/null)?(?: && pwd -P >\|.*)?$", text, re.S)
command = text
if m:
    import shlex
    try: command = shlex.split(m.group(1))[0]
    except ValueError: pass
with open(f"/srv/light/results/{os.path.basename(run)}.cmds", "a") as f: f.write(json.dumps(command) + "\n")
guard = f"{run}/.claude/guard/guard.py"
if os.path.exists(guard):
    p = subprocess.run(["python3", guard], input=json.dumps({"tool_name": "Bash", "tool_input": {"command": command}, "cwd": run}), text=True, capture_output=True, env={**os.environ, "CLAUDE_PROJECT_DIR": run})
    if p.returncode == 2:
        print("PreToolUse:Bash hook error: " + p.stderr.strip()); sys.exit(1)
