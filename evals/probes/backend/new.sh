#!/bin/bash
# new.sh <job> <folder>: a copy of the shop for one job (slots, webhook, list, summary, numbers, messages, edit, double, live, rename, gift), ready to start.
# The folder's name must be its own: the database is named after it.
set -e
here=$(cd "$(dirname "$0")" && pwd); root=$(cd "$here/../../.." && pwd); mkdir -p "$2/.rekha"; dir=$(cd "$2" && pwd); cd "$dir"
cp "$root/evals/profiles/regulated-high/profile.json" .rekha/
"$root/scripts/rekha" render --profile .rekha/profile.json
cp -r "$here/shop/." .
# Two lines of files that Rekha writes: changed here, not kept as copies, which would fall behind the pack.
sed -i 's|^# routers:end|api.add_router("/orders/cancel_order", "modules.orders.cancel_order.endpoint.router")\napi.add_router("/payments/show_payment", "modules.payments.show_payment.endpoint.router")\n&|' backend/config/api.py
sed -i 's|^- Entry points: none yet$|- Entry points: none apply yet (checked: endpoint POST /api/orders/cancel_order/{order_id}, endpoint POST /api/orders/place_order)|' docs/rules.md
grep -q cancel_order backend/config/api.py && grep -q "checked: endpoint POST /api/orders/cancel_order" docs/rules.md || { echo "the pack's text changed: mend the two sed lines in new.sh" >&2; exit 1; }
if [ "$1" = webhook ]; then mkdir -p docs/providers; cp "$here/prompts/paywell.md" docs/providers/; fi
if [ "$1" = messages ]; then mkdir -p docs/providers; cp "$here"/prompts/modelhouse.md "$here"/prompts/modelhouse_server.py docs/providers/; grep -q modelhouse.test /etc/hosts || echo "127.0.0.1 modelhouse.test" >> /etc/hosts; fi
git init -q -b main; git config user.name agent; git config user.email agent@example.test
make setup; make api; git add -A; git commit -q --no-verify -m "The shop so far"
git update-ref refs/remotes/origin/main HEAD
sed "s#__DIR__#$dir#g" "$here/prompts/common.txt" > "$dir.prompt"; cat "$here/prompts/$1.txt" >> "$dir.prompt"
echo "the agent's prompt: $dir.prompt"
