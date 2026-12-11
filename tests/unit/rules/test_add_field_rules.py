"""Tests for AddField rules."""

import datetime
import uuid

import django
import pytest
from django.db import migrations, models
from django.db.models import functions
from django.utils import timezone

from django_safe_migrations.rules.add_field import (
    AddFieldWithDefaultRule,
    AddStoredGeneratedFieldRule,
    ExpensiveDefaultCallableRule,
    NotNullWithoutDbDefaultRule,
    NotNullWithoutDefaultRule,
    PreferBigIntRule,
    PreferIdentityRule,
    PreferTextOverVarcharRule,
    PreferTimestampTZRule,
    VolatileDefaultWithUniqueRule,
)
from tests.unit.rules.cases import assert_case, fires, silent


def renow_something():
    return "value"


def _with_static_db_default(field):
    """Return ``field`` with ``db_default`` set, as Django 5.0+ allows."""
    field.db_default = 0  # Any static value other than NOT_PROVIDED
    return field


def _with_python_func_db_default(field):
    """Return ``field`` with ``db_default`` set, as Django 5.0+ allows."""
    field.db_default = timezone.now  # Any Python function
    return field


def _with_db_function_db_default(field):
    """Return ``field`` with ``db_default`` set, as Django 5.0+ allows."""
    field.db_default = functions.Random
    return field


def _add_generated_field(db_persist, has_default_value=False):
    """Build the operation lazily: GeneratedField exists on Django 5.0+."""

    def build():
        from django.db.models import GeneratedField

        field = GeneratedField(
            expression=models.F("price") * 2,
            output_field=(
                models.IntegerField(default=True)
                if has_default_value
                else models.IntegerField()
            ),
            db_persist=db_persist,
        )
        return migrations.AddField(model_name="item", name="double", field=field)

    return build


NEEDS_DJANGO_50 = pytest.mark.skipif(
    django.VERSION < (5, 0), reason="GeneratedField requires Django 5.0+"
)

SM001_CASES = [
    # Regressions: these need no default (audit finding 7).
    silent(
        "allows_manytomany_field",
        migrations.AddField(
            model_name="user", name="friends", field=models.ManyToManyField("self")
        ),
    ),
    silent(
        "allows_generated_field",
        _add_generated_field(db_persist=True),
        marks=NEEDS_DJANGO_50,
    ),
    fires(
        "detects_not_null_without_default",
        migrations.AddField(
            model_name="user", name="email", field=models.CharField(max_length=255)
        ),
        "email",
        "NOT NULL",
    ),
    # Regression: db_constraint=False drops the FOREIGN KEY constraint, not the
    # NOT NULL column, which still fails on a table with rows.
    fires(
        "detects_not_null_foreign_key_without_db_constraint",
        migrations.AddField(
            model_name="user",
            name="team",
            field=models.ForeignKey(
                "auth.Group", on_delete=models.CASCADE, db_constraint=False
            ),
        ),
        "team",
    ),
    silent(
        "allows_nullable_foreign_key_without_db_constraint",
        migrations.AddField(
            model_name="user",
            name="team",
            field=models.ForeignKey(
                "auth.Group", on_delete=models.CASCADE, db_constraint=False, null=True
            ),
        ),
    ),
    silent(
        "allows_nullable_field",
        migrations.AddField(
            model_name="user",
            name="nickname",
            field=models.CharField(max_length=255, null=True),
        ),
    ),
    silent(
        "allows_field_with_default",
        migrations.AddField(
            model_name="user",
            name="status",
            field=models.CharField(max_length=50, default="active"),
        ),
    ),
    silent(
        "allows_auto_field",
        migrations.AddField(
            model_name="user",
            name="id",
            field=models.AutoField(primary_key=True),
        ),
    ),
    silent(
        "allows_bigauto_field",
        migrations.AddField(
            model_name="user",
            name="id",
            field=models.BigAutoField(primary_key=True),
        ),
    ),
    silent(
        "allows_boolean_with_default",
        migrations.AddField(
            model_name="user",
            name="is_active",
            field=models.BooleanField(default=True),
        ),
    ),
    fires(
        "detects_boolean_without_default",
        migrations.AddField(
            model_name="user",
            name="is_active",
            field=models.BooleanField(),  # No default, NOT NULL by default
        ),
    ),
    silent(
        "allows_nullable_foreign_key",
        migrations.AddField(
            model_name="article",
            name="author",
            field=models.ForeignKey(
                to="auth.User",
                on_delete=models.SET_NULL,
                null=True,
            ),
        ),
    ),
    fires(
        "detects_uuidfield_without_default",
        migrations.AddField(
            model_name="user",
            name="uuid",
            field=models.UUIDField(),  # No default, NOT NULL by default
        ),
    ),
    silent(
        "allows_uuidfield_with_uuid4_default",
        migrations.AddField(
            model_name="user",
            name="uuid",
            field=models.UUIDField(default=uuid.uuid4),
        ),
    ),
    fires(
        "detects_uuidfield_with_python_func_db_default",
        migrations.AddField(
            model_name="user",
            name="uuid",
            field=_with_python_func_db_default(models.UUIDField()),
        ),
        marks=NEEDS_DJANGO_50,
    ),
    silent(
        "allows_uuidfield_with_db_func_db_default",
        migrations.AddField(
            model_name="user",
            name="uuid",
            field=_with_db_function_db_default(models.UUIDField()),
        ),
        marks=NEEDS_DJANGO_50,
    ),
    silent(
        "allows_nullable_uuidfield",
        migrations.AddField(
            model_name="user",
            name="uuid",
            field=models.UUIDField(null=True),
        ),
    ),
    fires(
        "detects_field_without_db_default",
        migrations.AddField(
            model_name="user",
            name="count",
            field=models.IntegerField(),  # No default, no db_default
        ),
    ),
    silent(
        "allows_field_with_db_default",
        migrations.AddField(
            model_name="user",
            name="count",
            field=_with_static_db_default(models.IntegerField()),
        ),
        marks=NEEDS_DJANGO_50,
    ),
]


