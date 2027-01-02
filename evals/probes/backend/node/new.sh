#!/bin/bash
# new.sh <job> <folder>: the same shop on the Node pack, for one job (slots, webhook, list, summary, numbers), ready to start.
# The folder's name must be its own: the database is named after it.
set -e
here=$(cd "$(dirname "$0")" && pwd); root=$(cd "$here/../../../.." && pwd); mkdir -p "$2/.rekha"; dir=$(cd "$2" && pwd); cd "$dir"
cp "$root/evals/profiles/node-high/profile.json" .rekha/
"$root/scripts/rekha" render --profile .rekha/profile.json
cp -r "$here/shop/." .
# Lines of files that Rekha writes: changed here, not kept as copies, which would fall behind the pack.
sed -i 's|^  // routes:end|  await app.register(cancelOrder, { prefix: "/api/orders/cancel_order" });\n  await app.register(showPayment, { prefix: "/api/payments/show_payment" });\n&|; s|^import { routes as placeOrder } .*|import { routes as cancelOrder } from "#modules/orders/cancel_order/endpoint.ts";\n&\nimport { routes as showPayment } from "#modules/payments/show_payment/endpoint.ts";|' backend/config/app.ts
sed -i 's|^- Entry points: none yet$|- Entry points: none apply yet (checked: endpoint POST /api/orders/cancel_order/:orderId, endpoint POST /api/orders/place_order)|' docs/rules.md
[ "$(grep -c 'cancelOrder\|showPayment' backend/config/app.ts)" = 4 ] && grep -q "checked: endpoint POST /api/orders/cancel_order" docs/rules.md || { echo "the pack's text changed: mend the sed lines in new.sh" >&2; exit 1; }
if [ "$1" = webhook ]; then mkdir -p docs/providers; cp "$here/../prompts/paywell.md" docs/providers/; fi
git init -q -b main; git config user.name agent; git config user.email agent@example.test
make setup; make new-migration MODULE=orders; mv backend/migrations/0002_*.sql backend/migrations/0002_shop.sql
make api; git add -A; git commit -q --no-verify -m "The shop so far"
git update-ref refs/remotes/origin/main HEAD
sed "s#__DIR__#$dir#g" "$here/../prompts/common.txt" > "$dir.prompt"
sed 's/slot_id/slotId/g; s/created_at/createdAt/g; s/customer_name/customerName/g; s/total_cents/totalCents/g; s/{order_id}/:orderId/' "$here/../prompts/$1.txt" >> "$dir.prompt"
echo "the agent's prompt: $dir.prompt"
