"""`manage.py add_person`: make a login on the live site, where there is no demo data and no public sign-up, or give
somebody who forgot theirs a new password.

    add_person --email a@example.com --role owner
        --organisation "Name"    and --new-organisation to make it
    add_person --email a@example.com --new-password

It makes up the password and prints it once. Only its hash is kept.
"""

import secrets
from typing import Any

from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError, CommandParser
from django.core.validators import validate_email
from django.db import transaction
from ninja.errors import HttpError

from modules.accounts.api import Organisation, Role, create_user
from modules.accounts.models import User


class Command(BaseCommand):
    help = "Make a login, or give one a new password."

    def add_arguments(self, parser: CommandParser) -> None:
        parser.add_argument("--email", required=True)
        parser.add_argument("--role", choices=[role.value for role in Role])
        parser.add_argument("--organisation", default="", help="its name, as it was first written")
        parser.add_argument("--new-organisation", action="store_true", help="make the organisation too")
        parser.add_argument("--new-password", action="store_true", help="for somebody who has a login already")

    def handle(self, *args: Any, **options: Any) -> None:
        email, password = options["email"].strip().lower(), secrets.token_urlsafe(15)
        if options["new_password"]:
            user = User.objects.filter(email=email).first()
            if user is None:
                raise CommandError("Nobody signs in with this email. Fix: check it, or leave --new-password off.")
            if not user.is_active:
                raise CommandError("This person is switched off, so a new password wouldn't let them in.")
            user.set_password(password)  # and every browser they were signed in with is signed out
            user.save()
        else:
            try:
                validate_email(email)
                self.make(email, password, options)
            except ValidationError as error:
                raise CommandError("This isn't an email address. Fix: check --email.") from error
            except HttpError as error:
                raise CommandError(f"{error} For a new password: --new-password.") from error
        self.stdout.write(f"They can sign in now. The password, shown only here: {password}")

    def make(self, email: str, password: str, options: dict[str, Any]) -> None:
        if not options["role"]:
            raise CommandError(f"Which role? Fix: add --role, one of {', '.join(Role)}.")
        name = options["organisation"].strip()
        if not name:
            raise CommandError("Which organisation? Fix: add --organisation.")
        found = list(Organisation.objects.filter(name=name)[:2])
        if len(found) > 1 or (found and options["new_organisation"]):
            raise CommandError("There is an organisation of that name already. Fix: give a new one another name.")
        if not found and not options["new_organisation"]:
            raise CommandError("There is no organisation of that name. Fix: check it, or add --new-organisation.")
        with transaction.atomic():
            organisation = found[0] if found else Organisation.objects.create(name=name)
            create_user(email, options["role"], password=password, organisation=organisation)
