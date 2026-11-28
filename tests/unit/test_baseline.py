"""Tests for baseline support."""

from __future__ import annotations

import json

import pytest

from django_safe_migrations.baseline import (
    filter_baselined_issues,
    generate_baseline,
    load_baseline,
)
from django_safe_migrations.rules.base import Issue, Severity


@pytest.fixture
def sample_issues():
    """Create sample issues for baseline tests."""
    return [
        Issue(
            rule_id="SM001",
            severity=Severity.ERROR,
            operation="AddField(user.email)",
            message="Adding NOT NULL field without default",
            app_label="myapp",
            migration_name="0002_add_email",
        ),
        Issue(
            rule_id="SM002",
            severity=Severity.WARNING,
            operation="RemoveField(user.old_field)",
            message="Dropping column",
            app_label="myapp",
            migration_name="0003_remove_old",
        ),
        Issue(
            rule_id="SM010",
            severity=Severity.ERROR,
            operation="AddIndex(user_email_idx)",
            message="Index creation will lock the table",
            app_label="otherapp",
            migration_name="0001_initial",
            operation_index=2,
        ),
    ]


def _entry(rule_id, app_label, migration_name, operation, **extra):
    return {
        "rule_id": rule_id,
        "app_label": app_label,
        "migration_name": migration_name,
        "operation": operation,
        **extra,
    }


def test_generate_baseline_writes_v2_file(tmp_path, sample_issues):
    path = tmp_path / "baseline.json"

    assert generate_baseline(sample_issues, str(path)) == 3
    assert json.loads(path.read_text(encoding="utf-8")) == {
        "version": 2,
        "count": 3,
        "issues": [
            _entry(
                "SM001",
                "myapp",
                "0002_add_email",
                "AddField(user.email)",
                operation_index=None,
            ),
            _entry(
                "SM002",
                "myapp",
                "0003_remove_old",
                "RemoveField(user.old_field)",
                operation_index=None,
            ),
            _entry(
                "SM010",
                "otherapp",
                "0001_initial",
                "AddIndex(user_email_idx)",
                operation_index=2,
            ),
        ],
    }


def test_generate_baseline_with_no_issues(tmp_path):
    path = tmp_path / "baseline.json"
    assert generate_baseline([], str(path)) == 0
    data = json.loads(path.read_text(encoding="utf-8"))
    assert (data["count"], data["issues"]) == (0, [])


@pytest.mark.parametrize(
    "content,expected",
    [
        pytest.param(
            {"version": 1, "count": 1, "issues": [_entry("SM001", "a", "0001", "Op")]},
            [_entry("SM001", "a", "0001", "Op")],
            id="v1",
        ),
        pytest.param(
            {"version": 999, "issues": [_entry("SM001", "a", "0001", "Op")]},
            [_entry("SM001", "a", "0001", "Op")],
            id="unknown_version_still_loads",
        ),
        pytest.param({"version": 1, "count": 0}, [], id="missing_issues_key"),
    ],
)
def test_load_baseline(tmp_path, content, expected):
    path = tmp_path / "baseline.json"
    path.write_text(json.dumps(content), encoding="utf-8")
    assert load_baseline(str(path)) == expected


def test_load_baseline_errors(tmp_path):
    with pytest.raises(FileNotFoundError):
        load_baseline(str(tmp_path / "nonexistent.json"))

    bad = tmp_path / "bad.json"
    bad.write_text("not json", encoding="utf-8")
    with pytest.raises(json.JSONDecodeError):
        load_baseline(str(bad))


@pytest.mark.parametrize(
    "baseline,kept",
    [
        pytest.param([], ["SM001", "SM002", "SM010"], id="empty_baseline"),
        pytest.param(
            [_entry("SM001", "myapp", "0002_add_email", "AddField(user.email)")],
            ["SM002", "SM010"],
            id="filters_matching",
        ),
        pytest.param(
            [
                _entry("SM001", "myapp", "0002_add_email", "AddField(user.email)"),
                _entry("SM010", "otherapp", "0001_initial", "AddIndex(user_email_idx)"),
            ],
            ["SM002"],
            id="filters_several",
        ),
        pytest.param(
            [_entry("SM999", "noapp", "0099_fake", "FakeOp")],
            ["SM001", "SM002", "SM010"],
            id="keeps_non_matching",
        ),
        pytest.param(
            # Same rule, app and operation, different migration.
            [_entry("SM001", "myapp", "DIFFERENT", "AddField(user.email)")],
            ["SM001", "SM002", "SM010"],
            id="match_needs_all_four_fields",
        ),
    ],
)
def test_filter_baselined_issues(sample_issues, baseline, kept):
    assert [i.rule_id for i in filter_baselined_issues(sample_issues, baseline)] == kept


def test_filter_with_no_issues():
    assert filter_baselined_issues([], [_entry("SM001", "a", "0001", "Op")]) == []


def test_generate_load_filter_roundtrip(tmp_path, sample_issues):
    """A generated baseline hides every issue it recorded, and only those."""
    path = str(tmp_path / "baseline.json")
    generate_baseline(sample_issues, path)

    new_issue = Issue(
        rule_id="SM005",
        severity=Severity.ERROR,
        operation="RenameField(user.name)",
        message="New issue not in baseline",
        app_label="newapp",
        migration_name="0001_new",
    )
    filtered = filter_baselined_issues(sample_issues + [new_issue], load_baseline(path))
    assert filtered == [new_issue]


def _two_run_sql_issues():
    """Two issues sharing rule/app/migration/operation but distinct index."""
    common = dict(
        rule_id="SM007",
        severity=Severity.WARNING,
        operation="RunSQL",
        app_label="myapp",
        migration_name="0005_two_run_sql",
    )
    return [
        Issue(message="first", operation_index=0, **common),
        Issue(message="second", operation_index=1, **common),
    ]


@pytest.mark.parametrize(
    "extra,kept_indexes",
    [
        # A v2 entry (with operation_index) hides only that operation.
        pytest.param({"operation_index": 0}, [1], id="precise_index"),
        # A legacy v1 entry (no index) hides every same-named operation.
        pytest.param({}, [], id="legacy_entry_without_index"),
    ],
)
def test_filter_by_operation_index(extra, kept_indexes):
    baseline = [_entry("SM007", "myapp", "0005_two_run_sql", "RunSQL", **extra)]
    filtered = filter_baselined_issues(_two_run_sql_issues(), baseline)
    assert [i.operation_index for i in filtered] == kept_indexes


def test_generated_baseline_hides_both_same_named_operations(tmp_path):
    issues = _two_run_sql_issues()
    path = str(tmp_path / "baseline.json")
    generate_baseline(issues, path)
    assert filter_baselined_issues(issues, load_baseline(path)) == []
