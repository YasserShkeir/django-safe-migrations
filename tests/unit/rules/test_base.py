"""Tests for BaseRule shared behavior (db + Django version gating)."""

from __future__ import annotations

from typing import Optional

import pytest

from django_safe_migrations.rules.base import BaseRule, Issue, Severity


class _NoopRule(BaseRule):
    """Minimal concrete rule for exercising the gating helpers."""

    rule_id = "SMTEST"
    severity = Severity.INFO
    description = "test"

    def check(self, operation, migration, **kwargs) -> Optional[Issue]:
        return None


@pytest.mark.parametrize(
    "min_version,applies",
    [
        pytest.param(None, True, id="no_gate_applies_everywhere"),
        pytest.param((3, 2), True, id="past_version_applies"),
        pytest.param((99, 0), False, id="future_version_does_not_apply"),
    ],
)
def test_applies_to_django(min_version, applies):
    """The django_min_version gate."""

    class Rule(_NoopRule):
        django_min_version = min_version

    assert Rule().applies_to_django() is applies
