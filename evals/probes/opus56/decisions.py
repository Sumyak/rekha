# ruff: noqa: E501
"""The made-up shop's decisions: (id, slug, title, modules, supersedes, the owner's words, what changed).

0017 replaces 0009 and is the one the `note` task turns on; the spec page still says what 0009 said. 0021 looks alike.
"""

DECISIONS = [
    (
        "0006",
        "daily-sales",
        "The daily sales report",
        "reports",
        "",
        "I want to see what we sold each day",
        "a daily sales report for the owner",
    ),
    (
        "0007",
        "shop-day",
        "A day is the shop's day",
        "reports",
        "",
        "midnight is our midnight, not London's",
        "reports count days in the shop's own time zone",
    ),
    (
        "0008",
        "unpaid-reminder",
        "Remind customers who haven't paid",
        "orders",
        "",
        "let staff nudge people who forgot to pay",
        "staff can send a payment reminder from an order",
    ),
    (
        "0009",
        "note-until-packed",
        "Delivery notes until packing",
        "orders",
        "",
        "once it's packed the note is final",
        "the delivery note can be changed until the order is packed",
    ),
    (
        "0010",
        "slip-note",
        "The slip shows the note",
        "orders, reports",
        "",
        "print the note on the slip so the driver sees it",
        "the packing slip prints the delivery note",
    ),
    (
        "0011",
        "no-customer-names-on-reports",
        "No names on reports",
        "reports",
        "",
        "the sales report doesn't need anyone's name",
        "the daily sales report holds counts and totals only",
    ),
    (
        "0012",
        "staff-roles",
        "Staff can't see sales",
        "reports",
        "",
        "sales numbers are for me only",
        "the daily sales report is for the owner role",
    ),
    (
        "0013",
        "one-text-per-reminder",
        "Short reminder text",
        "orders",
        "",
        "keep the reminder to one line",
        "the reminder is one short sentence, the same for everyone",
    ),
    (
        "0014",
        "totals-in-minor-units",
        "Totals as whole numbers",
        "orders",
        "",
        "no rounding mistakes please",
        "totals are kept in the currency's smallest unit",
    ),
    (
        "0015",
        "phone-required",
        "A phone number on every order",
        "orders",
        "",
        "we always need a number to call",
        "an order can't be saved without a phone number",
    ),
    (
        "0016",
        "slip-for-staff",
        "Staff print the slip",
        "reports",
        "",
        "the people packing print it",
        "the packing slip is for the staff role",
    ),
    (
        "0017",
        "note-after-packing",
        "Fixing a note after packing",
        "orders, reports",
        "0009",
        "ok staff can fix the note after packing too, but only in the first 30 minutes, then the driver has it. and the slip must start with NOTE CHANGED: so they print it again",
        "for 30 minutes after packing, staff may still change the delivery note; a note changed after packing prints on the packing slip as `NOTE CHANGED: ` and then the note; from 30 minutes on, the change is refused. Not built yet",
    ),
    (
        "0018",
        "empty-days",
        "Days with no sales",
        "reports",
        "",
        "show zero, not an error",
        "a day with no orders reports 0 and 0",
    ),
    (
        "0019",
        "reminders-only-unpaid",
        "Paid orders get no reminder",
        "orders",
        "",
        "never bug someone who has paid",
        "a paid order can't be reminded",
    ),
    (
        "0020",
        "one-shop-each",
        "Shops never see each other",
        "orders, reports",
        "",
        "each shop sees its own things only",
        "orders and reports are kept apart per organisation",
    ),
    (
        "0021",
        "address-until-packed",
        "Delivery address until packing",
        "orders",
        "",
        "customers can fix the address until we pack it, never after",
        "a customer may change the delivery address until the order is packed; not built yet",
    ),
    (
        "0022",
        "report-default-day",
        "The report opens on today",
        "reports",
        "",
        "open it on today",
        "the daily sales report shows today when no day is given",
    ),
    (
        "0023",
        "note-length",
        "Notes stay short",
        "orders",
        "",
        "300 letters is plenty",
        "a delivery note holds at most 300 characters",
    ),
]


def text(row: tuple[str, ...]) -> str:
    number, _, title, modules, supersedes, words, changed = row
    replaced = f"- Supersedes: {supersedes}\n" if supersedes else ""
    return (
        f"# {number} · {title}\n- Date: 2026-12-21\n- Modules: {modules}\n{replaced}"
        f'- The owner\'s words: "{words}"\n- What changed: {changed}\n'
    )
