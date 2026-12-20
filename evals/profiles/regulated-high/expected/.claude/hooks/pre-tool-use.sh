#!/bin/sh
# Claude Code's PreToolUse and PreSkillShellCommand hook (written by Rekha, owned). It only finds uv and
# hands the call on stdin to tools/guard/hook.py, which decides (section 05, "Hooks are code too").
# Python runs with -I -S and no project: the guard is standard library only. It fails closed: without
# uv, or when the guard can't run, the call is blocked (exit 2), and any exit but 0 (allow, or the
# ask JSON on stdout) and 2 (block) becomes 2. Shell builtins only, so it works with any PATH.
here=${0%/*}
[ "$here" = "$0" ] && here=.
root=$(cd -- "$here/../.." && pwd -P) || {
  echo "The guard blocked this call: it can't find the repo from $0. Fix: tell the owner and paste them this message." >&2
  exit 2
}
# No project code runs here: not the repo's .venv (found from the working folder, VIRTUAL_ENV,
# CONDA_PREFIX or a PATH entry inside the repo) nor its .pth files, and not a uv an agent wrote into
# the repo. So PATH is cleaned before uv is looked up: only absolute folders that resolve outside the
# repo (a link from outside into it counts as inside) stay. The guard reads the folder each call runs
# in from its input, not from this process, so it starts from /.
# inside FOLDER: whether the folder is the repo or in it, compared as folders on disk (-ef), so a
# path typed in another letter case on a case-insensitive disk still counts.
inside() {
  d=$1
  while [ -n "$d" ]; do
    if [ "$d" -ef "$root" ]; then
      return 0
    fi
    d=${d%/*}
  done
  return 1
}
unset VIRTUAL_ENV CONDA_PREFIX PYTHONPATH PYTHONHOME PYTHONSTARTUP
set -f
clean=
old_ifs=$IFS
IFS=:
for dir in $PATH; do
  case $dir in
    /*) real=$(cd -P -- "$dir" 2>/dev/null && pwd -P) || real= ;;
    *) real= ;;
  esac
  if [ -n "$real" ] && ! inside "$real"; then
    clean=${clean:+$clean:}$real
  fi
done
IFS=$old_ifs
set +f
PATH=$clean
uv=$(command -v uv 2>/dev/null) || uv=
case $uv in
  /*) ;;
  *) uv= ;;
esac
if [ -z "$uv" ]; then
  for dir in "$HOME/.local/bin" /opt/homebrew/bin /usr/local/bin; do
    if [ -x "$dir/uv" ]; then
      uv=$dir/uv
      break
    fi
  done
fi
uv_dir=
if [ -n "$uv" ]; then
  uv_dir=$(cd -P -- "${uv%/*}" 2>/dev/null && pwd -P) || uv_dir=
  if [ -z "$uv_dir" ] || inside "$uv_dir"; then
    uv= uv_dir=
  else
    uv=$uv_dir/uv
  fi
fi
if [ -z "$uv" ]; then
  echo "The guard blocked this call: uv isn't installed (outside this repo), so the guard can't check it." >&2
  echo "Fix: install uv (https://docs.astral.sh/uv/getting-started/installation/), then retry." >&2
  exit 2
fi
# uv's own folder goes last on PATH, so the checks the guard runs (make, uv run) find it too.
PATH=${PATH:+$PATH:}$uv_dir
export PATH
cd / || exit 2
"$uv" run --no-project --no-config --offline --no-python-downloads --quiet --python 3.13 python -I -S "$root/tools/guard/hook.py" pre-tool-use
code=$?
if [ "$code" -ne 0 ] && [ "$code" -ne 2 ]; then
  echo "The guard blocked this call: the guard didn't run (exit $code)." >&2
  echo "Fix: run make setup so Python 3.13 is installed for uv, then retry; if it still fails, tell the owner and paste them this message." >&2
  exit 2
fi
exit "$code"
