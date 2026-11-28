"""Table helpers for rule tests.

Each rule test module lists its cases as ``fires(...)`` / ``silent(...)`` rows
and runs them through :func:`assert_case`::

    SM001_CASES = [
        fires("not_null_without_default", AddField(...), "email"),
        silent("nullable_field", AddField(..., null=True)),
    ]

    @pytest.mark.parametrize("operation,expected,contains,ctx", SM001_CASES)
    def test_sm001(operation, expected, contains, ctx):
        assert_case(NotNullWithoutDefaultRule, operation, expected, contains, ctx)

An ``operation`` may be a zero-argument callable, for operations that can only
be built on some Django versions or with optional modules installed.
"""

from __future__ import annotations

from contextlib import ExitStack
from typing import Any, Optional
from unittest.mock import patch

import pytest
from django.test import override_settings

from django_safe_migrations.rules.base import BaseRule, Issue
from tests.conftest import MockMigration


def fires(case_id: str, operation: Any, *contains: str, marks=(), **ctx: Any):
    """Return a case the rule must flag; ``contains`` must be in the message.

    ``icontains=(...)`` lists text that must appear case-insensitively.
    """
    return pytest.param(operation, True, contains, ctx, id=case_id, marks=marks)


def silent(case_id: str, operation: Any, marks=(), **ctx: Any):
    """Return a case the rule must not flag."""
    return pytest.param(operation, False, (), ctx, id=case_id, marks=marks)


def check(
    rule: BaseRule,
    operation: Any,
    *,
    vendor: Optional[str] = None,
    old_field: Any = None,
    atomic: Optional[bool] = None,
    settings: Optional[dict] = None,
    django_version: Optional[tuple] = None,
    migration: Any = None,
) -> Optional[Issue]:
    """Run ``rule.check`` with the context the analyzer would pass.

    ``vendor`` and ``old_field`` are passed only when given, as the analyzer
    does (``old_field`` only for a resolvable AlterField). ``atomic`` sets
    ``Migration.atomic``; left as None the attribute is absent, and rules
    treat that as atomic.
    """
    if callable(operation) and not hasattr(operation, "deconstruct"):
        operation = operation()
    if migration is None:
        migration = MockMigration()
        if atomic is not None:
            migration.atomic = atomic
    kwargs: dict[str, Any] = {}
    if vendor is not None:
        kwargs["db_vendor"] = vendor
    if old_field is not None:
        kwargs["old_field"] = old_field
    with ExitStack() as stack:
        if settings is not None:
            stack.enter_context(override_settings(**settings))
        if django_version is not None:
            stack.enter_context(patch("django.VERSION", django_version))
        return rule.check(operation, migration, **kwargs)


def assert_case(
    rule_cls: type[BaseRule],
    operation: Any,
    expected: bool,
    contains: tuple[str, ...],
    ctx: dict[str, Any],
) -> None:
    """Assert one table row: fires with the rule's ID and severity, or not."""
    ctx = dict(ctx)
    icontains = ctx.pop("icontains", ())
    issue = check(rule_cls(), operation, **ctx)
    if not expected:
        assert issue is None, f"unexpected {issue.rule_id}: {issue.message}"
        return
    assert issue is not None, "rule did not fire"
    assert issue.rule_id == rule_cls.rule_id
    assert issue.severity == rule_cls.severity
    for text in contains:
        assert text in issue.message
    for text in icontains:
        assert text in issue.message.lower()
