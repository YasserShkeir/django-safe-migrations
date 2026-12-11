"""Tests for AlterField rules."""

import pytest
from django.db import migrations, models

from django_safe_migrations.rules.alter_field import (
    AddForeignKeyValidatesRule,
    AlterColumnTypeRule,
    AlterCompositePrimaryKeyRule,
    AlterFieldNullFalseRule,
    AlterFieldUniqueRule,
    AlterVarcharLengthRule,
    DropNotNullRule,
    RenameColumnRule,
    RenameModelRule,
)
from tests.unit.rules.cases import assert_case, fires, silent


def _alter_price(**kwargs) -> migrations.AlterField:
    return migrations.AlterField(
        model_name="product", name="price", field=models.DecimalField(**kwargs)
    )


def _alter_owner(**kwargs) -> migrations.AlterField:
    return migrations.AlterField(
        model_name="product",
        name="owner",
        field=models.ForeignKey(
            "auth.User", on_delete=models.CASCADE, null=True, **kwargs
        ),
    )


SM004_CASES = [
    fires(
        "detects_alter_field",
        migrations.AlterField(
            model_name="user",
            name="status",
            field=models.IntegerField(),
        ),
        "status",
        icontains=("user",),
    ),
    silent(
        "skips_alterfield_adding_null_true",
        migrations.AlterField(
            model_name="user",
            name="email",
            field=models.CharField(max_length=255, null=True),
        ),
    ),
    silent(
        "skips_alterfield_on_textfield",
        migrations.AlterField(
            model_name="user",
            name="bio",
            field=models.TextField(),
        ),
    ),
    silent(
        "skips_alterfield_on_booleanfield",
        migrations.AlterField(
            model_name="user",
            name="is_active",
            field=models.BooleanField(default=True),
        ),
    ),
    fires(
        "detects_charfield_without_null_true",
        migrations.AlterField(
            model_name="user",
            name="username",
            field=models.CharField(max_length=100),
        ),
    ),
    fires(
        "detects_integerfield_alteration",
        migrations.AlterField(
            model_name="order",
            name="quantity",
            field=models.IntegerField(),
        ),
    ),
    silent(
        "skips_integerfield_with_null_true",
        migrations.AlterField(
            model_name="order",
            name="quantity",
            field=models.IntegerField(null=True),
        ),
    ),
    silent(
        "safe_when_only_null_changed",
        migrations.AlterField(
            model_name="user",
            name="email",
            field=models.CharField(max_length=255, null=True),
        ),
        old_field=models.CharField(max_length=255),
    ),
    silent(
        "safe_when_only_default_changed",
        migrations.AlterField(
            model_name="user",
            name="status",
            field=models.CharField(max_length=100, default="new"),
        ),
        old_field=models.CharField(max_length=100),
    ),
    silent(
        "safe_when_only_metadata_changed",
        migrations.AlterField(
            model_name="user",
            name="name",
            field=models.CharField(max_length=100, help_text="new"),
        ),
        old_field=models.CharField(max_length=100, help_text="old"),
    ),
    fires(
        "unsafe_when_type_changed",
        migrations.AlterField(
            model_name="user", name="code", field=models.IntegerField()
        ),
        old_field=models.CharField(max_length=100),
    ),
    fires(
        "unsafe_when_max_length_decreased",
        migrations.AlterField(
            model_name="user", name="email", field=models.CharField(max_length=50)
        ),
        old_field=models.CharField(max_length=255),
    ),
    silent(
        "safe_when_max_length_increased",
        migrations.AlterField(
            model_name="user", name="name", field=models.CharField(max_length=255)
        ),
        old_field=models.CharField(max_length=50),
    ),
    fires(
        "unsafe_when_db_collation_changed",
        migrations.AlterField(
            model_name="user",
            name="name",
            field=models.CharField(max_length=100, db_collation="en-x-icu"),
        ),
        old_field=models.CharField(max_length=100),
    ),
    fires(
        "unsafe_when_db_index_added",
        migrations.AlterField(
            model_name="user",
            name="name",
            field=models.CharField(max_length=100, db_index=True),
        ),
        old_field=models.CharField(max_length=100),
    ),
    silent(
        "charfield_to_textfield_safe_on_postgres",
        migrations.AlterField(model_name="user", name="bio", field=models.TextField()),
        old_field=models.CharField(max_length=200),
        vendor="postgresql",
    ),
    fires(
        "charfield_to_textfield_flagged_off_postgres",
        migrations.AlterField(model_name="user", name="bio", field=models.TextField()),
        old_field=models.CharField(max_length=200),
        vendor="mysql",
    ),
    fires(
        "unsafe_type_change_still_flagged",
        migrations.AlterField(
            model_name="user", name="code", field=models.IntegerField()
        ),
        old_field=models.CharField(max_length=50),
        vendor="postgresql",
    ),
    # Regressions: same-class changes that rewrite or validate the table were
    # treated as safe.
    fires(
        "decimal_scale_change_flagged",
        _alter_price(max_digits=10, decimal_places=4),
        "price",
        old_field=models.DecimalField(max_digits=10, decimal_places=2),
        vendor="postgresql",
    ),
    fires(
        "decimal_precision_decrease_flagged",
        _alter_price(max_digits=8, decimal_places=2),
        old_field=models.DecimalField(max_digits=10, decimal_places=2),
        vendor="mysql",
    ),
    silent(
        "decimal_precision_increase_safe",
        _alter_price(max_digits=12, decimal_places=2),
        old_field=models.DecimalField(max_digits=10, decimal_places=2),
        vendor="postgresql",
    ),
    fires(
        "enabling_fk_db_constraint_flagged",
        _alter_owner(db_constraint=True),
        "FOREIGN KEY",
        "validates every existing row",
        old_field=models.ForeignKey(
            "auth.User", on_delete=models.CASCADE, null=True, db_constraint=False
        ),
        vendor="postgresql",
    ),
    silent(
        "disabling_fk_db_constraint_safe",
        _alter_owner(db_constraint=False),
        old_field=models.ForeignKey("auth.User", on_delete=models.CASCADE, null=True),
        vendor="postgresql",
    ),
]


