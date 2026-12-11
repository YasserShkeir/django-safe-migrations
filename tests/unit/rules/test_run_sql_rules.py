"""Tests for RunSQL and RunPython rules."""

import inspect

import pytest
from django.db import migrations

from django_safe_migrations.rules.run_sql import (
    ConstraintMissingNotValidRule,
    DirectModelImportInRunPythonRule,
    DropDatabaseInRunSQLRule,
    EnumAddValueInTransactionRule,
    LargeDataMigrationRule,
    PreferIfExistsRule,
    RequireLockTimeoutRule,
    RunPythonNoBatchingRule,
    RunPythonWithoutReverseRule,
    RunSQLWithoutReverseRule,
    SQLInjectionPatternRule,
    TransactionNestingInRunSQLRule,
    TruncateInRunSQLRule,
)
from tests.conftest import MockMigration
from tests.unit.rules.cases import assert_case, fires, silent
from tests.unit.rules.fixtures import module_level_model_import as module_level


def _bulk_update_all(apps, schema_editor):
    User = apps.get_model("testapp", "User")
    User.objects.all().update(is_active=True)


def _bulk_delete_all(apps, schema_editor):
    Log = apps.get_model("testapp", "Log")
    Log.objects.all().delete()


_LOCK_TIMEOUT = migrations.RunSQL(
    sql="SET lock_timeout = '5s'", reverse_sql=migrations.RunSQL.noop
)
_DDL = migrations.RunSQL(
    sql="ALTER TABLE users ADD COLUMN age INTEGER",
    reverse_sql=migrations.RunSQL.noop,
)
_DDL_WITH_REVERSE = migrations.RunSQL(
    sql="ALTER TABLE users ADD COLUMN age INTEGER",
    reverse_sql="ALTER TABLE users DROP COLUMN age",
)


def _source_inspection_available() -> bool:
    """Check if inspect.getsource() works in this environment."""
    try:
        inspect.getsource(_source_inspection_available)
        return True
    except OSError:
        return False


def forward_func(apps, schema_editor):
    pass


def forward_func_2(apps, schema_editor):
    pass


def forward_func_3(apps, schema_editor):
    pass


def reverse_func(apps, schema_editor):
    pass


def forward_func_4(apps, schema_editor):
    pass


def migrate_data(apps, schema_editor):
    Model = apps.get_model("myapp", "Model")
    for obj in Model.objects.all():
        obj.save()


def migrate_data_2(apps, schema_editor):
    Model = apps.get_model("myapp", "Model")
    for obj in Model.objects.all().iterator(chunk_size=1000):
        obj.save()


def migrate_data_3(apps, schema_editor):
    Model = apps.get_model("myapp", "Model")
    ids = Model.objects.all().values_list("id", flat=True)
    return list(ids)


def migrate_data_4(apps, schema_editor):
    Model = apps.get_model("myapp", "Model")
    batch_size = 1000
    for batch in Model.objects.all()[:batch_size]:
        batch.save()


def forward(apps, schema_editor):
    from myapp.models import User  # noqa: F401  (never executed)

    User.objects.all().update(active=True)


def forward_2(apps, schema_editor):
    user = apps.get_model("myapp", "User")
    user.objects.all().update(active=True)


SM007_CASES = [
    fires(
        "detects_runsql_without_reverse",
        migrations.RunSQL(
            sql="CREATE INDEX idx ON users (email)",
        ),
        "reverse_sql",
    ),
    silent(
        "allows_runsql_with_reverse",
        migrations.RunSQL(
            sql="CREATE INDEX idx ON users (email)",
            reverse_sql="DROP INDEX idx",
        ),
    ),
    silent(
        "allows_runsql_with_noop_reverse",
        migrations.RunSQL(
            sql="COMMENT ON TABLE users IS 'User accounts'",
            reverse_sql=migrations.RunSQL.noop,
        ),
    ),
]


@pytest.mark.parametrize("operation,expected,contains,ctx", SM007_CASES)
def test_sm007(operation, expected, contains, ctx):
    """SM007 (RunSQLWithoutReverseRule)."""
    assert_case(RunSQLWithoutReverseRule, operation, expected, contains, ctx)


