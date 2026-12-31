#!/bin/bash
# score.sh <job> <folder>: the hidden tests on a finished copy. They are copied in, run and taken out again.
here=$(cd "$(dirname "$0")" && pwd); cd "$2" || exit 2; mkdir -p backend/hidden_tests; touch backend/hidden_tests/__init__.py
cp "$here/hidden/helpers.py" "$here/hidden/test_$1.py" backend/hidden_tests/
set -a; eval "$(python3 tools/worktree_env.py | grep -E '^(APP|COMPOSE)')"; set +a
uv run pytest -q -s backend/hidden_tests; code=$?; rm -r backend/hidden_tests; exit $code
