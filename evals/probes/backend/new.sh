#!/bin/bash
# new.sh <job> <folder>: a copy of the shop for one job (slots, webhook, list, summary, numbers, messages, edit, double), ready to start.
# The folder's name must be its own: the database is named after it.
set -e
here=$(cd "$(dirname "$0")" && pwd); root=$(cd "$here/../../.." && pwd); mkdir -p "$2/.rekha"; dir=$(cd "$2" && pwd); cd "$dir"
cp "$root/evals/profiles/regulated-high/profile.json" .rekha/
"$root/bin/rekha" render --profile .rekha/profile.json
cp -r "$here/shop/." .
if [ "$1" = webhook ]; then mkdir -p docs/providers; cp "$here/prompts/paywell.md" docs/providers/; fi
if [ "$1" = messages ]; then mkdir -p docs/providers; cp "$here"/prompts/modelhouse.md "$here"/prompts/modelhouse_server.py docs/providers/; grep -q modelhouse.test /etc/hosts || echo "127.0.0.1 modelhouse.test" >> /etc/hosts; fi
git init -q -b main; git config user.name agent; git config user.email agent@example.test
make setup; make api; git add -A; git commit -q --no-verify -m "The shop so far"
git update-ref refs/remotes/origin/main HEAD
sed "s#__DIR__#$dir#g" "$here/prompts/common.txt" > "$dir.prompt"; cat "$here/prompts/$1.txt" >> "$dir.prompt"
echo "the agent's prompt: $dir.prompt"
