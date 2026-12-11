"""Tests for reverse-migration safety checks (django_safe_migrations.reverse)."""

from __future__ import annotations

import pytest
from django.db import migrations, models

from django_safe_migrations.reverse import (
    _check_operation_reverse,
    analyze_reverse_safety,
)
from django_safe_migrations.rules.base import Severity


class _FakeMigration:
    """Minimal stand-in exposing only ``operations``."""

    def __init__(self, operations):
        self.operations = operations


@pytest.mark.parametrize(
    "operation,rule_id,severity,named",
    [
        # AddField reverses to a destructive DROP COLUMN.
        (
            migrations.AddField("Order", "total", models.IntegerField(default=0)),
            "RV001",
            Severity.WARNING,
            ("Order", "total"),
        ),
        # CreateModel reverses to DROP TABLE.
        (
            migrations.CreateModel(
                "Invoice", fields=[("id", models.AutoField(primary_key=True))]
            ),
            "RV002",
            Severity.WARNING,
            ("Invoice",),
        ),
        # AddIndex reverses to DROP INDEX (a brief lock).
        (
            migrations.AddIndex(
                "Order", models.Index(fields=["total"], name="order_total_idx")
            ),
            "RV003",
            Severity.INFO,
            ("order_total_idx",),
        ),
        (
            migrations.AddConstraint(
                "Order",
                models.UniqueConstraint(fields=["total"], name="order_total_uniq"),
            ),
            "RV004",
            Severity.INFO,
            ("order_total_uniq",),
        ),
        # The RemoveField / AlterField reverses need lost state: out of scope.
        (migrations.RemoveField("Order", "total"), None, None, ()),
        (
            migrations.AlterField("Order", "total", models.BigIntegerField()),
            None,
            None,
            (),
        ),
    ],
    ids=[
        "add_field",
        "create_model",
        "add_index",
        "add_constraint",
        "remove_field",
        "alter_field",
    ],
)
def test_check_operation_reverse(operation, rule_id, severity, named):
    issue = _check_operation_reverse(operation)
    if rule_id is None:
        assert issue is None
        return
    assert (issue.rule_id, issue.severity) == (rule_id, severity)
    for name in named:
        assert name in issue.message


class TestAnalyzeReverseSafety:
    """The migration-level reverse pass."""

    def test_collects_and_enriches(self):
        """Issues are collected and enriched with location metadata."""
        mig = _FakeMigration(
            [
                migrations.AddField("Order", "total", models.IntegerField(default=0)),
                migrations.RemoveField("Order", "old"),  # skipped
                migrations.CreateModel(
                    "Invoice", fields=[("id", models.AutoField(primary_key=True))]
                ),
            ]
        )
        issues = analyze_reverse_safety(
            mig,
            app_label="shop",
            migration_name="0005_things",
            file_path="/x/0005_things.py",
        )

        assert [i.rule_id for i in issues] == ["RV001", "RV002"]
        for issue in issues:
            assert issue.app_label == "shop"
            assert issue.migration_name == "0005_things"
            assert issue.file_path == "/x/0005_things.py"
        # operation_index points at the forward op (CreateModel is index 2).
        assert issues[1].operation_index == 2

    def test_no_operations_no_issues(self):
        """A migration with no reversible-danger ops yields nothing."""
        mig = _FakeMigration([migrations.RemoveField("Order", "total")])
        assert analyze_reverse_safety(mig) == []


class TestAnalyzerIntegration:
    """The analyzer only emits RV issues when check_reverse is enabled."""

    def test_check_reverse_off_by_default(self):
        """Without the flag, no RV issues are produced for testapp."""
        from django_safe_migrations.analyzer import MigrationAnalyzer

        issues = MigrationAnalyzer().analyze_app("testapp")
        assert not any(i.rule_id.startswith("RV") for i in issues)

    def test_check_reverse_emits_rv_issues(self):
        """With the flag, testapp's additive migrations surface RV issues."""
        from django_safe_migrations.analyzer import MigrationAnalyzer

        issues = MigrationAnalyzer(check_reverse=True).analyze_app("testapp")
        assert any(i.rule_id.startswith("RV") for i in issues)

    def test_rv_issues_point_at_the_operation_line(self):
        """Regression: RV issues had no line, so GitLab showed line 1."""
        from django.db.migrations.loader import MigrationLoader

        from django_safe_migrations.analyzer import MigrationAnalyzer
        from django_safe_migrations.utils import get_operation_line_number

        loader = MigrationLoader(None, ignore_no_migrations=True)
        issues = MigrationAnalyzer(check_reverse=True).analyze_app(
            "testapp", loader=loader
        )
        rv = [i for i in issues if i.rule_id.startswith("RV")]
        for issue in rv:
            migration = loader.disk_migrations[("testapp", issue.migration_name)]
            assert issue.line_number == get_operation_line_number(
                migration, issue.operation_index
            )
        # Not all of them: an operations list built by an expression (0012,
        # once psycopg is installed) has no line the parser can find.
        assert any(issue.line_number is not None for issue in rv)


def _rv_ids(config):
    """RV rule IDs reported for testapp under ``SAFE_MIGRATIONS=config``."""
    from django.test import override_settings

    from django_safe_migrations.analyzer import MigrationAnalyzer

    with override_settings(SAFE_MIGRATIONS=config):
        issues = MigrationAnalyzer(check_reverse=True).analyze_app("testapp")
    return {i.rule_id for i in issues if i.rule_id.startswith("RV")}


@pytest.mark.parametrize(
    "config,absent",
    [
        pytest.param({"DISABLED_RULES": ["RV001"]}, "RV001", id="global"),
        pytest.param(
            {"APP_RULES": {"testapp": {"DISABLED_RULES": ["RV002"]}}},
            "RV002",
            id="per_app",
        ),
    ],
)
def test_disabled_rules_turn_off_reverse_rules(config, absent):
    """Regression: DISABLED_RULES=['RV001'] still reported every RV001."""
    everything = _rv_ids({})
    assert absent in everything
    assert _rv_ids(config) == everything - {absent}


def test_enabled_rules_covers_reverse_rules():
    """ENABLED_RULES is a full allowlist: unlisted RV rules do not run."""
    everything = _rv_ids({})
    assert "RV001" in everything
    assert _rv_ids({"ENABLED_RULES": ["SM001"]}) == set()
    assert _rv_ids({"ENABLED_RULES": ["RV001"]}) == {"RV001"}


def test_categories_do_not_switch_off_reverse_rules():
    """RV rules belong to no category; ENABLED_CATEGORIES leaves them on."""
    assert _rv_ids({"ENABLED_CATEGORIES": ["postgresql"]}) == _rv_ids({})
