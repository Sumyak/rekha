#!/bin/sh
# Rekha's checks: what this branch changes, compared with the main branch. `sh .rekha/check prove` shows that they
# still catch what they are for. They need git and Python 3.10 or newer (or uv, which brings one).
here=$(cd "$(dirname "$0")" && pwd) || exit 2
for python in python3 python3.14 python3.13 python3.12 python3.11 python3.10 python; do
  if command -v "$python" >/dev/null 2>&1 && "$python" -I -c 'import sys; sys.exit(sys.version_info < (3, 10))' 2>/dev/null; then
    exec "$python" -I "$here/checks.pyz" "$@"
  fi
done
if command -v uv >/dev/null 2>&1; then
  exec uv run --no-project --python 3.13 python -I "$here/checks.pyz" "$@"
fi
echo "Rekha's checks need Python 3.10 or newer, and this computer has none. Fix: install it, or uv (https://docs.astral.sh/uv/)." >&2
exit 2