SM012_CASES = [
    fires(
        "detects_enum_add_value_in_atomic_migration",
        migrations.RunSQL(
            sql="ALTER TYPE status_enum ADD VALUE 'pending'",
            reverse_sql=migrations.RunSQL.noop,
        ),
        "atomic = False",
        "cannot be used until the transaction commits",
    ),
    silent(
        "ignores_regular_sql",
        migrations.RunSQL(
            sql="CREATE INDEX idx ON users (email)",
            reverse_sql="DROP INDEX idx",
        ),
    ),
    silent(
        "does_not_match_plain_add_value_words",
        migrations.RunSQL(
            sql="INSERT INTO config (key, val) VALUES ('add', 'value')",
            reverse_sql=migrations.RunSQL.noop,
        ),
    ),
    fires(
        "still_detects_alter_type_add_value",
        migrations.RunSQL(
            sql="ALTER TYPE my_enum ADD VALUE 'new_entry'",
            reverse_sql=migrations.RunSQL.noop,
        ),
    ),
    fires(
        "detects_schema_qualified_enum",
        migrations.RunSQL(
            sql="ALTER TYPE myschema.my_enum ADD VALUE 'new_entry'",
            reverse_sql=migrations.RunSQL.noop,
        ),
    ),
    fires(
        "detects_quoted_enum",
        migrations.RunSQL(
            sql="ALTER TYPE \"My Enum\" ADD VALUE 'new_entry'",
            reverse_sql=migrations.RunSQL.noop,
        ),
    ),
    silent(
        "allows_enum_add_value_in_non_atomic_migration",
        migrations.RunSQL(
            sql="ALTER TYPE status_enum ADD VALUE 'pending'",
            reverse_sql=migrations.RunSQL.noop,
        ),
        atomic=False,
    ),
]


@pytest.mark.parametrize("operation,expected,contains,ctx", SM012_CASES)
def test_sm012(operation, expected, contains, ctx):
    """SM012 (EnumAddValueInTransactionRule)."""
    assert_case(EnumAddValueInTransactionRule, operation, expected, contains, ctx)


SM008_CASES = [
    fires("detects_runpython_operation", migrations.RunPython(forward_func)),
]


@pytest.mark.parametrize("operation,expected,contains,ctx", SM008_CASES)
def test_sm008(operation, expected, contains, ctx):
    """SM008 (LargeDataMigrationRule)."""
    assert_case(LargeDataMigrationRule, operation, expected, contains, ctx)


SM016_CASES = [
    fires(
        "detects_runpython_without_reverse",
        migrations.RunPython(forward_func_2),
        "reverse_code",
    ),
    silent(
        "allows_runpython_with_reverse",
        migrations.RunPython(forward_func_3, reverse_code=reverse_func),
    ),
    silent(
        "allows_runpython_with_noop_reverse",
        migrations.RunPython(forward_func_4, reverse_code=migrations.RunPython.noop),
    ),
    silent("ignores_runsql_operations", migrations.RunSQL(sql="SELECT 1")),
]


@pytest.mark.parametrize("operation,expected,contains,ctx", SM016_CASES)
def test_sm016(operation, expected, contains, ctx):
    """SM016 (RunPythonWithoutReverseRule)."""
    assert_case(RunPythonWithoutReverseRule, operation, expected, contains, ctx)


