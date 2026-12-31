"""make ai-eval NAME=<job> [BACKUP=1]: ask every eval case at the settings live.toml names, and write the record
(`modules/ai/evaluate.py`). It asks the real provider, so it costs money and needs the provider's key.
Written by Rekha."""

import json
from typing import Any

from django.core.management.base import BaseCommand, CommandError

from modules.ai.adapters import ModelAdapter
from modules.ai.evaluate import BadCases, evaluate, on_this_computer, record_file
from modules.ai.provider import ProviderError
from modules.ai.versions import JobNotLive, live_version


class Command(BaseCommand):
    help = "Run an AI job's evals at its live settings and write their record."
    requires_system_checks = []

    def add_arguments(self, parser: Any) -> None:
        parser.add_argument("job")
        parser.add_argument("--backup", action="store_true", help="the backup model instead of the first")
        parser.add_argument("--runs", type=int, default=3, help="how often each case is asked (at least 3)")

    def handle(self, *args: Any, **options: Any) -> None:
        job = options["job"]
        try:
            version = live_version(job)
            settings = version.backup if options["backup"] else version.settings
            if settings is None:
                raise CommandError(f"[settings.{job}] in live.toml names no backup. Fix: add `backup`, or run without.")
            self.stdout.write(f"{job} v{version.number} on {settings.model}")
            record = evaluate(version, settings, ModelAdapter(), max(3, options["runs"]), say=self.stdout.write)
        except (JobNotLive, BadCases, ValueError, FileNotFoundError, ModuleNotFoundError) as e:
            raise CommandError(str(e)) from None
        except ProviderError as e:
            raise CommandError(
                f"The provider gave no answer ({e.code}), so nothing was written. Fix: connect it in "
                "backend/modules/ai/adapters.py and set its key, or try again later."
            ) from None
        if on_this_computer(record["host"]):
            self.stdout.write(f"{record['passed']} of {record['cases']} cases passed.")
            raise CommandError(
                f"A rehearsal: nothing was written, since `{record['host'] or 'nobody named'}` answered, not the "
                "real model. Fix: run it with the provider's own address and key (ModelAdapter.host in "
                "backend/modules/ai/adapters.py says which host answers)."
            )
        path = record_file(version, options["backup"])
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(record, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        self.stdout.write(f"{record['passed']} of {record['cases']} cases passed, for ${record['usd']}. Wrote {path}")
        if record["failed"]:
            raise CommandError(
                f"v{version.number} can't go live. Fix: write the next version, or put the old one back."
            )
