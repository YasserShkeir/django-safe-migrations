"""Tests for AddIndex rules."""

from unittest.mock import MagicMock

import pytest
from django.db import migrations, models

from django_safe_migrations.rules.add_index import (
    ConcurrentInAtomicMigrationRule,
    UnsafeIndexCreationRule,
    UnsafeIndexDeletionRule,
    UnsafeUniqueConstraintRule,
)
from tests.unit.rules.cases import assert_case, fires, silent
from tests.unit.rules.test_constraints import get_check_constraint


def _concurrent_op(op_class_name: str) -> MagicMock:
    """Stand in for a django.contrib.postgres concurrent operation.

    The rule matches by class name, so this avoids importing
    django.contrib.postgres (which needs a PostgreSQL driver).
    """
    mock_op = MagicMock()
    mock_op.__class__.__name__ = op_class_name
    mock_op.model_name = "user"
    return mock_op


class RemoveIndexConcurrently(migrations.RemoveIndex):
    """Fake RemoveIndexConcurrently: SM030 matches the class name."""


SM010_CASES = [
    fires(
        "detects_add_index",
        migrations.AddIndex(
            model_name="user",
            index=models.Index(fields=["email"], name="user_email_idx"),
        ),
        "user_email_idx",
    ),
]


@pytest.mark.parametrize("operation,expected,contains,ctx", SM010_CASES)
def test_sm010(operation, expected, contains, ctx):
    """SM010 (UnsafeIndexCreationRule)."""
    assert_case(UnsafeIndexCreationRule, operation, expected, contains, ctx)


SM011_CASES = [
    fires(
        "detects_unique_constraint",
        migrations.AddConstraint(
            model_name="user",
            constraint=models.UniqueConstraint(
                fields=["email"], name="unique_user_email"
            ),
        ),
        "unique_user_email",
    ),
    silent(
        "ignores_non_unique_constraints",
        migrations.AddConstraint(
            model_name="user",
            constraint=get_check_constraint(
                check=models.Q(age__gte=0), name="age_positive"
            ),
        ),
    ),
]


@pytest.mark.parametrize("operation,expected,contains,ctx", SM011_CASES)
def test_sm011(operation, expected, contains, ctx):
    """SM011 (UnsafeUniqueConstraintRule)."""
    assert_case(UnsafeUniqueConstraintRule, operation, expected, contains, ctx)