SM024_CASES = [
    # Regressions: the (sql, params) form is the safe, parameterised one.
    silent(
        "allows_sql_params_tuple",
        migrations.RunSQL(
            [("UPDATE app_item SET status = %s WHERE status = %s", ["a", "b"])],
            migrations.RunSQL.noop,
        ),
    ),
    # '{...}' JSON paths and array literals are data.
    silent(
        "allows_jsonb_set_path",
        migrations.RunSQL(
            "UPDATE app_user SET data = jsonb_set(data, '{address}', "
            "to_jsonb(city)) WHERE city IS NOT NULL",
            "",
        ),
    ),
    silent(
        "allows_jsonb_path_operator",
        migrations.RunSQL("SELECT data #>> '{address}' FROM app_user", ""),
    ),
    silent(
        "allows_array_literal_cast",
        migrations.RunSQL("UPDATE app_user SET tags = '{admin}'::text[]", ""),
    ),
    fires(
        "flags_format_placeholder_in_quotes",
        migrations.RunSQL("SELECT * FROM t WHERE name = '{name}'", ""),
    ),
    fires(
        "flags_plain_string_next_to_params_tuple",
        migrations.RunSQL(
            [("UPDATE t SET a = %s", [1]), "DELETE FROM t WHERE id = %s"],
            migrations.RunSQL.noop,
        ),
    ),
    fires(
        "detects_percent_s_formatting",
        migrations.RunSQL(
            sql="SELECT * FROM users WHERE id = %s",
            reverse_sql=migrations.RunSQL.noop,
        ),
    ),
    fires(
        "detects_named_formatting",
        migrations.RunSQL(
            sql="SELECT * FROM users WHERE name = %(name)s",
            reverse_sql=migrations.RunSQL.noop,
        ),
    ),
    fires(
        "detects_format_string_pattern",
        migrations.RunSQL(
            sql="SELECT * FROM users WHERE id = {user_id}",
            reverse_sql=migrations.RunSQL.noop,
        ),
    ),
    silent(
        "detects_string_concatenation",
        migrations.RunSQL(
            sql="SELECT * FROM users WHERE name = '" + "test'",
            reverse_sql=migrations.RunSQL.noop,
        ),
    ),
    silent(
        "allows_static_sql",
        migrations.RunSQL(
            sql="CREATE INDEX idx_email ON users (email)",
            reverse_sql="DROP INDEX idx_email",
        ),
    ),
    silent(
        "allows_like_percent_pattern",
        migrations.RunSQL(
            sql="SELECT * FROM users WHERE email LIKE '%something%'",
            reverse_sql=migrations.RunSQL.noop,
        ),
    ),
    silent(
        "allows_empty_json_braces",
        migrations.RunSQL(
            sql="SELECT '{}'::jsonb",
            reverse_sql=migrations.RunSQL.noop,
        ),
    ),
    fires(
        "still_detects_named_format_braces",
        migrations.RunSQL(
            sql="SELECT * FROM users WHERE id = {user_id}",
            reverse_sql=migrations.RunSQL.noop,
        ),
    ),
    fires(
        "still_detects_bare_percent_s",
        migrations.RunSQL(
            sql="UPDATE users SET name = %s WHERE id = 1",
            reverse_sql=migrations.RunSQL.noop,
        ),
    ),
]


@pytest.mark.parametrize("operation,expected,contains,ctx", SM024_CASES)
def test_sm024(operation, expected, contains, ctx):
    """SM024 (SQLInjectionPatternRule)."""
    assert_case(SQLInjectionPatternRule, operation, expected, contains, ctx)


SM026_CASES = [
    # Regressions: bulk update/delete through .all() load no rows.
    silent(
        "allows_all_update",
        migrations.RunPython(_bulk_update_all, migrations.RunPython.noop),
    ),
    silent(
        "allows_all_delete",
        migrations.RunPython(_bulk_delete_all, migrations.RunPython.noop),
    ),
    fires(
        "detects_all_without_iterator",
        migrations.RunPython(migrate_data),
        "migrate_data",
    ),
    silent("allows_all_with_iterator", migrations.RunPython(migrate_data_2)),
    silent("allows_values_list", migrations.RunPython(migrate_data_3)),
    silent("allows_batching_pattern", migrations.RunPython(migrate_data_4)),
]


@pytest.mark.parametrize("operation,expected,contains,ctx", SM026_CASES)
def test_sm026(operation, expected, contains, ctx):
    """SM026 (RunPythonNoBatchingRule)."""
    assert_case(RunPythonNoBatchingRule, operation, expected, contains, ctx)


