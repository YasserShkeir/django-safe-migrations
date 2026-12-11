"""Tests for constraint rules (SM009, SM015, SM017)."""

from __future__ import annotations

import django
import pytest
from django.db import migrations, models
from django.db.models import UniqueConstraint

from django_safe_migrations.rules.constraints import (
    AddCheckConstraintRule,
    AddExclusionConstraintRule,
    AddUniqueConstraintRule,
    AlterUniqueTogetherRule,
)
from tests.unit.rules.cases import assert_case, fires, silent


class ExclusionConstraint:
    """Stand-in for the postgres ExclusionConstraint.

    SM056 matches the class name, so django.contrib.postgres (which needs a
    PostgreSQL driver) is not imported.
    """

    name = "excl"


def get_check_constraint(**kwargs):
    """Create a CheckConstraint compatible with Django version."""
    if django.VERSION >= (5, 1):
        if "check" in kwargs:
            kwargs["condition"] = kwargs.pop("check")
    return models.CheckConstraint(**kwargs)


SM009_CASES = [
    fires(
        "detects_unique_constraint",
        migrations.AddConstraint(
            model_name="user",
            constraint=models.UniqueConstraint(
                fields=["email", "tenant_id"],
                name="unique_email_per_tenant",
            ),
        ),
        "unique_email_per_tenant",
        "email, tenant_id",
    ),
    silent(
        "ignores_check_constraint",
        migrations.AddConstraint(
            model_name="order",
            constraint=get_check_constraint(
                check=models.Q(amount__gte=0),
                name="positive_amount",
            ),
        ),
    ),
    silent(
        "ignores_other_operations",
        migrations.AddField(
            model_name="user",
            name="email",
            field=models.CharField(max_length=255),
        ),
    ),
    # SM009 defers to SM011 on PostgreSQL, and fires elsewhere.
    silent(
        "skips_on_postgresql",
        migrations.AddConstraint(
            model_name="user",
            constraint=models.UniqueConstraint(fields=["email"], name="unique_email"),
        ),
        vendor="postgresql",
    ),
    fires(
        "fires_on_mysql",
        migrations.AddConstraint(
            model_name="user",
            constraint=models.UniqueConstraint(fields=["email"], name="unique_email"),
        ),
        vendor="mysql",
    ),
    fires(
        "fires_when_no_db_vendor",
        migrations.AddConstraint(
            model_name="user",
            constraint=models.UniqueConstraint(fields=["email"], name="unique_email"),
        ),
    ),
]


@pytest.mark.parametrize("operation,expected,contains,ctx", SM009_CASES)
def test_sm009(operation, expected, contains, ctx):
    """SM009 (AddUniqueConstraintRule)."""
    assert_case(AddUniqueConstraintRule, operation, expected, contains, ctx)


SM015_CASES = [
    fires(
        "detects_alter_unique_together",
        migrations.AlterUniqueTogether(
            name="user",
            unique_together={("email", "tenant_id")},
        ),
        "UniqueConstraint",
        icontains=("uniqueconstraint",),
    ),
    silent(
        "ignores_removing_unique_together",
        migrations.AlterUniqueTogether(
            name="user",
            unique_together=set(),
        ),
    ),
    silent(
        "ignores_other_operations",
        migrations.AddField(
            model_name="user",
            name="email",
            field=models.CharField(max_length=255),
        ),
    ),
]


@pytest.mark.parametrize("operation,expected,contains,ctx", SM015_CASES)
def test_sm015(operation, expected, contains, ctx):
    """SM015 (AlterUniqueTogetherRule)."""
    assert_case(AlterUniqueTogetherRule, operation, expected, contains, ctx)


class AddConstraintNotValid(migrations.AddConstraint):
    """Stand-in for django.contrib.postgres's operation (it needs psycopg)."""


def _real_add_constraint_not_valid():
    operations = pytest.importorskip("django.contrib.postgres.operations")
    return operations.AddConstraintNotValid(
        model_name="order",
        constraint=get_check_constraint(check=models.Q(amount__gte=0), name="pos"),
    )


SM017_CASES = [
    fires(
        "detects_check_constraint",
        migrations.AddConstraint(
            model_name="order",
            constraint=get_check_constraint(
                check=models.Q(amount__gte=0),
                name="positive_amount",
            ),
        ),
        "positive_amount",
        icontains=("validate",),
    ),
    silent(
        "ignores_unique_constraint",
        migrations.AddConstraint(
            model_name="user",
            constraint=models.UniqueConstraint(
                fields=["email"],
                name="unique_email",
            ),
        ),
    ),
    silent(
        "ignores_other_operations",
        migrations.AddField(
            model_name="order",
            name="amount",
            field=models.DecimalField(max_digits=10, decimal_places=2),
        ),
    ),
    # Regression: the NOT VALID operation (the safe pattern) was reported as
    # validating every row.
    silent(
        "ignores_add_constraint_not_valid",
        AddConstraintNotValid(
            model_name="order",
            constraint=get_check_constraint(check=models.Q(amount__gte=0), name="pos"),
        ),
    ),
    silent(
        "ignores_contrib_postgres_add_constraint_not_valid",
        _real_add_constraint_not_valid,
    ),
]


@pytest.mark.parametrize("operation,expected,contains,ctx", SM017_CASES)
def test_sm017(operation, expected, contains, ctx):
    """SM017 (AddCheckConstraintRule)."""
    assert_case(AddCheckConstraintRule, operation, expected, contains, ctx)


SM056_CASES = [
    silent(
        "allows_unique_constraint",
        migrations.AddConstraint(
            model_name="booking",
            constraint=UniqueConstraint(fields=["code"], name="u"),
        ),
        vendor="postgresql",
    ),
    fires(
        "flags_exclusion_constraint",
        migrations.AddConstraint(
            model_name="booking", constraint=ExclusionConstraint()
        ),
        vendor="postgresql",
    ),
]


@pytest.mark.parametrize("operation,expected,contains,ctx", SM056_CASES)
def test_sm056(operation, expected, contains, ctx):
    """SM056 (AddExclusionConstraintRule)."""
    assert_case(AddExclusionConstraintRule, operation, expected, contains, ctx)