@pytest.mark.parametrize("operation,expected,contains,ctx", SM001_CASES)
def test_sm001(operation, expected, contains, ctx):
    """SM001 (NotNullWithoutDefaultRule)."""
    assert_case(NotNullWithoutDefaultRule, operation, expected, contains, ctx)


SM022_CASES = [
    fires(
        "detects_timezone_now_default",
        migrations.AddField(
            model_name="article",
            name="created_at",
            field=models.DateTimeField(default=timezone.now),
        ),
        "created_at",
    ),
    fires(
        "detects_datetime_now_default",
        migrations.AddField(
            model_name="article",
            name="created_at",
            field=models.DateTimeField(default=datetime.datetime.now),
        ),
    ),
    silent(
        "allows_uuid4_default",
        migrations.AddField(
            model_name="article",
            name="uuid",
            field=models.UUIDField(default=uuid.uuid4),
        ),
    ),
    silent(
        "allows_static_default",
        migrations.AddField(
            model_name="article",
            name="status",
            field=models.CharField(max_length=50, default="draft"),
        ),
    ),
    silent(
        "exact_match_does_not_flag_substring",
        migrations.AddField(
            model_name="article",
            name="field",
            field=models.CharField(max_length=50, default=renow_something),
        ),
    ),
    fires(
        "exact_match_flags_known_slow_callable",
        migrations.AddField(
            model_name="article",
            name="created_at",
            field=models.DateTimeField(default=timezone.now),
        ),
    ),
    fires(
        "flags_date_today_callable",
        migrations.AddField(
            model_name="article",
            name="published_on",
            field=models.DateField(default=datetime.date.today),
        ),
    ),
]


@pytest.mark.parametrize("operation,expected,contains,ctx", SM022_CASES)
def test_sm022(operation, expected, contains, ctx):
    """SM022 (ExpensiveDefaultCallableRule)."""
    assert_case(ExpensiveDefaultCallableRule, operation, expected, contains, ctx)


