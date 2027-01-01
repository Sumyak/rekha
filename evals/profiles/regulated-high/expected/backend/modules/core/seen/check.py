"""Every table that says something about a person is a SensitiveModel, or says in the code why it isn't one.
Written by Rekha."""

from typing import Any

from django.apps import apps
from django.contrib.auth import get_user_model
from django.core import checks
from django.db import models

from modules.core.seen.sensitive import WHY, SensitiveModel, SensitiveQuerySet

# Column names that only a table about a person has. A link to a sensitive table says so of any other table.
ABOUT_A_PERSON = {
    "allergies", "allergy", "birth_date", "birthdate", "birthday", "blood_group", "blood_type", "born_on",
    "child_name", "condition_notes", "date_of_birth", "diagnoses", "diagnosis", "dob", "first_name", "guardian_name",
    "last_name", "medical_history", "medical_record_number", "medication", "medications", "mrn", "national_id",
    "patient_name", "prescription", "prescriptions", "symptoms", "treatment",
}  # fmt: skip
REKHAS = ("accounts", "ai", "core", "core_files", "core_seen")


def every_sensitive_table_is_marked(app_configs: Any = None, **kwargs: Any) -> list[Any]:
    found = []
    for model in apps.get_models():
        label = model._meta.label
        if not model.__module__.startswith("modules.") or model._meta.app_label in REKHAS:
            continue
        if issubclass(model, SensitiveModel):
            managers: Any = model._meta.managers
            loose = [m.name for m in managers if not issubclass(m._queryset_class, SensitiveQuerySet)]
            if loose:
                found.append(
                    checks.Error(
                        f"{label}: its manager `{', '.join(loose)}` lets columns be read "
                        "without a record of who saw them.\nFix: subclass SensitiveManager, and for queries of its own "
                        f"SensitiveQuerySet (modules.core.api). {WHY}",
                        obj=model,
                        id="rekha.E003",
                    )
                )
            continue
        why = getattr(model, "not_sensitive", "")
        signs = _signs(model)
        if signs and not (isinstance(why, str) and why.strip()):
            found.append(
                checks.Error(
                    f"{label} looks like it is about a person ({', '.join(signs)}), and nothing would record who "
                    "looks at it.\nFix: subclass SensitiveModel (modules.core.api) instead of the model it has now, "
                    'or say in the class why it needs none, like not_sensitive = "the clinic\'s rooms". ' + WHY,
                    obj=model,
                    id="rekha.E002",
                )
            )
    return found


def _signs(model: type[models.Model]) -> list[str]:
    signs = []
    for field in [*model._meta.local_fields, *model._meta.local_many_to_many]:
        target = field.related_model
        if isinstance(target, type) and issubclass(target, SensitiveModel):
            signs.append(f"`{field.name}` links to {target._meta.label}")
        elif field.one_to_one and target is get_user_model():
            signs.append(f"`{field.name}` is one user")
        elif field.name in ABOUT_A_PERSON:
            signs.append(f"it has `{field.name}`")
    return signs