@pytest.mark.parametrize("operation,expected,contains,ctx", SM004_CASES)
def test_sm004(operation, expected, contains, ctx):
    """SM004 (AlterColumnTypeRule)."""
    assert_case(AlterColumnTypeRule, operation, expected, contains, ctx)


SM013_CASES = [
    silent(
        "safe_when_max_length_increased",
        migrations.AlterField(
            model_name="user", name="name", field=models.CharField(max_length=255)
        ),
        old_field=models.CharField(max_length=50),
    ),
    fires(
        "unsafe_when_max_length_decreased",
        migrations.AlterField(
            model_name="user", name="name", field=models.CharField(max_length=50)
        ),
        "255",
        "50",
        old_field=models.CharField(max_length=255),
    ),
    silent(
        "safe_when_max_length_unchanged",
        migrations.AlterField(
            model_name="user", name="name", field=models.CharField(max_length=100)
        ),
        old_field=models.CharField(max_length=100),
    ),
    silent(
        "skips_when_old_field_is_not_charfield",
        migrations.AlterField(
            model_name="user", name="code", field=models.CharField(max_length=50)
        ),
        old_field=models.IntegerField(),
    ),
    fires(
        "detects_charfield_alter",
        migrations.AlterField(
            model_name="user",
            name="username",
            field=models.CharField(max_length=50),
        ),
        "username",
    ),
    silent(
        "ignores_non_charfield",
        migrations.AlterField(
            model_name="user",
            name="bio",
            field=models.TextField(),
        ),
    ),
    silent(
        "ignores_addfield",
        migrations.AddField(
            model_name="user",
            name="nickname",
            field=models.CharField(max_length=100),
        ),
    ),
]


@pytest.mark.parametrize("operation,expected,contains,ctx", SM013_CASES)
def test_sm013(operation, expected, contains, ctx):
    """SM013 (AlterVarcharLengthRule)."""
    assert_case(AlterVarcharLengthRule, operation, expected, contains, ctx)


SM020_CASES = [
    fires(
        "warns_when_changing_nullable_to_not_null",
        migrations.AlterField(
            model_name="user",
            name="email",
            field=models.CharField(max_length=255, null=False),
        ),
        old_field=models.CharField(max_length=255, null=True),
    ),
    silent(
        "skips_when_field_was_already_not_null",
        migrations.AlterField(
            model_name="user",
            name="email",
            field=models.CharField(max_length=255, default="x"),
        ),
        old_field=models.CharField(max_length=255),
    ),
    fires(
        "detects_alterfield_null_false",
        migrations.AlterField(
            model_name="user",
            name="email",
            field=models.CharField(max_length=255, null=False),
        ),
        "email",
    ),
    fires(
        "detects_alterfield_implicit_null_false",
        migrations.AlterField(
            model_name="user",
            name="status",
            field=models.CharField(max_length=50),
        ),
    ),
    silent(
        "allows_alterfield_null_true",
        migrations.AlterField(
            model_name="user",
            name="nickname",
            field=models.CharField(max_length=255, null=True),
        ),
    ),
]


@pytest.mark.parametrize("operation,expected,contains,ctx", SM020_CASES)
def test_sm020(operation, expected, contains, ctx):
    """SM020 (AlterFieldNullFalseRule)."""
    assert_case(AlterFieldNullFalseRule, operation, expected, contains, ctx)


SM021_CASES = [
    fires(
        "warns_when_adding_unique",
        migrations.AlterField(
            model_name="user",
            name="email",
            field=models.CharField(max_length=255, unique=True),
        ),
        old_field=models.CharField(max_length=255),
        vendor="postgresql",
    ),
    silent(
        "skips_when_already_unique",
        migrations.AlterField(
            model_name="user",
            name="email",
            field=models.CharField(max_length=255, unique=True),
        ),
        old_field=models.CharField(max_length=255, unique=True),
        vendor="postgresql",
    ),
    fires(
        "detects_alterfield_unique_true",
        migrations.AlterField(
            model_name="user",
            name="email",
            field=models.CharField(max_length=255, unique=True),
        ),
        "email",
        vendor="postgresql",
        icontains=("unique",),
    ),
    silent(
        "allows_alterfield_without_unique",
        migrations.AlterField(
            model_name="user",
            name="email",
            field=models.CharField(max_length=255),
        ),
        vendor="postgresql",
    ),
]


