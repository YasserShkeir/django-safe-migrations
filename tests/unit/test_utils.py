"""Tests for utility functions."""

from __future__ import annotations

import importlib
import os
from unittest.mock import MagicMock, patch

import pytest
from django.db import connection, migrations, models

from django_safe_migrations.utils import (
    _get_operation_line_number_ast,
    _get_operation_line_number_fallback,
    format_operation_name,
    get_db_vendor,
    get_migration_file_path,
    get_operation_line_number,
    resolve_field_before_operation,
)

INITIAL = "tests.test_project.testapp.migrations.0001_initial"


@pytest.mark.parametrize(
    "operation,expected",
    [
        (
            migrations.AddField("user", "email", models.CharField(max_length=255)),
            "AddField(user.email)",
        ),
        (migrations.DeleteModel(name="OldModel"), "DeleteModel(OldModel)"),
        (migrations.RemoveField("user", "old_field"), "RemoveField(user.old_field)"),
        (migrations.RunSQL(sql="SELECT 1"), "RunSQL"),
        (
            migrations.AddIndex(
                "user", models.Index(fields=["email"], name="user_email_idx")
            ),
            "AddIndex(user)",
        ),
        (
            migrations.RenameField("user", "username", "login"),
            "RenameField(user.username)",
        ),
    ],
    ids=lambda v: v if isinstance(v, str) else type(v).__name__,
)
def test_format_operation_name(operation, expected):
    assert format_operation_name(operation) == expected


def test_get_migration_file_path_for_real_migration():
    path = get_migration_file_path(importlib.import_module(INITIAL).Migration)
    assert path is not None
    assert path.endswith("0001_initial.py")
    assert os.path.exists(path)


@pytest.mark.parametrize(
    "module",
    [
        "builtins",  # importable, but has no __file__
        "nonexistent.module.path",  # not importable
    ],
)
def test_get_migration_file_path_none(module):
    migration = MagicMock()
    migration.__module__ = module
    assert get_migration_file_path(migration) is None


def test_get_operation_line_number_on_real_migration():
    migration = importlib.import_module(INITIAL).Migration
    assert get_operation_line_number(migration, 0) == 14
    assert get_operation_line_number(migration, 1) == 30
    assert get_operation_line_number(migration, 999) is None


def test_get_operation_line_number_without_file():
    migration = MagicMock()
    migration.__module__ = "nonexistent.module"
    assert get_operation_line_number(migration, 0) is None


def test_get_operation_line_number_reads_the_resolved_file(tmp_path):
    path = tmp_path / "0002_x.py"
    path.write_text(TWO_OPERATIONS)
    with patch(
        "django_safe_migrations.utils.get_migration_file_path", return_value=str(path)
    ):
        assert get_operation_line_number(MagicMock(), 1) == 8


TWO_OPERATIONS = """from django.db import migrations, models

class Migration:
    dependencies = []

    operations = [
        migrations.CreateModel(name="Model1", fields=[]),
        migrations.AddField(
            model_name="model1",
            name="field1",
            field=models.CharField(max_length=100),
        ),
    ]
"""

WITH_COMMENTS = """from django.db import migrations, models

class Migration:
    dependencies = []

    operations = [
        # This is a comment that should be ignored
        migrations.CreateModel(
            name="TestModel",
            fields=[("id", models.AutoField(primary_key=True))],
        ),
        # Another comment
        migrations.AddField(
            model_name="testmodel",
            name="email",
            field=models.CharField(max_length=255),
        ),
    ]
"""

MULTILINE_STRING = '''from django.db import migrations

class Migration:
    dependencies = []

    operations = [
        migrations.RunSQL(
            sql="""
                SELECT * FROM table
                WHERE something = 'value'
            """,
            reverse_sql="SELECT 1",
        ),
        migrations.RunPython(code=lambda apps, schema_editor: None),
    ]
'''

ONE_OPERATION = """from django.db import migrations

class Migration:
    operations = [
        migrations.CreateModel(name="Test", fields=[]),
    ]
"""

SYNTAX_ERROR = """from django.db import migrations

class Migration:
    operations = [
        migrations.CreateModel(name="Test", fields=[]  # Missing closing paren
    ]
"""

NO_OPERATIONS = """from django.db import migrations

class Migration:
    dependencies = []
    # No operations defined
"""


@pytest.mark.parametrize(
    "source,index,expected",
    [
        pytest.param(TWO_OPERATIONS, 0, 7, id="first"),
        pytest.param(TWO_OPERATIONS, 1, 8, id="second"),
        pytest.param(WITH_COMMENTS, 0, 8, id="comments_first"),
        pytest.param(WITH_COMMENTS, 1, 13, id="comments_second"),
        pytest.param(MULTILINE_STRING, 0, 7, id="multiline_string_first"),
        pytest.param(MULTILINE_STRING, 1, 14, id="multiline_string_second"),
        pytest.param(ONE_OPERATION, 5, None, id="index_out_of_range"),
        pytest.param(SYNTAX_ERROR, 0, None, id="syntax_error"),
        pytest.param(NO_OPERATIONS, 0, None, id="no_operations"),
    ],
)
def test_operation_line_number_ast(tmp_path, source, index, expected):
    path = tmp_path / "migration.py"
    path.write_text(source)
    assert _get_operation_line_number_ast(str(path), index) == expected


def test_operation_line_number_fallback(tmp_path):
    path = tmp_path / "migration.py"
    path.write_text(ONE_OPERATION)
    assert _get_operation_line_number_fallback(str(path), 0) == 5
    assert _get_operation_line_number_fallback("/nonexistent/path.py", 0) is None


def test_get_db_vendor_reads_the_connection():
    assert get_db_vendor() == connection.vendor


def test_get_db_vendor_unknown_when_the_connection_fails():
    class BrokenConnection:
        @property
        def vendor(self):
            raise RuntimeError("no database")

    with patch("django.db.connection", BrokenConnection()):
        assert get_db_vendor() == "unknown"


@pytest.mark.parametrize(
    "app_label,migration_name,model_name,field_name",
    [
        ("nonexistent_app", "0001_initial", "mymodel", "myfield"),
        ("testapp", "0001_initial", "nonexistent_model", "myfield"),
        ("testapp", "0001_initial", "testmodel", "nonexistent_field"),
    ],
    ids=["unknown_migration", "unknown_model", "unknown_field"],
)
def test_resolve_field_before_operation_none(
    app_label, migration_name, model_name, field_name
):
    assert (
        resolve_field_before_operation(
            app_label=app_label,
            migration_name=migration_name,
            operation_index=0,
            model_name=model_name,
            field_name=field_name,
        )
        is None
    )


def test_resolve_field_before_operation_finds_the_old_field():
    """0001 creates User.username; 0005 is the first unreplaced later migration."""
    field = resolve_field_before_operation(
        app_label="testapp",
        migration_name="0005_drop_column",
        operation_index=0,
        model_name="user",
        field_name="username",
    )
    assert isinstance(field, models.CharField)


def test_resolve_field_before_operation_sees_null_true():
    """0013 adds User.order with null=True; 0014 alters it to NOT NULL."""
    field = resolve_field_before_operation(
        app_label="testapp",
        migration_name="0014_alterfield_null_false",
        operation_index=0,
        model_name="user",
        field_name="order",
    )
    assert isinstance(field, models.IntegerField)
    assert field.null is True
