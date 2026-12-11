"""Registry-wide rule tests.

These replace per-rule copies of the same checks: "ignores an unrelated
operation", "provides a suggestion", "only applies to PostgreSQL" and the
rule-count / unique-ID registry tests.
"""

from __future__ import annotations

import re
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable
from unittest.mock import patch

import django
import pytest
from django.db import migrations, models
from django.utils import timezone

from django_safe_migrations.conf import RULE_CATEGORIES
from django_safe_migrations.rules import ALL_RULES
from django_safe_migrations.rules.base import BaseRule
from tests.unit.rules.test_constraints import get_check_constraint

README = Path(__file__).resolve().parents[3] / "README.md"
RULES = sorted(ALL_RULES, key=lambda r: r.rule_id)


def _migration(*operations: Any, atomic: bool = True) -> migrations.Migration:
    migration = migrations.Migration("0002_change", "testapp")
    migration.operations = list(operations)
    migration.atomic = atomic
    return migration


def _rule(rule_id: str) -> BaseRule:
    return next(r for r in ALL_RULES if r.rule_id == rule_id)()


def _noop(apps, schema_editor):
    """Do nothing; stands in for a data-migration function."""


def _load_all(apps, schema_editor):
    """Load every row into memory, the pattern SM026 flags."""
    for user in apps.get_model("testapp", "User").objects.all():
        user.save()


def _direct_import(apps, schema_editor):
    """Import a model directly, the pattern SM037 flags."""
    from tests.test_project.testapp.models import User  # noqa: F401


@dataclass
class Case:
    """One operation a rule flags, and the context the analyzer would pass."""

    operation: Callable[[], Any]
    old_field: Any = None
    vendor: str = "postgresql"
    needs: tuple[int, int] | None = None
    needs_module: str | None = None
    kwargs: dict = field(default_factory=dict)


def _sm018():
    from django.contrib.postgres.operations import AddIndexConcurrently

    return AddIndexConcurrently("user", models.Index(fields=["email"], name="e_idx"))


def _sm041():
    from django.db.models import F, GeneratedField

    gf = GeneratedField(
        expression=F("a") + 1, output_field=models.IntegerField(), db_persist=True
    )
    return migrations.AddField("item", "double", gf)


def _sm042():
    from django.db.models import CompositePrimaryKey

    return migrations.AlterField("order", "pk", CompositePrimaryKey("a", "b"))


def _sm056():
    from django.contrib.postgres.constraints import ExclusionConstraint

    constraint = ExclusionConstraint(name="no_overlap", expressions=[("span", "&&")])
    return migrations.AddConstraint("booking", constraint)


def _unique_email():
    return models.UniqueConstraint(fields=["email"], name="uniq_email")


def _fk(**kwargs):
    return models.ForeignKey("testapp.User", models.CASCADE, null=True, **kwargs)


