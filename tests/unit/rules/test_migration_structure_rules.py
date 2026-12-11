"""Tests for migration-structure rules (SM038, SM054).

These rules look at a whole migration (``check_migration``), so each case is
a list of operations and the number of issues it must produce.
"""

from __future__ import annotations

import pytest
from django.db import migrations, models

from django_safe_migrations.rules.migration_structure import (
    MixedSchemaAndDataRule,
    MultipleHeavyOpsSameTableRule,
)
from tests.conftest import MockMigration


def _noop(apps, schema_editor):
    pass


def _nullable(name: str, max_length: int = 50) -> migrations.AddField:
    return migrations.AddField(
        "user", name, models.CharField(max_length=max_length, null=True)
    )


@pytest.mark.parametrize(
    "rule_cls,operations,count",
    [
        pytest.param(
            MixedSchemaAndDataRule,
            [
                _nullable("email"),
                migrations.RunPython(_noop, migrations.RunPython.noop),
            ],
            1,
            id="SM038-flags_schema_plus_runpython",
        ),
        pytest.param(
            MixedSchemaAndDataRule,
            [_nullable("email"), migrations.RunSQL("UPDATE app_user SET email = ''")],
            1,
            id="SM038-flags_schema_plus_runsql_dml",
        ),
        pytest.param(
            MixedSchemaAndDataRule,
            # Regression: a comment above the DML hid it from the check.
            [
                _nullable("email"),
                migrations.RunSQL(
                    "-- backfill\n/* step 1 */ UPDATE app_user SET a = 1"
                ),
            ],
            1,
            id="SM038-flags_runsql_dml_after_leading_comments",
        ),
        pytest.param(
            MixedSchemaAndDataRule,
            [_nullable("email"), _nullable("phone", 20)],
            0,
            id="SM038-allows_schema_only",
        ),
        pytest.param(
            MixedSchemaAndDataRule,
            # Pure-DDL RunSQL alongside schema ops is not "data".
            [
                _nullable("email"),
                migrations.RunSQL("CREATE INDEX ix ON app_user (email)"),
            ],
            0,
            id="SM038-allows_runsql_ddl_with_schema",
        ),
        pytest.param(
            MultipleHeavyOpsSameTableRule,
            [
                migrations.AddField("user", "a", models.IntegerField(null=True)),
                migrations.AlterField("user", "b", models.IntegerField()),
                migrations.AddIndex("user", models.Index(fields=["a"], name="ix_a")),
            ],
            1,
            id="SM054-flags_three_heavy_ops_same_table",
        ),
        pytest.param(
            MultipleHeavyOpsSameTableRule,
            # Regression: a table created in the same migration is empty.
            [
                migrations.CreateModel(
                    "User", [("id", models.BigAutoField(primary_key=True))]
                ),
                migrations.AddField("user", "a", models.IntegerField(null=True)),
                migrations.AddField("user", "b", models.IntegerField(null=True)),
                migrations.AddIndex("user", models.Index(fields=["a"], name="ix_a")),
            ],
            0,
            id="SM054-ignores_table_created_in_migration",
        ),
        pytest.param(
            MultipleHeavyOpsSameTableRule,
            # Regression: a RunPython may fill the new table first.
            [
                migrations.CreateModel(
                    "User", [("id", models.BigAutoField(primary_key=True))]
                ),
                migrations.RunPython(_noop, migrations.RunPython.noop),
                migrations.AddField("user", "a", models.IntegerField(null=True)),
                migrations.AddField("user", "b", models.IntegerField(null=True)),
                migrations.AddIndex("user", models.Index(fields=["a"], name="ix_a")),
            ],
            1,
            id="SM054-counts_new_table_after_runpython",
        ),
        pytest.param(
            MultipleHeavyOpsSameTableRule,
            [
                migrations.AddField("user", "a", models.IntegerField(null=True)),
                migrations.AddField("order", "b", models.IntegerField(null=True)),
                migrations.AddField("item", "c", models.IntegerField(null=True)),
            ],
            0,
            id="SM054-allows_ops_on_different_tables",
        ),
        pytest.param(
            MultipleHeavyOpsSameTableRule,
            # Two heavy ops on one table is below the threshold.
            [
                migrations.AddField("user", "a", models.IntegerField(null=True)),
                migrations.AlterField("user", "b", models.IntegerField()),
            ],
            0,
            id="SM054-allows_two_heavy_ops",
        ),
    ],
)
def test_migration_level_rule(rule_cls, operations, count):
    issues = rule_cls().check_migration(MockMigration(operations=operations))
    assert len(issues) == count
    assert all(issue.rule_id == rule_cls.rule_id for issue in issues)