@pytest.mark.parametrize("operation,expected,contains,ctx", SM021_CASES)
def test_sm021(operation, expected, contains, ctx):
    """SM021 (AlterFieldUniqueRule)."""
    assert_case(AlterFieldUniqueRule, operation, expected, contains, ctx)


SM005_CASES = [
    fires(
        "detects_foreign_key_with_constraint",
        migrations.AddField(
            model_name="article",
            name="author",
            field=models.ForeignKey(
                to="auth.User",
                on_delete=models.CASCADE,
            ),
        ),
        "author",
    ),
    silent(
        "allows_foreign_key_without_constraint",
        migrations.AddField(
            model_name="article",
            name="author",
            field=models.ForeignKey(
                to="auth.User",
                on_delete=models.CASCADE,
                db_constraint=False,
            ),
        ),
    ),
    silent(
        "ignores_non_foreign_key_fields",
        migrations.AddField(
            model_name="user",
            name="email",
            field=models.CharField(max_length=255),
        ),
    ),
]


@pytest.mark.parametrize("operation,expected,contains,ctx", SM005_CASES)
def test_sm005(operation, expected, contains, ctx):
    """SM005 (AddForeignKeyValidatesRule)."""
    assert_case(AddForeignKeyValidatesRule, operation, expected, contains, ctx)


SM006_CASES = [
    fires(
        "detects_rename_field",
        migrations.RenameField(
            model_name="user",
            old_name="username",
            new_name="login",
        ),
        "username",
        "login",
    ),
]


@pytest.mark.parametrize("operation,expected,contains,ctx", SM006_CASES)
def test_sm006(operation, expected, contains, ctx):
    """SM006 (RenameColumnRule)."""
    assert_case(RenameColumnRule, operation, expected, contains, ctx)


SM014_CASES = [
    fires(
        "detects_rename_model",
        migrations.RenameModel(
            old_name="OldUser",
            new_name="NewUser",
        ),
        "OldUser",
        "NewUser",
        icontains=("foreign key",),
    ),
    silent(
        "ignores_rename_field",
        migrations.RenameField(
            model_name="user",
            old_name="username",
            new_name="login",
        ),
    ),
]


@pytest.mark.parametrize("operation,expected,contains,ctx", SM014_CASES)
def test_sm014(operation, expected, contains, ctx):
    """SM014 (RenameModelRule)."""
    assert_case(RenameModelRule, operation, expected, contains, ctx)


SM029_CASES = [
    fires(
        "detects_dropping_not_null_with_old_field",
        migrations.AlterField(
            model_name="user",
            name="email",
            field=models.CharField(max_length=255, null=True),
        ),
        "email",
        "user",
        "NULL",
        old_field=models.CharField(max_length=255),
    ),
    silent(
        "skips_when_field_was_already_nullable",
        migrations.AlterField(
            model_name="user",
            name="email",
            field=models.CharField(max_length=255, null=True),
        ),
        old_field=models.CharField(max_length=255, null=True),
    ),
    silent(
        "skips_when_new_field_is_not_null",
        migrations.AlterField(
            model_name="user", name="email", field=models.CharField(max_length=255)
        ),
        old_field=models.CharField(max_length=255),
    ),
    silent(
        "returns_none_without_old_field",
        migrations.AlterField(
            model_name="user",
            name="email",
            field=models.CharField(max_length=255, null=True),
        ),
    ),
    fires(
        "detects_integerfield_drop_not_null",
        migrations.AlterField(
            model_name="order", name="quantity", field=models.IntegerField(null=True)
        ),
        "quantity",
        old_field=models.IntegerField(),
    ),
]


@pytest.mark.parametrize("operation,expected,contains,ctx", SM029_CASES)
def test_sm029(operation, expected, contains, ctx):
    """SM029 (DropNotNullRule)."""
    assert_case(DropNotNullRule, operation, expected, contains, ctx)


class CompositePrimaryKey:
    """Stand-in: SM042 matches the class name, on any Django version."""


SM042_CASES = [
    fires(
        "flags_alter_to_composite_pk",
        migrations.AlterField(
            model_name="order", name="pk", field=CompositePrimaryKey()
        ),
    ),
    silent(
        "ignores_normal_alter_field",
        migrations.AlterField(
            model_name="order", name="total", field=models.IntegerField()
        ),
    ),
]


@pytest.mark.parametrize("operation,expected,contains,ctx", SM042_CASES)
def test_sm042(operation, expected, contains, ctx):
    """SM042 (AlterCompositePrimaryKeyRule)."""
    assert_case(AlterCompositePrimaryKeyRule, operation, expected, contains, ctx)
