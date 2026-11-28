"""Tests for relation rules (ManyToMany, ForeignKey)."""

import pytest
from django.db import migrations, models

from django_safe_migrations.rules.relations import (
    AddManyToManyRule,
    ForeignKeyWithoutIndexRule,
)
from tests.unit.rules.cases import assert_case, fires, silent

SM023_CASES = [
    fires(
        "detects_manytomany_field",
        migrations.AddField(
            model_name="article",
            name="tags",
            field=models.ManyToManyField(to="tags.Tag"),
        ),
        "tags",
    ),
    silent(
        "ignores_non_manytomany_fields",
        migrations.AddField(
            model_name="article",
            name="author",
            field=models.ForeignKey(
                to="auth.User",
                on_delete=models.CASCADE,
            ),
        ),
    ),
    silent(
        "ignores_regular_charfield",
        migrations.AddField(
            model_name="article",
            name="title",
            field=models.CharField(max_length=255),
        ),
    ),
]


@pytest.mark.parametrize("operation,expected,contains,ctx", SM023_CASES)
def test_sm023(operation, expected, contains, ctx):
    """SM023 (AddManyToManyRule)."""
    assert_case(AddManyToManyRule, operation, expected, contains, ctx)


SM025_CASES = [
    fires(
        "detects_fk_with_db_index_false",
        migrations.AddField(
            model_name="article",
            name="author",
            field=models.ForeignKey(
                to="auth.User",
                on_delete=models.CASCADE,
                db_index=False,
            ),
        ),
        "author",
        icontains=("index",),
    ),
    silent(
        "allows_fk_with_default_index",
        migrations.AddField(
            model_name="article",
            name="author",
            field=models.ForeignKey(
                to="auth.User",
                on_delete=models.CASCADE,
            ),
        ),
    ),
    silent(
        "allows_fk_with_explicit_db_index_true",
        migrations.AddField(
            model_name="article",
            name="author",
            field=models.ForeignKey(
                to="auth.User",
                on_delete=models.CASCADE,
                db_index=True,
            ),
        ),
    ),
    fires(
        "detects_onetoone_with_db_index_false",
        migrations.AddField(
            model_name="profile",
            name="user",
            field=models.OneToOneField(
                to="auth.User",
                on_delete=models.CASCADE,
                db_index=False,
            ),
        ),
    ),
    silent(
        "ignores_non_fk_fields",
        migrations.AddField(
            model_name="article",
            name="title",
            field=models.CharField(max_length=255),
        ),
    ),
]


@pytest.mark.parametrize("operation,expected,contains,ctx", SM025_CASES)
def test_sm025(operation, expected, contains, ctx):
    """SM025 (ForeignKeyWithoutIndexRule)."""
    assert_case(ForeignKeyWithoutIndexRule, operation, expected, contains, ctx)