SM035_CASES = [
    fires(
        "detects_alter_table_without_lock_timeout",
        migrations.RunSQL(
            sql="ALTER TABLE users ADD COLUMN age INTEGER",
            reverse_sql="ALTER TABLE users DROP COLUMN age",
        ),
        icontains=("lock_timeout",),
    ),
    fires(
        "detects_create_index_without_lock_timeout",
        migrations.RunSQL(
            sql="CREATE INDEX idx_email ON users (email)",
            reverse_sql="DROP INDEX idx_email",
        ),
    ),
    fires(
        "detects_drop_table_without_lock_timeout",
        migrations.RunSQL(
            sql="DROP TABLE old_users",
            reverse_sql=migrations.RunSQL.noop,
        ),
    ),
    silent(
        "allows_ddl_with_lock_timeout_in_sql",
        migrations.RunSQL(
            sql=[
                "SET lock_timeout = '5s'",
                "ALTER TABLE users ADD COLUMN age INTEGER",
                "SET lock_timeout = '0'",
            ],
            reverse_sql="ALTER TABLE users DROP COLUMN age",
        ),
    ),
    silent(
        "ignores_non_ddl_sql",
        migrations.RunSQL(
            sql="SELECT COUNT(*) FROM users",
            reverse_sql=migrations.RunSQL.noop,
        ),
    ),
    silent(
        "ignores_insert_sql",
        migrations.RunSQL(
            sql="INSERT INTO config (key, value) VALUES ('version', '1.0')",
            reverse_sql=migrations.RunSQL.noop,
        ),
    ),
    fires(
        "detects_create_table_without_lock_timeout",
        migrations.RunSQL(
            sql="CREATE TABLE temp_users (id SERIAL PRIMARY KEY)",
            reverse_sql="DROP TABLE temp_users",
        ),
    ),
    fires(
        "detects_truncate_without_lock_timeout",
        migrations.RunSQL(
            sql="TRUNCATE TABLE users",
            reverse_sql=migrations.RunSQL.noop,
        ),
    ),
    fires(
        "flags_lock_timeout_after_ddl_in_list",
        migrations.RunSQL(
            sql=[
                "ALTER TABLE users ADD COLUMN age INTEGER",
                "SET lock_timeout = '5s'",
            ],
            reverse_sql=migrations.RunSQL.noop,
        ),
    ),
    silent(
        "allows_lock_timeout_before_ddl_in_list",
        migrations.RunSQL(
            sql=[
                "SET lock_timeout = '5s'",
                "ALTER TABLE users ADD COLUMN age INTEGER",
                "SET lock_timeout = '0'",
            ],
            reverse_sql=migrations.RunSQL.noop,
        ),
    ),
    # lock_timeout set by another operation of the same migration.
    silent(
        "allows_ddl_with_lock_timeout_in_same_migration",
        _DDL_WITH_REVERSE,
        migration=MockMigration(
            operations=[
                migrations.RunSQL(sql="SET lock_timeout = '5s'"),
                _DDL_WITH_REVERSE,
            ]
        ),
    ),
    fires(
        "flags_ddl_when_lock_timeout_is_later_operation",
        _DDL,
        migration=MockMigration(operations=[_DDL, _LOCK_TIMEOUT]),
    ),
    silent(
        "allows_ddl_when_lock_timeout_is_earlier_operation",
        _DDL,
        migration=MockMigration(operations=[_LOCK_TIMEOUT, _DDL]),
    ),
]


@pytest.mark.parametrize("operation,expected,contains,ctx", SM035_CASES)
def test_sm035(operation, expected, contains, ctx):
    """SM035 (RequireLockTimeoutRule)."""
    assert_case(RequireLockTimeoutRule, operation, expected, contains, ctx)


