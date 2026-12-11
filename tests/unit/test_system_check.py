"""Tests for the migrate-blocking system check (BLOCK_UNSAFE)."""

from __future__ import annotations

import json
import logging
from io import StringIO
from unittest.mock import patch

import pytest
from django.conf import settings
from django.core.management import call_command
from django.core.management.base import SystemCheckError
from django.db.migrations.loader import MigrationLoader
from django.test import override_settings

from django_safe_migrations.checks import check_migration_safety

ON = {"BLOCK_UNSAFE": True}
PENDING = ("testapp", "0002_unsafe_not_null")  # has an SM001 ERROR


@pytest.fixture
def disk_loader():
    """Patch the check's loader: the fixture migrations, all applied but PENDING.

    Yields the loader so a test can change ``applied_migrations``.
    """
    loader = MigrationLoader(None, ignore_no_migrations=True)
    loader.applied_migrations = {
        key: migration
        for key, migration in loader.disk_migrations.items()
        if key != PENDING
    }
    with patch(
        "django.db.migrations.loader.MigrationLoader",
        lambda connection, **kwargs: loader,
    ):
        yield loader


def _objects(messages):
    return {m.obj for m in messages}


def test_disabled_by_default(disk_loader):
    with override_settings(SAFE_MIGRATIONS={}):
        assert check_migration_safety(databases=["default"]) == []


def test_commands_that_name_no_database_are_not_blocked():
    """runserver, makemigrations, check_migrations, ... pass no databases."""
    with override_settings(SAFE_MIGRATIONS=ON):
        with patch(
            "django_safe_migrations.checks._unapplied_migration_issues",
            side_effect=AssertionError("must not analyse"),
        ):
            assert check_migration_safety() == []
            assert check_migration_safety(databases=None) == []


def test_reports_errors_in_unapplied_migrations_only(disk_loader):
    with override_settings(SAFE_MIGRATIONS=ON):
        messages = check_migration_safety(databases=["default"])
    assert _objects(messages) == {"testapp.0002_unsafe_not_null"}
    assert {m.id for m in messages} == {"safe_migrations.SM001"}
    assert all(m.is_serious() for m in messages)


def test_nothing_pending_reports_nothing(disk_loader):
    disk_loader.applied_migrations = dict(disk_loader.disk_migrations)
    with override_settings(SAFE_MIGRATIONS=ON):
        assert check_migration_safety(databases=["default"]) == []


def test_excluded_apps_are_skipped(disk_loader):
    with override_settings(SAFE_MIGRATIONS={**ON, "EXCLUDED_APPS": ["testapp"]}):
        assert check_migration_safety(databases=["default"]) == []


def test_django_contrib_apps_are_skipped():
    """Django's own apps never block migrate (regression).

    On a new PostgreSQL database, sites/0002_alter_domain_unique (an SM021
    ERROR) blocked migrate: only a fixed list of contrib labels was excluded.
    """
    with override_settings(
        INSTALLED_APPS=[*settings.INSTALLED_APPS, "django.contrib.sites"],
        SAFE_MIGRATIONS={**ON, "DATABASE_VENDOR": "postgresql"},
    ):
        loader = MigrationLoader(None, ignore_no_migrations=True)
        loader.applied_migrations = {
            key: migration
            for key, migration in loader.disk_migrations.items()
            if key[0] != "sites"
        }
        with patch(
            "django.db.migrations.loader.MigrationLoader",
            lambda connection, **kwargs: loader,
        ):
            assert check_migration_safety(databases=["default"]) == []


def test_baseline_entries_are_ignored(disk_loader, tmp_path):
    from django_safe_migrations.baseline import generate_baseline
    from django_safe_migrations.checks import _unapplied_migration_issues

    baseline = tmp_path / "baseline.json"
    with override_settings(SAFE_MIGRATIONS=ON):
        generate_baseline(_unapplied_migration_issues("default"), str(baseline))
    with override_settings(SAFE_MIGRATIONS={**ON, "BASELINE": str(baseline)}):
        assert check_migration_safety(databases=["default"]) == []


def test_unreadable_baseline_still_blocks(disk_loader, tmp_path, caplog):
    missing = str(tmp_path / "missing.json")
    with override_settings(SAFE_MIGRATIONS={**ON, "BASELINE": missing}):
        with caplog.at_level(logging.WARNING, logger="django_safe_migrations"):
            messages = check_migration_safety(databases=["default"])
    assert _objects(messages) == {"testapp.0002_unsafe_not_null"}
    assert "could not be read" in caplog.text


def test_never_crashes_on_analyzer_error():
    """The check must never break the command that triggered it."""
    with override_settings(SAFE_MIGRATIONS=ON):
        with patch(
            "django_safe_migrations.checks._unapplied_migration_issues",
            side_effect=RuntimeError("boom"),
        ):
            assert check_migration_safety(databases=["default"]) == []


# These two run Django's own system checks too, and on MySQL those ask the
# server for its version, so they need a connection.


def test_check_with_database_blocks(disk_loader, django_db_blocker):
    """``check --database`` (and ``migrate``, which passes its target) blocks."""
    with override_settings(SAFE_MIGRATIONS=ON), django_db_blocker.unblock():
        with pytest.raises(SystemCheckError, match="safe_migrations.SM001"):
            call_command("check", databases=["default"], stdout=StringIO())


def test_check_migrations_is_not_blocked_by_its_own_check(
    disk_loader, django_db_blocker
):
    """Regression: with BLOCK_UNSAFE on, check_migrations raised SystemCheckError."""
    out = StringIO()
    with override_settings(SAFE_MIGRATIONS=ON), django_db_blocker.unblock():
        with pytest.raises(SystemExit):  # it reports the ERRORs and exits 1
            call_command(
                "check_migrations",
                "testapp",
                format="json",
                skip_checks=False,
                stdout=out,
            )
    assert json.loads(out.getvalue())["issues"]
