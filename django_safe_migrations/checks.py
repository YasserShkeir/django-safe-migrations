"""Django system check that can block unsafe migrations.

When ``SAFE_MIGRATIONS["BLOCK_UNSAFE"]`` is True, this check reports each
ERROR-level issue in a migration that is not yet applied as a Django
``Error``, so ``migrate`` refuses to run until it is fixed, suppressed or
baselined. It is disabled by default so it never slows normal commands.

The check only runs when the command names the databases to check, which is
what ``migrate`` (and ``check --database``) do. Commands that do not touch a
database (``runserver``, ``makemigrations``, ``check_migrations``,
``createsuperuser``, ...) are never blocked, and migrations already applied
to that database are not analysed.
"""

from __future__ import annotations

import logging
from collections.abc import Iterable
from typing import Any

from django.core.checks import CheckMessage
from django.core.checks import Error as CheckError

logger = logging.getLogger("django_safe_migrations")


def check_migration_safety(
    app_configs: Any = None,
    databases: Iterable[str] | None = None,
    **kwargs: Any,
) -> list[CheckMessage]:
    """System check that blocks migrate when unsafe migrations are pending.

    Returns an empty list unless ``SAFE_MIGRATIONS["BLOCK_UNSAFE"]`` is True
    and the command passed ``databases`` (``migrate`` passes its target).

    Args:
        app_configs: Unused; Django passes the apps being checked.
        databases: Database aliases the command allows checks to query.
        **kwargs: Other arguments Django passes to checks.

    Returns:
        One ``Error`` per ERROR-level issue in an unapplied migration that is
        not in the ``BASELINE`` file.
    """
    from django_safe_migrations.conf import get_block_unsafe

    if not get_block_unsafe() or not databases:
        return []

    from django_safe_migrations.rules.base import Severity

    try:
        issues = []
        for alias in databases:
            issues.extend(_unapplied_migration_issues(alias))
        issues = _without_baselined(issues)
    except Exception:  # noqa: BLE001 - never let the check itself crash commands
        logger.debug("BLOCK_UNSAFE check skipped", exc_info=True)
        return []

    messages: list[CheckMessage] = []
    for issue in issues:
        if issue.severity is not Severity.ERROR:
            continue
        messages.append(
            CheckError(
                f"Unsafe migration ({issue.rule_id}): {issue.message}",
                hint=issue.suggestion,
                obj=f"{issue.app_label}.{issue.migration_name}",
                id=f"safe_migrations.{issue.rule_id}",
            )
        )
    return messages


def _unapplied_migration_issues(alias: str) -> list[Any]:
    """Analyse the migrations not yet applied to the database ``alias``.

    Args:
        alias: A key of ``settings.DATABASES``.

    Returns:
        The issues found, for apps not in ``EXCLUDED_APPS`` and not Django's
        own (``django.contrib``) apps.
    """
    from django.db import connections
    from django.db.migrations.loader import MigrationLoader

    from django_safe_migrations.analyzer import MigrationAnalyzer
    from django_safe_migrations.conf import (
        get_database_vendor,
        get_django_app_labels,
        get_excluded_apps,
    )

    connection = connections[alias]
    loader = MigrationLoader(connection, ignore_no_migrations=True)
    vendor = get_database_vendor() or connection.vendor
    analyzer = MigrationAnalyzer(
        db_vendor="postgresql" if vendor == "postgis" else vendor
    )
    excluded = set(get_excluded_apps()) | get_django_app_labels()

    issues = []
    for (app_label, name), migration in sorted(loader.disk_migrations.items()):
        if app_label in excluded or (app_label, name) in loader.applied_migrations:
            continue
        issues.extend(
            analyzer.analyze_migration(
                migration=migration,
                app_label=app_label,
                migration_name=name,
                loader=loader,
            )
        )
    return issues


def _without_baselined(issues: list[Any]) -> list[Any]:
    """Drop issues listed in the ``SAFE_MIGRATIONS["BASELINE"]`` file, if set."""
    from django_safe_migrations.conf import get_baseline_path

    path = get_baseline_path()
    if not path:
        return issues

    from django_safe_migrations.baseline import filter_baselined_issues, load_baseline

    try:
        baseline = load_baseline(path)
    except (OSError, ValueError) as exc:
        # Keep blocking: an unreadable baseline must not switch the check off.
        logger.warning("BASELINE %s could not be read (%s); ignoring it", path, exc)
        return issues
    return filter_baselined_issues(issues, baseline)
