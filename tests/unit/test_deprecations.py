"""Deprecated public names keep working, warn, and match their replacement.

They are removed in 1.0 (see CHANGELOG "Deprecated").
"""

from __future__ import annotations

import importlib
from unittest.mock import MagicMock

import pytest
from django.db import connection

from django_safe_migrations import conf, rules, suppression, utils, watch
from django_safe_migrations.rules import get_all_rules
from django_safe_migrations.suppression import Suppression, SuppressionScope

INITIAL = importlib.import_module("tests.test_project.testapp.migrations.0001_initial")

_MIGRATION_LEVEL = {
    2: Suppression({"SM038"}, None, 2, scope=SuppressionScope.MIGRATION)
}
_OPERATION_LEVEL = {3: Suppression({"SM001"}, "why", 3)}


def _rule_ids(rule_objects):
    return [r.rule_id for r in rule_objects]


# (deprecated call, expected result)
CASES = [
    pytest.param(
        lambda: utils.is_postgres(), connection.vendor == "postgresql", id="is_postgres"
    ),
    pytest.param(
        lambda: utils.is_mysql(),
        connection.vendor in ("mysql", "mariadb"),
        id="is_mysql",
    ),
    pytest.param(
        lambda: utils.is_sqlite(), connection.vendor == "sqlite", id="is_sqlite"
    ),
    pytest.param(
        lambda: [name for name, _ in utils.get_app_migrations("safeapp")],
        ["0001_initial"],
        id="get_app_migrations",
    ),
    pytest.param(
        lambda: utils.get_operation_column_number(INITIAL.Migration, 0),
        8,
        id="get_operation_column_number",
    ),
    pytest.param(
        lambda: conf.get_all_categories(),
        list(conf.RULE_CATEGORIES),
        id="get_all_categories",
    ),
    pytest.param(
        lambda: conf._string_similarity("abc", "abc"), 1.0, id="_string_similarity"
    ),
    pytest.param(
        lambda: _rule_ids(rules.get_rules_for_db("postgresql")),
        _rule_ids(get_all_rules("postgresql")),
        id="get_rules_for_db",
    ),
    pytest.param(
        lambda: suppression.is_operation_suppressed(
            "x.py", 4, "SM001", _OPERATION_LEVEL
        ),
        True,
        id="is_operation_suppressed",
    ),
    pytest.param(
        lambda: suppression.is_migration_suppressed("SM038", _MIGRATION_LEVEL),
        True,
        id="is_migration_suppressed",
    ),
    pytest.param(
        lambda: suppression.get_suppression_reason(
            "x.py", 4, "SM001", _OPERATION_LEVEL
        ),
        "why",
        id="get_suppression_reason",
    ),
    pytest.param(lambda: watch.has_watchdog(), watch._HAS_WATCHDOG, id="has_watchdog"),
]


def test_names_importable_from_0_7_1_modules_still_import():
    """``analyzer.is_operation_suppressed`` was dropped by #73 (unreleased)."""
    from django_safe_migrations.analyzer import is_operation_suppressed

    assert is_operation_suppressed is suppression.is_operation_suppressed


@pytest.mark.parametrize("call,expected", CASES)
def test_deprecated_name_warns_and_still_works(call, expected):
    with pytest.deprecated_call(match="removed in django-safe-migrations 1.0"):
        assert call() == expected


def test_get_unapplied_migrations_still_works(monkeypatch):
    """Needs a database; the loader and recorder are stubbed instead."""
    loader = MagicMock()
    loader.disk_migrations = {("testapp", "0001"): None, ("testapp", "0002"): None}
    recorder = MagicMock()
    recorder.applied_migrations.return_value = {("testapp", "0001"): None}
    monkeypatch.setattr(
        "django.db.migrations.loader.MigrationLoader", lambda *a, **k: loader
    )
    monkeypatch.setattr(
        "django.db.migrations.recorder.MigrationRecorder", lambda *a, **k: recorder
    )
    with pytest.deprecated_call():
        assert utils.get_unapplied_migrations("testapp") == [("testapp", "0002")]