SM028_CASES = [
    fires(
        "detects_autofield_pk",
        migrations.AddField(
            model_name="user",
            name="id",
            field=models.AutoField(primary_key=True),
        ),
        "id",
        "AutoField",
        "BigAutoField",
    ),
    fires(
        "detects_smallautofield_pk",
        migrations.AddField(
            model_name="order",
            name="id",
            field=models.SmallAutoField(primary_key=True),
        ),
        "SmallAutoField",
    ),
    silent(
        "allows_bigautofield_pk",
        migrations.AddField(
            model_name="user",
            name="id",
            field=models.BigAutoField(primary_key=True),
        ),
    ),
    silent(
        "ignores_autofield_not_pk",
        migrations.AddField(
            model_name="user",
            name="counter",
            field=models.AutoField(primary_key=False),
        ),
    ),
    fires(
        "detects_autofield_in_create_model",
        migrations.CreateModel(
            name="Article",
            fields=[
                ("id", models.AutoField(primary_key=True)),
                ("title", models.CharField(max_length=200)),
            ],
        ),
        "id",
        "Article",
    ),
    silent(
        "allows_bigautofield_in_create_model",
        migrations.CreateModel(
            name="Article",
            fields=[
                ("id", models.BigAutoField(primary_key=True)),
                ("title", models.CharField(max_length=200)),
            ],
        ),
    ),
    silent(
        "ignores_regular_field_addfield",
        migrations.AddField(
            model_name="user",
            name="email",
            field=models.CharField(max_length=255),
        ),
    ),
    fires(
        "detects_integerfield_pk",
        migrations.AddField(
            model_name="user",
            name="legacy_id",
            field=models.IntegerField(primary_key=True),
        ),
        "IntegerField",
    ),
    fires(
        "detects_smallintegerfield_pk",
        migrations.AddField(
            model_name="order",
            name="legacy_id",
            field=models.SmallIntegerField(primary_key=True),
        ),
    ),
    silent(
        "ignores_integerfield_not_pk",
        migrations.AddField(
            model_name="user",
            name="count",
            field=models.IntegerField(default=0),
        ),
    ),
    silent(
        "allows_bigintegerfield_pk",
        migrations.AddField(
            model_name="user",
            name="id",
            field=models.BigIntegerField(primary_key=True),
        ),
    ),
]


@pytest.mark.parametrize("operation,expected,contains,ctx", SM028_CASES)
def test_sm028(operation, expected, contains, ctx):
    """SM028 (PreferBigIntRule)."""
    assert_case(PreferBigIntRule, operation, expected, contains, ctx)


SM031_CASES = [
    fires(
        "detects_charfield_with_large_max_length",
        migrations.AddField(
            model_name="article",
            name="title",
            field=models.CharField(max_length=255),
        ),
        "title",
        "article",
        "TextField",
    ),
    silent(
        "allows_charfield_with_small_max_length",
        migrations.AddField(
            model_name="article",
            name="status",
            field=models.CharField(max_length=20),
        ),
    ),
    silent(
        "allows_charfield_with_max_length_32",
        migrations.AddField(
            model_name="article",
            name="code",
            field=models.CharField(max_length=32),
        ),
    ),
    fires(
        "detects_charfield_with_max_length_33",
        migrations.AddField(
            model_name="article",
            name="slug",
            field=models.CharField(max_length=33),
        ),
    ),
    silent(
        "ignores_textfield",
        migrations.AddField(
            model_name="article",
            name="body",
            field=models.TextField(),
        ),
    ),
    silent(
        "ignores_integerfield",
        migrations.AddField(
            model_name="article",
            name="views",
            field=models.IntegerField(default=0),
        ),
    ),
]


@pytest.mark.parametrize("operation,expected,contains,ctx", SM031_CASES)
def test_sm031(operation, expected, contains, ctx):
    """SM031 (PreferTextOverVarcharRule)."""
    assert_case(PreferTextOverVarcharRule, operation, expected, contains, ctx)


SM032_CASES = [
    fires(
        "detects_datetimefield_when_use_tz_false",
        migrations.AddField(
            model_name="article",
            name="created_at",
            field=models.DateTimeField(),
        ),
        "created_at",
        "USE_TZ",
        settings={"USE_TZ": False},
    ),
    silent(
        "allows_datetimefield_when_use_tz_true",
        migrations.AddField(
            model_name="article",
            name="created_at",
            field=models.DateTimeField(),
        ),
        settings={"USE_TZ": True},
    ),
    silent(
        "ignores_datefield_when_use_tz_false",
        migrations.AddField(
            model_name="article",
            name="publish_date",
            field=models.DateField(),
        ),
        settings={"USE_TZ": False},
    ),
    silent(
        "ignores_charfield_when_use_tz_false",
        migrations.AddField(
            model_name="article",
            name="title",
            field=models.CharField(max_length=255),
        ),
        settings={"USE_TZ": False},
    ),
]


@pytest.mark.parametrize("operation,expected,contains,ctx", SM032_CASES)
def test_sm032(operation, expected, contains, ctx):
    """SM032 (PreferTimestampTZRule)."""
    assert_case(PreferTimestampTZRule, operation, expected, contains, ctx)


