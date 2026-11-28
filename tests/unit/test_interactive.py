"""Tests for interactive mode."""

from __future__ import annotations

from unittest.mock import patch

import pytest

from django_safe_migrations.interactive import review_issues_interactively
from django_safe_migrations.rules.base import Issue, Severity


@pytest.fixture
def sample_issues():
    """Create sample issues for interactive review tests."""
    return [
        Issue(
            rule_id="SM001",
            severity=Severity.ERROR,
            operation="AddField(user.email)",
            message="Adding NOT NULL field without default",
            suggestion="Use nullable field first, then backfill",
            file_path="myapp/migrations/0002_add_email.py",
            line_number=15,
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
            file_path="myapp/migrations/0004_add_index.py",
            line_number=10,
            app_label="otherapp",
            migration_name="0001_initial",
        ),
    ]


def test_no_issues_no_prompt():
    with patch("builtins.input", side_effect=AssertionError("prompted")):
        assert review_issues_interactively([]) == []


# (keystrokes, kept rule ids, text expected on stderr). An exception in the
# keystrokes is raised by input().
REVIEWS = [
    pytest.param(["k", "k", "k"], ["SM001", "SM002", "SM010"], None, id="keep_all"),
    pytest.param(["s", "s", "s"], [], None, id="skip_all"),
    # Skipping an issue that has a location prints the ignore-comment tip.
    pytest.param(["k", "s", "k"], ["SM001", "SM010"], None, id="keep_some"),
    pytest.param(
        ["s", "k", "k"], ["SM002", "SM010"], "ignore SM001", id="skip_shows_tip"
    ),
    # Quit keeps the current and remaining issues.
    pytest.param(["s", "q"], ["SM002", "SM010"], None, id="quit"),
    pytest.param(
        ["f", "k", "k", "k"],
        ["SM001", "SM002", "SM010"],
        "Use nullable field first",
        id="fix_suggestion_then_keep",
    ),
    pytest.param(
        ["k", "f", "k", "k"],
        ["SM001", "SM002", "SM010"],
        "No suggestion available",
        id="fix_without_suggestion",
    ),
    pytest.param(
        ["x", "k", "k", "k"],
        ["SM001", "SM002", "SM010"],
        "Invalid choice",
        id="invalid_choice_reprompts",
    ),
    pytest.param(
        ["k", EOFError], ["SM001", "SM002", "SM010"], "Keeping remaining", id="eof"
    ),
    pytest.param(
        ["s", KeyboardInterrupt], ["SM002", "SM010"], "Keeping remaining", id="ctrl_c"
    ),
    pytest.param(["K", "S", "K"], ["SM001", "SM010"], None, id="case_insensitive"),
    pytest.param(["  k  ", " s ", " k "], ["SM001", "SM010"], None, id="whitespace"),
]


@pytest.mark.parametrize("keys,kept,stderr_text", REVIEWS)
def test_review(sample_issues, capsys, keys, kept, stderr_text):
    with patch("builtins.input", side_effect=keys):
        result = review_issues_interactively(sample_issues)
    assert [i.rule_id for i in result] == kept
    if stderr_text:
        assert stderr_text in capsys.readouterr().err