# One firing case per rule that check() can decide from a single operation.
FIRING: dict[str, Case] = {
    "SM001": Case(
        lambda: migrations.AddField("user", "e", models.CharField(max_length=9))
    ),
    "SM002": Case(lambda: migrations.RemoveField("user", "legacy")),
    "SM003": Case(lambda: migrations.DeleteModel("Legacy")),
    "SM004": Case(
        lambda: migrations.AlterField("user", "age", models.IntegerField()),
        old_field=models.CharField(max_length=10),
    ),
    "SM005": Case(lambda: migrations.AddField("order", "user", _fk())),
    "SM006": Case(lambda: migrations.RenameField("user", "name", "full_name")),
    "SM007": Case(lambda: migrations.RunSQL("UPDATE t SET x = 1")),
    "SM008": Case(lambda: migrations.RunPython(_noop)),
    # On PostgreSQL SM009 defers to SM011.
    "SM009": Case(
        lambda: migrations.AddConstraint("user", _unique_email()), vendor="sqlite"
    ),
    "SM010": Case(
        lambda: migrations.AddIndex("user", models.Index(fields=["e"], name="e_idx"))
    ),
    "SM011": Case(lambda: migrations.AddConstraint("user", _unique_email())),
    "SM012": Case(lambda: migrations.RunSQL("ALTER TYPE mood ADD VALUE 'meh'")),
    "SM013": Case(
        lambda: migrations.AlterField("user", "name", models.CharField(max_length=10)),
        old_field=models.CharField(max_length=100),
    ),
    "SM014": Case(lambda: migrations.RenameModel("User", "Customer")),
    "SM015": Case(lambda: migrations.AlterUniqueTogether("user", {("a", "b")})),
    "SM016": Case(lambda: migrations.RunPython(_noop)),
    "SM017": Case(
        lambda: migrations.AddConstraint(
            "user", get_check_constraint(check=models.Q(age__gte=0), name="age_ok")
        )
    ),
    "SM018": Case(_sm018, needs_module="django.contrib.postgres.operations"),
    "SM019": Case(
        lambda: migrations.AddField("user", "order", models.IntegerField(null=True))
    ),
    "SM020": Case(
        lambda: migrations.AlterField("user", "nick", models.CharField(max_length=9)),
        old_field=models.CharField(max_length=9, null=True),
    ),
    "SM021": Case(
        lambda: migrations.AlterField(
            "user", "nick", models.CharField(max_length=9, unique=True)
        ),
        old_field=models.CharField(max_length=9),
    ),
    "SM022": Case(
        lambda: migrations.AddField(
            "user", "at", models.DateTimeField(default=timezone.now)
        )
    ),
    "SM023": Case(
        lambda: migrations.AddField("user", "friends", models.ManyToManyField("self"))
    ),
    "SM024": Case(
        lambda: migrations.RunSQL("SELECT * FROM t WHERE name = '%s'" % "{name}")
    ),
    "SM025": Case(lambda: migrations.AddField("order", "user", _fk(db_index=False))),
    "SM026": Case(lambda: migrations.RunPython(_load_all, migrations.RunPython.noop)),
    "SM028": Case(
        lambda: migrations.AddField("user", "id", models.AutoField(primary_key=True))
    ),
    "SM029": Case(
        lambda: migrations.AlterField(
            "user", "nick", models.CharField(max_length=9, null=True)
        ),
        old_field=models.CharField(max_length=9),
    ),
    "SM030": Case(lambda: migrations.RemoveIndex("user", "email_idx")),
    "SM031": Case(
        lambda: migrations.AddField(
            "user", "bio", models.CharField(max_length=255, null=True)
        )
    ),
    "SM033": Case(
        lambda: migrations.AddField("user", "on", models.BooleanField(default=False))
    ),
    "SM035": Case(lambda: migrations.RunSQL("ALTER TABLE t ADD COLUMN x int", "")),
    "SM036": Case(lambda: migrations.RunSQL("CREATE TABLE t (id int)", "DROP TABLE t")),
    "SM037": Case(
        lambda: migrations.RunPython(_direct_import, migrations.RunPython.noop)
    ),
    "SM040": Case(
        lambda: migrations.AddField(
            "user", "token", models.UUIDField(default=uuid.uuid4, unique=True)
        )
    ),
    "SM041": Case(_sm041, needs=(5, 0)),
    "SM042": Case(
        _sm042, needs=(5, 2), old_field=models.BigAutoField(primary_key=True)
    ),
    "SM047": Case(
        lambda: migrations.RunSQL("ALTER TABLE t ADD CONSTRAINT c CHECK (x > 0)", "")
    ),
    "SM048": Case(lambda: migrations.RunSQL("TRUNCATE TABLE t", "")),
    "SM049": Case(lambda: migrations.RunSQL("BEGIN; UPDATE t SET x = 1; COMMIT", "")),
    "SM050": Case(lambda: migrations.RunSQL("DROP SCHEMA legacy CASCADE", "")),
    "SM051": Case(
        lambda: migrations.AddField(
            "user", "status", models.CharField(default="active")
        )
    ),
    "SM056": Case(_sm056, needs_module="django.contrib.postgres.constraints"),
}

# Rules whose firing case needs context beyond one operation; their firing
# cases live in the rule's own tests. get_suggestion() still gets a
# representative operation here.
CONTEXT_DEPENDENT: dict[str, Callable[[], Any]] = {
    # Two leaf migrations in the graph.
    "SM027": lambda: migrations.AddField("user", "x", models.IntegerField(null=True)),
    # USE_TZ = False.
    "SM032": lambda: migrations.AddField("user", "at", models.DateTimeField(null=True)),
    # Django < 4.0 only.
    "SM034": lambda: migrations.AddField(
        "user", "id", models.AutoField(primary_key=True)
    ),
    # Whole-migration rules (check_migration()).
    "SM038": lambda: migrations.RunPython(_noop),
    "SM054": lambda: migrations.AddField("user", "x", models.IntegerField(null=True)),
}

# Rules that put their advice in the message and return no suggestion.
NO_SUGGESTION = {
    "SM037",
    "SM038",
    "SM040",
    "SM041",
    "SM042",
    "SM047",
    "SM048",
    "SM049",
    "SM050",
    "SM054",
    "SM056",
}


def test_every_rule_has_a_case():
    """Each rule is covered by exactly one of the two tables."""
    assert not set(FIRING) & set(CONTEXT_DEPENDENT)
    assert set(FIRING) | set(CONTEXT_DEPENDENT) == {r.rule_id for r in ALL_RULES}


@pytest.mark.parametrize("rule_cls", RULES, ids=lambda r: r.rule_id)
def test_rule_ignores_a_neutral_operation(rule_cls):
    """No rule fires on (or raises for) an operation no rule targets."""
    operation = migrations.AlterModelOptions("user", {"verbose_name": "person"})
    rule = rule_cls()

    for vendor in ("postgresql", "mysql", "sqlite"):
        assert rule.check(operation, _migration(operation), db_vendor=vendor) is None
    assert rule.check_migration(_migration(operation)) == []


