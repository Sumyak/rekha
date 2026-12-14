# ruff: noqa: I001  (the sample repo orders `modules` as first-party; Rekha's own lint does not know it)
"""R-TENANT and the owner's scoped-data rules, against the database: every model outside accounts and
core is a ScopedModel (or exempt by decision), and none of its managers, related managers included,
reads past `scoped(organisation)` (section 05). A model an owner's rule names that isn't written yet is
pending. Written by Rekha."""

from __future__ import annotations

import tomllib
from pathlib import Path
from typing import Any

import pytest
from django.apps import apps

from modules.accounts.api import Organisation
from modules.core.api import ScopedManager, ScopedModel, UnscopedQuery, scoped

ROOT = Path(__file__).resolve().parents[3]
DATA = ROOT / "tools" / "checks" / "scoped_data.toml"
INSTANCES: list[dict[str, Any]] = (
    tomllib.loads(DATA.read_text(encoding="utf-8")).get("instance", []) if DATA.is_file() else []
)
EXEMPT = {label for i in INSTANCES for label in i.get("exempt", [])}
NAMED = [(i["rule"], label) for i in INSTANCES for label in i.get("models", [])]
FIX = "Fix: subclass ScopedModel (from modules.core.api), with `class Meta(ScopedModel.Meta)` if it has a Meta"
WHY = "Why: docs/rules.md#r-tenant"


def product_models() -> list[Any]:
    """The product's own models: every module's but accounts' and core's."""
    return [
        m
        for m in apps.get_models()
        if m.__module__.startswith("modules.") and m._meta.app_label not in ("accounts", "core")
    ]


def scoped_models() -> list[Any]:
    return [m for m in product_models() if issubclass(m, ScopedModel)]


def test_every_model_outside_accounts_and_core_is_scoped():
    loose = sorted(
        m._meta.label for m in product_models() if not issubclass(m, ScopedModel) and m._meta.label not in EXEMPT
    )
    assert not loose, f"R-TENANT broken in {', '.join(loose)}: not scoped to an organisation.\n{FIX}. {WHY}"


def test_the_owners_models_are_scoped():
    """Each model an owner's rule names. One not written yet is pending (`make health` lists it)."""
    for rule, label in NAMED:
        try:
            model = apps.get_model(label)
        except LookupError:
            continue
        assert issubclass(model, ScopedModel), (
            f"{rule} broken in {label}: not scoped to an organisation.\n{FIX}. Why: docs/rules.md#{rule.lower()}"
        )


@pytest.mark.django_db
def test_no_manager_reads_past_the_scope():
    shop = Organisation.objects.create(name="Shop A")
    for model in scoped_models():
        # Every manager a query starts from. (The base manager, which Django itself uses to follow a key
        # or a cascade, stays plain: the links it follows were checked when the row was written.)
        managers = {m.name: m for m in model._meta.managers} | {"_default_manager": model._default_manager}
        for name, manager in managers.items():
            where = f"R-TENANT broken in {model._meta.label}: its manager `{name}`"
            with pytest.raises(UnscopedQuery):
                manager.all()
                pytest.fail(f"{where} reads outside scoped(organisation).\n{FIX}. {WHY}")
            with scoped(shop):
                sql = str(manager.all().query)
            assert f'"organisation_id" = {shop.pk}' in sql, f"{where} reads every organisation's rows.\n{FIX}. {WHY}"


def test_related_managers_are_scoped():
    for model in scoped_models():
        relations: list[Any] = [r for r in model._meta.related_objects if not r.hidden]
        relations += list(model._meta.many_to_many)
        for relation in relations:
            if not issubclass(relation.related_model, ScopedModel):
                continue
            name = relation.get_accessor_name() if relation.auto_created else relation.name
            manager = getattr(getattr(model, name, None), "related_manager_cls", None)
            assert manager is None or issubclass(manager, ScopedManager), (
                f"R-TENANT broken in {model._meta.label}.{name}: the related manager isn't scoped.\n{FIX}. {WHY}"
            )