SM036_CASES = [
    fires(
        "detects_create_table_without_if_not_exists",
        migrations.RunSQL(
            sql="CREATE TABLE temp_users (id SERIAL PRIMARY KEY)",
            reverse_sql="DROP TABLE temp_users",
        ),
        "CREATE TABLE",
        "IF NOT EXISTS",
    ),
    silent(
        "allows_create_table_with_if_not_exists",
        migrations.RunSQL(
            sql="CREATE TABLE IF NOT EXISTS temp_users (id SERIAL PRIMARY KEY)",
            reverse_sql="DROP TABLE IF EXISTS temp_users",
        ),
    ),
    fires(
        "detects_drop_table_without_if_exists",
        migrations.RunSQL(
            sql="DROP TABLE old_users",
            reverse_sql=migrations.RunSQL.noop,
        ),
        "DROP TABLE",
        "IF EXISTS",
    ),
    silent(
        "allows_drop_table_with_if_exists",
        migrations.RunSQL(
            sql="DROP TABLE IF EXISTS old_users",
            reverse_sql=migrations.RunSQL.noop,
        ),
    ),
    silent(
        "ignores_non_table_ddl",
        migrations.RunSQL(
            sql="CREATE INDEX idx_email ON users (email)",
            reverse_sql="DROP INDEX idx_email",
        ),
    ),
    silent(
        "ignores_select_statements",
        migrations.RunSQL(
            sql="SELECT * FROM users",
            reverse_sql=migrations.RunSQL.noop,
        ),
    ),
    fires(
        "case_insensitive_detection",
        migrations.RunSQL(
            sql="create table temp_users (id serial primary key)",
            reverse_sql="drop table temp_users",
        ),
    ),
    silent(
        "case_insensitive_allows_if_not_exists",
        migrations.RunSQL(
            sql="create table if not exists temp_users (id serial primary key)",
            reverse_sql="drop table if exists temp_users",
        ),
    ),
    fires(
        "handles_sql_list",
        migrations.RunSQL(
            sql=["CREATE TABLE temp_users (id SERIAL PRIMARY KEY)"],
            reverse_sql=["DROP TABLE temp_users"],
        ),
    ),
    fires(
        "detects_bare_create_among_safe_siblings_list",
        migrations.RunSQL(
            sql=[
                "CREATE TABLE IF NOT EXISTS a (id INTEGER)",
                "CREATE TABLE b (id INTEGER)",
            ],
            reverse_sql=migrations.RunSQL.noop,
        ),
        "CREATE TABLE",
    ),
    fires(
        "detects_bare_create_in_multistatement_string",
        migrations.RunSQL(
            sql=(
                "CREATE TABLE IF NOT EXISTS a (id INTEGER); "
                "CREATE TABLE b (id INTEGER);"
            ),
            reverse_sql=migrations.RunSQL.noop,
        ),
    ),
    fires(
        "detects_bare_drop_among_safe_siblings",
        migrations.RunSQL(
            sql="DROP TABLE IF EXISTS a; DROP TABLE b;",
            reverse_sql=migrations.RunSQL.noop,
        ),
        "DROP TABLE",
    ),
    silent(
        "allows_all_safe_multistatement",
        migrations.RunSQL(
            sql=[
                "CREATE TABLE IF NOT EXISTS a (id INTEGER)",
                "DROP TABLE IF EXISTS b",
            ],
            reverse_sql=migrations.RunSQL.noop,
        ),
    ),
    fires(
        "handles_sql_list_with_params_tuples",
        migrations.RunSQL(
            sql=[("CREATE TABLE a (id INTEGER)", None)],
            reverse_sql=migrations.RunSQL.noop,
        ),
    ),
]


@pytest.mark.parametrize("operation,expected,contains,ctx", SM036_CASES)
def test_sm036(operation, expected, contains, ctx):
    """SM036 (PreferIfExistsRule)."""
    assert_case(PreferIfExistsRule, operation, expected, contains, ctx)


SM048_CASES = [
    silent(
        "ignores_truncate_after_semicolon_in_string",
        migrations.RunSQL("INSERT INTO log VALUES ('done; TRUNCATE')", ""),
    ),
    fires(
        "flags_truncate",
        migrations.RunSQL("TRUNCATE TABLE users", reverse_sql=migrations.RunSQL.noop),
    ),
    silent("ignores_non_truncate", migrations.RunSQL("DELETE FROM users WHERE id = 1")),
    silent(
        "ignores_truncate_in_comment",
        migrations.RunSQL("-- we will TRUNCATE later\nSELECT 1"),
    ),
    # Regression: a comment above the statement hid the keyword.
    fires(
        "flags_truncate_after_line_comment",
        migrations.RunSQL("-- remove legacy rows\nTRUNCATE legacy CASCADE;"),
    ),
    fires(
        "flags_truncate_after_block_comment",
        migrations.RunSQL("SELECT 1; /* cleanup */\n  TRUNCATE legacy"),
    ),
]


@pytest.mark.parametrize("operation,expected,contains,ctx", SM048_CASES)
def test_sm048(operation, expected, contains, ctx):
    """SM048 (TruncateInRunSQLRule)."""
    assert_case(TruncateInRunSQLRule, operation, expected, contains, ctx)


SM050_CASES = [
    fires("flags_drop_database", migrations.RunSQL("DROP DATABASE production")),
    fires("flags_drop_schema", migrations.RunSQL("DROP SCHEMA legacy CASCADE")),
    fires(
        "flags_drop_schema_after_comments",
        migrations.RunSQL("/* cleanup */ -- old schema\nDROP SCHEMA legacy CASCADE;"),
    ),
    silent(
        "ignores_drop_schema_inside_comment",
        migrations.RunSQL("/* DROP SCHEMA legacy */ SELECT 1"),
    ),
    silent(
        "ignores_drop_table",
        migrations.RunSQL("DROP TABLE temp", reverse_sql=migrations.RunSQL.noop),
    ),
]


