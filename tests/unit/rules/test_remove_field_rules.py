"""Tests for RemoveField and DeleteModel rules."""

import pytest
from django.db import migrations

from django_safe_migrations.rules.remove_field import (
    DropColumnUnsafeRule,
    DropTableUnsafeRule,
)
from tests.unit.rules.cases import assert_case, fires

SM002_CASES = [
    fires(
        "detects_remove_field",
        migrations.RemoveField(model_name="user", name="old_field"),
        "old_field",
        icontains=("user",),
    ),
]


@pytest.mark.parametrize("operation,expected,contains,ctx", SM002_CASES)
def test_sm002(operation, expected, contains, ctx):
    """SM002 (DropColumnUnsafeRule)."""
    assert_case(DropColumnUnsafeRule, operation, expected, contains, ctx)


SM003_CASES = [
    fires("detects_delete_model", migrations.DeleteModel(name="OldModel"), "OldModel"),
]


@pytest.mark.parametrize("operation,expected,contains,ctx", SM003_CASES)
def test_sm003(operation, expected, contains, ctx):
    """SM003 (DropTableUnsafeRule)."""
    assert_case(DropTableUnsafeRule, operation, expected, contains, ctx)
