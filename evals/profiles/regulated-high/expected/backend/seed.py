"""Made-up demo data: one demo login for each role.

`make dev` runs this before the servers start and prints the logins, so there is always someone to
sign in as on your own machine. Run it through `make`, which sets this worktree's database name
and port.

It is safe to run again (it brings the demo logins back to what they should be and adds nothing
twice), and it refuses to run where real people sign in. Everything here is invented: the emails
use the reserved domain example.test, which can never be a real address. The browser tests sign in
with these logins on a database of their own (config/browser_database.py), and run this again after each
spec file, so one that changes a login can't hurt the next.
"""

import sys

from config.env import set_default

set_default("DJANGO_SETTINGS_MODULE", "config.settings.local")

import django  # noqa: E402

django.setup()

from django.conf import settings  # noqa: E402

from modules.accounts.api import Organisation, Role, ensure_user  # noqa: E402

# One password for every demo login. It is made up, and it only ever works on an empty local database.
DEMO_PASSWORD = "demo-password-not-a-secret"
DEMO_DOMAIN = "example.test"


class SeedRefused(Exception):
    """Seeding would put demo logins somewhere real people sign in."""


def demo_email(role: Role | str) -> str:
    return f"{role}@{DEMO_DOMAIN}"


def seed() -> list[str]:
    """Make the demo data; return the demo emails, one per role."""
    if settings.ENVIRONMENT == "production":
        raise SeedRefused(
            "The seed data makes demo logins with a shared password, and this is the production environment. "
            "Fix: run it on your own machine, with the local settings."
        )
    organisation, _ = Organisation.objects.get_or_create(name="Demo organisation")
    emails = []
    for role in Role:
        email = demo_email(role)
        ensure_user(email, role, DEMO_PASSWORD, organisation=organisation)
        emails.append(email)
    return emails


def restore() -> list[str]:
    """Put the demo logins back as they were made. It adds and mends; it never deletes a row."""
    return seed()


def main() -> int:
    try:
        emails = seed()
    except SeedRefused as refused:
        print(str(refused), file=sys.stderr)
        return 1
    print(f"Demo logins (password {DEMO_PASSWORD}):")
    for email in emails:
        print(f"  {email}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
