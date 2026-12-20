#!/bin/sh
# Claude Code's Stop hook (written by Rekha, owned): runs the fast check through tools/guard/hook.py
# before the agent says it is done (R-DONE, section 05 moment 3); a block is its JSON on stdout. It never
# traps the agent: without uv, or when the guard fails, it exits 0 (a Stop hook's exit 2 would keep the
# agent from stopping), and pre-push and CI are the backstop. Shell builtins only.
here=${0%/*}
[ "$here" = "$0" ] && here=.
root=$(cd -- "$here/../.." && pwd -P) || exit 0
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
[ -n "$uv" ] || exit 0
# uv's own folder goes last on PATH, so the checks the guard runs (make, uv run) find it too.
PATH=${PATH:+$PATH:}$uv_dir
export PATH
cd / || exit 0
"$uv" run --no-project --no-config --offline --no-python-downloads --quiet --python 3.13 python -I -S "$root/tools/guard/hook.py" stop
exit 0