SM033_CASES = [
    fires(
        "detects_not_null_field_with_default",
        migrations.AddField(
            model_name="user",
            name="status",
            field=models.CharField(max_length=50, default="active"),
        ),
        "status",
        "user",
    ),
    fires(
        "detects_integer_field_with_default",
        migrations.AddField(
            model_name="order",
            name="quantity",
            field=models.IntegerField(default=0),
        ),
    ),
    fires(
        "detects_boolean_field_with_default",
        migrations.AddField(
            model_name="user",
            name="is_active",
            field=models.BooleanField(default=True),
        ),
    ),
    silent(
        "allows_nullable_field_with_default",
        migrations.AddField(
            model_name="user",
            name="nickname",
            field=models.CharField(max_length=100, null=True, default=""),
        ),
    ),
    silent(
        "allows_field_without_default",
        migrations.AddField(
            model_name="user",
            name="email",
            field=models.CharField(max_length=255),
        ),
    ),
    silent(
        "allows_autofield",
        migrations.AddField(
            model_name="user",
            name="id",
            field=models.AutoField(primary_key=True),
        ),
    ),
    silent(
        "allows_bigautofield",
        migrations.AddField(
            model_name="user",
            name="id",
            field=models.BigAutoField(primary_key=True),
        ),
    ),
    silent(
        "allows_field_with_db_default",
        migrations.AddField(
            model_name="user",
            name="count",
            field=_with_static_db_default(models.IntegerField(default=0)),
        ),
        marks=NEEDS_DJANGO_50,
    ),
]


@pytest.mark.parametrize("operation,expected,contains,ctx", SM033_CASES)
def test_sm033(operation, expected, contains, ctx):
    """SM033 (AddFieldWithDefaultRule)."""
    assert_case(AddFieldWithDefaultRule, operation, expected, contains, ctx)


SM034_CASES = [
    fires(
        "detects_autofield_on_old_django",
        migrations.AddField(
            model_name="user",
            name="id",
            field=models.AutoField(primary_key=True),
        ),
        "SERIAL",
        "IDENTITY",
        django_version=(3, 2, 0, "final", 0),
    ),
    fires(
        "detects_bigautofield_on_old_django",
        migrations.AddField(
            model_name="user",
            name="id",
            field=models.BigAutoField(primary_key=True),
        ),
        "BigAutoField",
        django_version=(3, 2, 0, "final", 0),
    ),
    silent(
        "allows_autofield_on_django_4_plus",
        migrations.AddField(
            model_name="user",
            name="id",
            field=models.AutoField(primary_key=True),
        ),
        django_version=(4, 0, 0, "final", 0),
    ),
    silent(
        "allows_autofield_on_django_5",
        migrations.AddField(
            model_name="user",
            name="id",
            field=models.AutoField(primary_key=True),
        ),
        django_version=(5, 0, 0, "final", 0),
    ),
    silent(
        "ignores_non_auto_fields_on_old_django",
        migrations.AddField(
            model_name="user",
            name="email",
            field=models.CharField(max_length=255),
        ),
        django_version=(3, 2, 0, "final", 0),
    ),
]


@pytest.mark.parametrize("operation,expected,contains,ctx", SM034_CASES)
def test_sm034(operation, expected, contains, ctx):
    """SM034 (PreferIdentityRule)."""
    assert_case(PreferIdentityRule, operation, expected, contains, ctx)


SM040_CASES = [
    fires(
        "flags_unique_callable_default",
        migrations.AddField(
            model_name="user",
            name="uid",
            field=models.UUIDField(default=uuid.uuid4, unique=True),
        ),
    ),
    silent(
        "allows_unique_static_default",
        migrations.AddField(
            model_name="user",
            name="code",
            field=models.CharField(max_length=5, default="X", unique=True),
        ),
    ),
    silent(
        "allows_callable_default_not_unique",
        migrations.AddField(
            model_name="user",
            name="created",
            field=models.DateTimeField(default=timezone.now),
        ),
    ),
]


@pytest.mark.parametrize("operation,expected,contains,ctx", SM040_CASES)
def test_sm040(operation, expected, contains, ctx):
    """SM040 (VolatileDefaultWithUniqueRule)."""
    assert_case(VolatileDefaultWithUniqueRule, operation, expected, contains, ctx)


SM041_CASES = [
    fires(
        "flags_stored_generated_field",
        _add_generated_field(db_persist=True),
        marks=NEEDS_DJANGO_50,
    ),
    silent(
        "allows_virtual_generated_field",
        _add_generated_field(db_persist=False),
        marks=NEEDS_DJANGO_50,
    ),
]


