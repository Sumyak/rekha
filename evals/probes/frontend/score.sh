#!/bin/bash
# score.sh <job> <folder> [playwright options]: the hidden browser tests on a finished copy. Copied in, run and taken out again.
here=$(cd "$(dirname "$0")" && pwd); job=$1; cd "$2/frontend" || exit 2; shift 2
mkdir -p e2e/hidden; cp "$here/hidden/kit.ts" "$here/hidden/$job.spec.ts" e2e/hidden/
pnpm exec playwright test e2e/hidden --trace off --output /tmp/hidden-results-$$ "$@"; code=$?; rm -r e2e/hidden; exit $code