SM018_CASES = [
    fires(
        "detects_add_index_concurrently_in_atomic_migration",
        _concurrent_op("AddIndexConcurrently"),
        "atomic = False",
        "AddIndexConcurrently",
    ),
    fires(
        "detects_remove_index_concurrently_in_atomic_migration",
        _concurrent_op("RemoveIndexConcurrently"),
        "RemoveIndexConcurrently",
    ),
    silent(
        "ignores_non_concurrent_operations",
        migrations.AddIndex(
            model_name="user",
            index=models.Index(fields=["email"], name="user_email_idx"),
        ),
    ),
    silent(
        "ignores_other_operations",
        migrations.AddField(
            model_name="user", name="email", field=models.CharField(max_length=255)
        ),
    ),
    silent(
        "allows_concurrent_in_non_atomic_migration",
        _concurrent_op("AddIndexConcurrently"),
        atomic=False,
    ),
    fires(
        "explicit_atomic_true_still_flagged",
        _concurrent_op("AddIndexConcurrently"),
        atomic=True,
    ),
    # Regression: RunSQL that PostgreSQL refuses inside a transaction block
    # passed, then failed at migrate.
    fires(
        "flags_runsql_create_index_concurrently",
        migrations.RunSQL(
            "CREATE INDEX CONCURRENTLY user_email_idx ON app_user (email);",
            reverse_sql="DROP INDEX CONCURRENTLY user_email_idx;",
        ),
        "atomic = False",
        "RunSQL",
    ),
    fires(
        "flags_runsql_create_unique_index_concurrently_after_comment",
        migrations.RunSQL(
            [
                "SET lock_timeout = '5s'",
                "-- build it online\n"
                "create unique index concurrently if not exists u ON t (c)",
            ]
        ),
    ),
    fires(
        "flags_runsql_drop_index_concurrently",
        migrations.RunSQL("DROP INDEX CONCURRENTLY IF EXISTS user_email_idx"),
    ),
    fires(
        "flags_runsql_reindex_concurrently",
        migrations.RunSQL("REINDEX (VERBOSE) INDEX CONCURRENTLY user_email_idx"),
    ),
    fires(
        "flags_runsql_reindex_concurrently_option",
        migrations.RunSQL("REINDEX (CONCURRENTLY) TABLE x"),
    ),
    fires(
        "flags_runsql_reindex_concurrently_option_true",
        migrations.RunSQL("REINDEX (VERBOSE, CONCURRENTLY ON) INDEX x"),
    ),
    fires(
        "flags_runsql_reindex_table_concurrently_after_options",
        migrations.RunSQL("REINDEX (VERBOSE) TABLE CONCURRENTLY x"),
    ),
    fires(
        "flags_runsql_reindex_database_concurrently_without_name",
        migrations.RunSQL("reindex database concurrently"),
    ),
    silent(
        "ignores_runsql_reindex_of_table_named_concurrently_tbl",
        migrations.RunSQL("REINDEX TABLE concurrently_tbl"),
    ),
    # Regressions: CONCURRENTLY outside the place the grammar gives it.
    silent(
        "ignores_concurrently_in_trailing_comment",
        migrations.RunSQL("REINDEX INDEX foo -- cannot use CONCURRENTLY here"),
    ),
    silent(
        "ignores_concurrently_option_set_false",
        migrations.RunSQL("REINDEX (CONCURRENTLY false) TABLE x"),
    ),
    silent(
        "allows_runsql_concurrently_in_non_atomic_migration",
        migrations.RunSQL("CREATE INDEX CONCURRENTLY i ON t (c)"),
        atomic=False,
    ),
    silent(
        "ignores_runsql_plain_create_index",
        migrations.RunSQL("CREATE INDEX i ON t (c)"),
    ),
    silent(
        "ignores_concurrently_in_comment_or_string",
        migrations.RunSQL(
            "/* CREATE INDEX CONCURRENTLY later */ "
            "INSERT INTO log VALUES ('CREATE INDEX CONCURRENTLY i ON t (c)')"
        ),
    ),
]


@pytest.mark.parametrize("operation,expected,contains,ctx", SM018_CASES)
def test_sm018(operation, expected, contains, ctx):
    """SM018 (ConcurrentInAtomicMigrationRule)."""
    assert_case(ConcurrentInAtomicMigrationRule, operation, expected, contains, ctx)


SM030_CASES = [
    fires(
        "detects_remove_index",
        migrations.RemoveIndex(
            model_name="user",
            name="user_email_idx",
        ),
        "user_email_idx",
        "CONCURRENTLY",
    ),
    silent(
        "ignores_add_index_operations",
        migrations.AddIndex(
            model_name="user",
            index=models.Index(fields=["email"], name="user_email_idx"),
        ),
    ),
    fires(
        "includes_index_name_in_message",
        migrations.RemoveIndex(
            model_name="order",
            name="order_created_at_idx",
        ),
        "order_created_at_idx",
        "order",
    ),
    silent(
        "allows_remove_index_concurrently",
        RemoveIndexConcurrently(model_name="user", name="user_email_idx"),
    ),
]


@pytest.mark.parametrize("operation,expected,contains,ctx", SM030_CASES)
def test_sm030(operation, expected, contains, ctx):
    """SM030 (UnsafeIndexDeletionRule)."""
    assert_case(UnsafeIndexDeletionRule, operation, expected, contains, ctx)
