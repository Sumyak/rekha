#!/usr/bin/env python
"""Django's command-line tool. Run it through `make` (it sets the database name and port)."""

import sys

from config.env import set_default


def main() -> None:
    set_default("DJANGO_SETTINGS_MODULE", "config.settings.local")
    from django.core.management import execute_from_command_line

    execute_from_command_line(sys.argv)


if __name__ == "__main__":
    main()