@pytest.mark.parametrize("rule_cls", RULES, ids=lambda r: r.rule_id)
def test_rule_firing_case_and_suggestion(rule_cls):
    """Each rule fires on its case; its suggestion is text (or deliberately None)."""
    rule = rule_cls()
    rule_id = rule.rule_id

    if rule_id in CONTEXT_DEPENDENT:
        suggestion = rule.get_suggestion(CONTEXT_DEPENDENT[rule_id]())
    else:
        case = FIRING[rule_id]
        if case.needs and django.VERSION[:2] < case.needs:
            pytest.skip(f"{rule_id} needs Django {case.needs}")
        if case.needs_module:
            pytest.importorskip(case.needs_module)
        operation = case.operation()
        kwargs = {"old_field": case.old_field} if case.old_field is not None else {}
        issue = rule.check(
            operation, _migration(operation), db_vendor=case.vendor, **kwargs
        )
        assert issue is not None, f"{rule_id} did not fire on its case"
        assert issue.rule_id == rule_id
        suggestion = issue.suggestion

    if rule_id in NO_SUGGESTION:
        assert suggestion is None
    else:
        assert isinstance(suggestion, str) and suggestion.strip()


# rule_id -> (severity, db_vendors, django_min_version). Changing a default
# severity or the vendors a rule runs on is user-visible: update this table
# and the CHANGELOG together.
METADATA = {
    "SM001": ("error", [], None),
    "SM002": ("warning", [], None),
    "SM003": ("warning", [], None),
    "SM004": ("warning", [], None),
    "SM005": ("warning", ["postgresql"], None),
    "SM006": ("info", [], None),
    "SM007": ("warning", [], None),
    "SM008": ("info", [], None),
    "SM009": ("error", [], None),
    "SM010": ("error", ["postgresql"], None),
    "SM011": ("error", ["postgresql"], None),
    "SM012": ("warning", ["postgresql"], None),
    "SM013": ("warning", ["postgresql"], None),
    "SM014": ("warning", [], None),
    "SM015": ("warning", [], None),
    "SM016": ("info", [], None),
    "SM017": ("warning", ["postgresql"], None),
    "SM018": ("error", ["postgresql"], None),
    "SM019": ("info", [], None),
    "SM020": ("error", [], None),
    "SM021": ("error", ["postgresql"], None),
    "SM022": ("warning", [], None),
    "SM023": ("info", [], None),
    "SM024": ("error", [], None),
    "SM025": ("warning", [], None),
    "SM026": ("warning", [], None),
    "SM027": ("error", [], None),
    "SM028": ("warning", [], None),
    "SM029": ("warning", [], None),
    "SM030": ("error", ["postgresql"], None),
    "SM031": ("info", ["postgresql"], None),
    "SM032": ("info", [], None),
    "SM033": ("info", [], None),
    "SM034": ("info", ["postgresql"], None),
    "SM035": ("info", ["postgresql"], None),
    "SM036": ("info", [], None),
    "SM037": ("info", [], None),
    "SM038": ("warning", [], None),
    "SM040": ("error", [], None),
    "SM041": ("warning", [], (5, 0)),
    "SM042": ("error", [], (5, 2)),
    "SM047": ("warning", ["postgresql"], None),
    "SM048": ("warning", [], None),
    "SM049": ("error", [], None),
    "SM050": ("error", [], None),
    "SM051": ("info", [], (5, 0)),
    "SM054": ("info", [], None),
    "SM056": ("warning", ["postgresql"], None),
}


def test_rule_metadata_snapshot():
    """Default severity, vendors and Django gate of every built-in rule."""
    actual = {
        r.rule_id: (r.severity.value, list(r.db_vendors), r.django_min_version)
        for r in ALL_RULES
    }
    assert actual == METADATA


def test_rule_registry_invariants():
    """Rule IDs are unique, every rule has a category, every category is real."""
    ids = [r.rule_id for r in ALL_RULES]
    assert len(ids) == len(set(ids))
    assert all(issubclass(r, BaseRule) for r in ALL_RULES)

    categorised = {
        rule_id for members in RULE_CATEGORIES.values() for rule_id in members
    }
    assert set(ids) <= categorised, "rules without a category"
    assert categorised <= set(ids), "categories naming unknown rules"


def test_readme_rule_table_lists_every_rule():
    """The rule table in README names exactly the registered rules."""
    listed = set(re.findall(r"^\|\s*(SM\d{3})\s*\|", README.read_text(), re.MULTILINE))
    assert listed == {r.rule_id for r in ALL_RULES}


def test_sm034_silent_on_non_addfield_under_old_django():
    """SM034 only inspects AddField, even where it is active (Django < 4)."""
    rule = _rule("SM034")
    operation = migrations.RemoveField("user", "id")
    with patch("django.VERSION", (3, 2, 0, "final", 0)):
        assert rule.check(operation, _migration(operation)) is None
