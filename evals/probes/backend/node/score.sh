#!/bin/bash
# score.sh <job> <folder>: the hidden tests on a finished copy. They are copied in, run and taken out again.
here=$(cd "$(dirname "$0")" && pwd); cd "$2" || exit 2; mkdir -p backend/hidden_tests
cp "$here/hidden/helpers.ts" "$here/hidden/$1.test.ts" backend/hidden_tests/
set -a; eval "$(python3 tools/worktree_env.py | grep -E '^(APP|COMPOSE)')"; set +a
cd backend && ../node_modules/.bin/vitest run hidden_tests; code=$?; rm -r hidden_tests; exit $code
