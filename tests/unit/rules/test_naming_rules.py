"""Tests for naming rules."""

import pytest
from django.db import migrations, models

from django_safe_migrations.rules.naming import ReservedKeywordColumnRule
from tests.unit.rules.cases import assert_case, fires, silent

SM019_CASES = [
    fires(
        "detects_reserved_keyword_in_addfield",
        migrations.AddField(
            model_name="article",
            name="order",  # Reserved keyword
            field=models.IntegerField(),
        ),
        "order",
        icontains=("reserved",),
    ),
    fires(
        "detects_user_as_reserved_keyword",
        migrations.AddField(
            model_name="profile",
            name="user",  # Reserved in PostgreSQL
            field=models.ForeignKey(
                to="auth.User",
                on_delete=models.CASCADE,
            ),
        ),
        "user",
    ),
    fires(
        "detects_group_as_reserved_keyword",
        migrations.AddField(
            model_name="membership",
            name="group",
            field=models.ForeignKey(
                to="auth.Group",
                on_delete=models.CASCADE,
            ),
        ),
        "group",
    ),
    fires(
        "detects_select_as_reserved_keyword",
        migrations.AddField(
            model_name="choice",
            name="select",  # SQL keyword
            field=models.BooleanField(default=False),
        ),
        "select",
    ),
    silent(
        "allows_non_reserved_names",
        migrations.AddField(
            model_name="article",
            name="title",  # Not reserved
            field=models.CharField(max_length=255),
        ),
    ),
    fires(
        "case_insensitive_detection",
        migrations.AddField(
            model_name="article",
            name="ORDER",  # Uppercase
            field=models.IntegerField(),
        ),
    ),
    fires(
        "detects_in_createmodel",
        migrations.CreateModel(
            name="Article",
            fields=[
                ("id", models.AutoField(primary_key=True)),
                ("title", models.CharField(max_length=255)),
                ("order", models.IntegerField()),  # Reserved
            ],
        ),
        "order",
    ),
    fires(
        "detects_multiple_reserved_in_createmodel",
        migrations.CreateModel(
            name="BadModel",
            fields=[
                ("id", models.AutoField(primary_key=True)),
                ("user", models.IntegerField()),  # Reserved
                ("order", models.IntegerField()),  # Reserved
                ("title", models.CharField(max_length=255)),  # OK
            ],
        ),
    ),
    fires(
        "detects_table_as_reserved",
        migrations.AddField(
            model_name="item",
            name="table",
            field=models.CharField(max_length=50),
        ),
        "table",
    ),
    # Descriptive variations and common Django field names are not reserved.
    *(
        silent(
            f"allows_{name}",
            migrations.AddField(
                model_name="model", name=name, field=models.CharField(max_length=100)
            ),
        )
        for name in [
            "order_number",
            "user_id",
            "created_by",
            "group_name",
            "type",
            "status",
            "name",
            "date",
            "value",
        ]
    ),
]


@pytest.mark.parametrize("operation,expected,contains,ctx", SM019_CASES)
def test_sm019(operation, expected, contains, ctx):
    """SM019 (ReservedKeywordColumnRule)."""
    assert_case(ReservedKeywordColumnRule, operation, expected, contains, ctx)