@pytest.mark.parametrize("operation,expected,contains,ctx", SM050_CASES)
def test_sm050(operation, expected, contains, ctx):
    """SM050 (DropDatabaseInRunSQLRule)."""
    assert_case(DropDatabaseInRunSQLRule, operation, expected, contains, ctx)


SM049_CASES = [
    # Regression: BEGIN/END inside a dollar-quoted PL/pgSQL body is not
    # transaction control.
    silent(
        "allows_plpgsql_function_body",
        migrations.RunSQL(
            "CREATE FUNCTION touch() RETURNS trigger AS $$ "
            "DECLARE ts timestamptz; BEGIN NEW.updated := now(); RETURN NEW; END; "
            "$$ LANGUAGE plpgsql;",
            "DROP FUNCTION touch()",
        ),
    ),
    silent(
        "allows_begin_inside_string_literal",
        migrations.RunSQL("INSERT INTO log VALUES ('step; BEGIN')", ""),
    ),
    fires(
        "flags_begin_in_atomic", migrations.RunSQL("BEGIN; UPDATE t SET x = 1; COMMIT")
    ),
    fires(
        "flags_commit_after_leading_comment",
        migrations.RunSQL("-- end the transaction first\nCOMMIT; VACUUM t"),
    ),
    silent(
        "ignores_case_end",
        migrations.RunSQL("UPDATE t SET y = CASE WHEN x THEN 1 ELSE 0 END"),
    ),
    silent(
        "allows_in_non_atomic_migration",
        migrations.RunSQL("BEGIN; UPDATE t SET x = 1; COMMIT"),
        atomic=False,
    ),
]


@pytest.mark.parametrize("operation,expected,contains,ctx", SM049_CASES)
def test_sm049(operation, expected, contains, ctx):
    """SM049 (TransactionNestingInRunSQLRule)."""
    assert_case(TransactionNestingInRunSQLRule, operation, expected, contains, ctx)


SM047_CASES = [
    fires(
        "flags_fk_without_not_valid",
        migrations.RunSQL(
            "ALTER TABLE orders ADD CONSTRAINT fk_u "
            "FOREIGN KEY (uid) REFERENCES users(id)"
        ),
        vendor="postgresql",
    ),
    silent(
        "allows_with_not_valid",
        migrations.RunSQL(
            "ALTER TABLE orders ADD CONSTRAINT c " "CHECK (total >= 0) NOT VALID"
        ),
        vendor="postgresql",
    ),
    silent(
        "ignores_unique_constraint",
        migrations.RunSQL("ALTER TABLE orders ADD CONSTRAINT u UNIQUE (code)"),
        vendor="postgresql",
    ),
]


@pytest.mark.parametrize("operation,expected,contains,ctx", SM047_CASES)
def test_sm047(operation, expected, contains, ctx):
    """SM047 (ConstraintMissingNotValidRule)."""
    assert_case(ConstraintMissingNotValidRule, operation, expected, contains, ctx)


SM037_CASES = [
    # Regressions: the model imported at the top of the migration module.
    fires(
        "flags_module_level_model_import",
        migrations.RunPython(module_level.uses_imported_model),
    ),
    silent(
        "allows_module_level_django_db_models_import",
        migrations.RunPython(module_level.uses_only_query_expressions),
    ),
    silent(
        "allows_unused_module_level_import",
        migrations.RunPython(module_level.does_not_use_it),
    ),
    fires(
        "flags_direct_model_import",
        migrations.RunPython(forward, migrations.RunPython.noop),
    ),
    silent(
        "allows_apps_get_model",
        migrations.RunPython(forward_2, migrations.RunPython.noop),
    ),
]


@pytest.mark.parametrize("operation,expected,contains,ctx", SM037_CASES)
def test_sm037(operation, expected, contains, ctx):
    """SM037 (DirectModelImportInRunPythonRule)."""
    assert_case(DirectModelImportInRunPythonRule, operation, expected, contains, ctx)