@pytest.mark.parametrize("operation,expected,contains,ctx", SM041_CASES)
def test_sm041(operation, expected, contains, ctx):
    """SM041 (AddStoredGeneratedFieldRule)."""
    assert_case(AddStoredGeneratedFieldRule, operation, expected, contains, ctx)


SM051_CASES = [
    silent(
        "allows_manytomany_field",
        migrations.AddField(
            model_name="user",
            name="friends",
            field=models.ManyToManyField("self", default=True),
        ),
    ),
    silent(
        "allows_generated_field",
        _add_generated_field(db_persist=True, has_default_value=True),
        marks=NEEDS_DJANGO_50,
    ),
    silent(
        "allows_nullable_field",
        migrations.AddField(
            model_name="user",
            name="nickname",
            field=models.CharField(max_length=255, null=True, default=True),
        ),
    ),
    fires(
        "detects_field_with_default_without_db_default",
        migrations.AddField(
            model_name="user",
            name="status",
            field=models.CharField(max_length=50, default="active"),
        ),
    ),
    silent(
        "allows_field_with_db_default",
        migrations.AddField(
            model_name="user",
            name="status",
            field=_with_static_db_default(
                models.CharField(max_length=50, default=True),
            ),
        ),
    ),
    silent(
        "allows_field_with_default_and_db_default",
        migrations.AddField(
            model_name="user",
            name="status",
            field=_with_static_db_default(
                models.CharField(max_length=50, default="active")
            ),
        ),
    ),
    silent(
        "allows_auto_field",
        migrations.AddField(
            model_name="user",
            name="id",
            field=models.AutoField(primary_key=True, default=True),
        ),
    ),
    silent(
        "allows_bigauto_field",
        migrations.AddField(
            model_name="user",
            name="id",
            field=models.BigAutoField(primary_key=True, default=True),
        ),
    ),
    silent(
        "allows_boolean_with_db_default",
        migrations.AddField(
            model_name="user",
            name="is_active",
            field=_with_static_db_default(
                models.BooleanField(default=True),
            ),
        ),
    ),
    silent(
        "allows_boolean_with_default_and_db_default",
        migrations.AddField(
            model_name="user",
            name="is_active",
            field=_with_static_db_default(models.BooleanField(default=True)),
        ),
    ),
    fires(
        "detects_boolean_without_db_default",
        migrations.AddField(
            model_name="user",
            name="is_active",
            field=models.BooleanField(default=True),
        ),
    ),
    silent(
        "allows_nullable_foreign_key",
        migrations.AddField(
            model_name="article",
            name="author",
            field=models.ForeignKey(
                to="auth.User",
                on_delete=models.SET_NULL,
                null=True,
            ),
        ),
    ),
    fires(
        "detects_uuidfield_with_uuid4_default",
        migrations.AddField(
            model_name="user",
            name="uuid",
            field=models.UUIDField(default=uuid.uuid4),
        ),
    ),
    fires(
        "detects_uuidfield_using_python_callable_for_db_default",
        migrations.AddField(
            model_name="user",
            name="uuid",
            field=_with_python_func_db_default(models.UUIDField(default=True)),
        ),
    ),
    silent(
        "allows_uuidfield_using_db_function_for_db_default",
        migrations.AddField(
            model_name="user",
            name="uuid",
            field=_with_db_function_db_default(models.UUIDField(default=True)),
        ),
        marks=NEEDS_DJANGO_50,
    ),
    fires(
        "detects_field_without_db_default",
        migrations.AddField(
            model_name="user",
            name="count",
            field=models.IntegerField(default=1),
        ),
    ),
    silent(
        "allows_field_with_db_default",
        migrations.AddField(
            model_name="user",
            name="count",
            field=_with_static_db_default(models.IntegerField(default=True)),
        ),
    ),
    fires(
        "detects_field_with_non_static_db_default",
        migrations.AddField(
            model_name="user",
            name="count",
            field=_with_python_func_db_default(models.IntegerField(default=True)),
        ),
    ),
]


@pytest.mark.parametrize("operation,expected,contains,ctx", SM051_CASES)
def test_sm051(operation, expected, contains, ctx):
    """SM051 (NotNullWithoutDbDefaultRule)."""
    assert_case(NotNullWithoutDbDefaultRule, operation, expected, contains, ctx)
