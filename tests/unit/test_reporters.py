"""Tests for the console, JSON, GitHub, GitHub PR and GitLab reporters."""

import hashlib
import json
from io import StringIO
from pathlib import Path

import pytest

from django_safe_migrations.reporters import get_reporter
from django_safe_migrations.reporters.console import ConsoleReporter
from django_safe_migrations.reporters.github import GitHubReporter
from django_safe_migrations.reporters.github_pr import GitHubPRReporter
from django_safe_migrations.reporters.gitlab import GitLabReporter
from django_safe_migrations.reporters.json_reporter import JsonReporter
from django_safe_migrations.reporters.sarif import SarifReporter
from django_safe_migrations.rules.base import Issue, Severity

REPO_ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture
def sample_issues():
    """Create sample issues for testing reporters."""
    return [
        Issue(
            rule_id="SM001",
            severity=Severity.ERROR,
            operation="AddField(user.email)",
            message="Adding NOT NULL field 'email' without default",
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
            message="Dropping column 'old_field' - ensure code is updated",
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
        ),
    ]


def _issue(**kwargs):
    defaults = dict(rule_id="SM001", severity=Severity.ERROR, operation="op")
    defaults.update(kwargs)
    defaults.setdefault("message", "msg")
    return Issue(**defaults)


# --- console -----------------------------------------------------------------


def test_console_reports_issues_and_summary(sample_issues):
    output = ConsoleReporter(stream=StringIO(), use_color=False).report(sample_issues)
    for text in ("SM001", "SM002", "SM010", "ERROR", "WARNING"):
        assert text in output
    assert "2 error(s)" in output
    assert "1 warning(s)" in output


@pytest.mark.parametrize("show", [True, False])
def test_console_suggestions_toggle(sample_issues, show):
    reporter = ConsoleReporter(
        stream=StringIO(), use_color=False, show_suggestions=show
    )
    output = reporter.report(sample_issues)
    assert ("Suggestion" in output) is show
    assert ("backfill" in output) is show


@pytest.mark.parametrize(
    "use_unicode,with_issues,expected",
    [
        (True, True, ["\u2716", "\u2500"]),  # ✖ and ─
        (False, True, ["X ERROR", "! WARNING", "---", "* Suggestion:"]),
        (True, False, ["\u2713 No migration issues found"]),  # ✓
        (False, False, ["* No migration issues found"]),
    ],
)
def test_console_symbols(sample_issues, use_unicode, with_issues, expected):
    reporter = ConsoleReporter(
        stream=StringIO(), use_color=False, use_unicode=use_unicode
    )
    output = reporter.report(sample_issues if with_issues else [])
    for text in expected:
        assert text in output


# --- JSON --------------------------------------------------------------------


def test_json_report(sample_issues):
    data = json.loads(JsonReporter(stream=StringIO()).report(sample_issues))
    assert data == {
        "total": 3,
        "issues": [issue.to_dict() for issue in sample_issues],
        "summary": {
            "errors": 2,
            "warnings": 1,
            "info": 0,
            "by_rule": {"SM001": 1, "SM002": 1, "SM010": 1},
            "by_app": {"myapp": 2, "unknown": 1},
        },
    }


def test_json_report_empty_and_pretty(sample_issues):
    assert json.loads(JsonReporter(stream=StringIO()).report([]))["total"] == 0
    pretty = JsonReporter(stream=StringIO(), pretty=True).report(sample_issues)
    assert "\n  " in pretty


# --- GitHub annotations ------------------------------------------------------


def test_github_annotations(sample_issues):
    output = GitHubReporter(stream=StringIO()).report(sample_issues)
    lines = output.splitlines()
    assert lines[0] == "::group::Migration Safety Check (3 issues)"
    assert lines[1] == (
        "::error file=myapp/migrations/0002_add_email.py,line=15,"
        "title=[SM001] AddField(user.email)::Adding NOT NULL field 'email' "
        "without default"
    )
    assert lines[2].startswith("::warning title=[SM002] ")
    assert "::endgroup::" in lines
    assert lines[-1] == "::error::Migration check failed: 2 error(s), 1 warning(s)"


def test_github_no_issues_notice():
    output = GitHubReporter(stream=StringIO()).report([])
    assert output == "::notice::No migration issues found!"


def test_github_paths_are_repository_relative():
    absolute = str(REPO_ROOT / "myapp" / "migrations" / "0001_initial.py")
    output = GitHubReporter(stream=StringIO()).report([_issue(file_path=absolute)])
    assert "file=myapp/migrations/0001_initial.py," in output
    assert str(REPO_ROOT) not in output


@pytest.mark.parametrize(
    "issue,expected,unexpected",
    [
        pytest.param(
            _issue(severity=Severity.WARNING, message="SQL contains %s placeholder"),
            ["%25s"],
            [],
            id="percent_in_message",
        ),
        pytest.param(
            _issue(severity=Severity.WARNING, message="Line one\nLine two"),
            ["%0A"],
            [],
            id="newline_in_message",
        ),
        pytest.param(
            _issue(rule_id="SM024", operation="RunSQL(100% done)"),
            ["title=[SM024] RunSQL(100%25 done)"],
            [],
            id="percent_in_title",
        ),
        pytest.param(
            _issue(operation=None),
            ["title=[SM001]::"],
            ["None"],
            id="none_operation",
        ),
        pytest.param(
            # The message keeps ':' and ','; only property values escape them.
            _issue(message="reserved names: 'user', 'order'"),
            ["::reserved names: 'user', 'order'"],
            [],
            id="message_not_over_escaped",
        ),
    ],
)
def test_github_escaping(issue, expected, unexpected):
    output = GitHubReporter(stream=StringIO()).report([issue])
    line = next(line for line in output.splitlines() if "title=" in line)
    for text in expected:
        assert text in line
    for text in unexpected:
        assert text not in line


def test_github_escapes_comma_and_colon_in_property_values():
    """A comma would split the parameters; a drive colon would end them."""
    issue = _issue(
        operation="RunSQL(a,b)",
        file_path="C:/proj/a,b/migrations/0001.py",
        line_number=5,
    )
    output = GitHubReporter(stream=StringIO()).report([issue])
    line = next(line for line in output.splitlines() if line.startswith("::error"))
    props = line.split("::")[1]
    assert "a,b" not in props
    assert "C:/proj" not in props
    assert "%2C" in props and "%3A" in props
    assert "file=" in props and "line=5" in props and "title=" in props


# --- GitHub PR comment -------------------------------------------------------


def test_github_pr_comment(sample_issues):
    output = GitHubPRReporter(stream=StringIO()).report(sample_issues)
    assert "## Django Safe Migrations" in output
    assert "2 errors" in output and "1 warning" in output
    assert "### `myapp/migrations/0002_add_email.py`" in output
    assert "### `(unknown migration)`" in output
    assert "| Severity | Rule | Line | Message |" in output
    assert "| ERROR | SM001 | 15 |" in output


def test_github_pr_paths_are_repository_relative():
    absolute = str(REPO_ROOT / "app" / "migrations" / "0001_x.py")
    output = GitHubPRReporter(stream=StringIO()).report([_issue(file_path=absolute)])
    assert "### `app/migrations/0001_x.py`" in output


def test_github_pr_escapes_pipe_and_reports_no_issues():
    issue = _issue(message="DROP DATABASE foo | bar", file_path="a/m/0001.py")
    assert "foo \\| bar" in GitHubPRReporter(stream=StringIO()).report([issue])
    empty = GitHubPRReporter(stream=StringIO()).report([])
    assert "No migration safety issues found" in empty


# --- GitLab Code Quality -----------------------------------------------------


def test_gitlab_entry(sample_issues):
    data = json.loads(GitLabReporter(stream=StringIO()).report(sample_issues))
    fingerprint = hashlib.md5(  # noqa: S324
        b"SM001:myapp:0002_add_email:AddField(user.email):15:"
        b"Adding NOT NULL field 'email' without default"
    ).hexdigest()
    assert len(data) == 3
    assert data[0] == {
        "type": "issue",
        "check_name": "SM001",
        "description": "Adding NOT NULL field 'email' without default",
        "categories": ["Migration Safety"],
        "severity": "critical",
        "fingerprint": fingerprint,
        "location": {
            "path": "myapp/migrations/0002_add_email.py",
            "lines": {"begin": 15},
        },
    }
    # No file or line: placeholders GitLab accepts.
    assert data[1]["location"] == {"path": "unknown", "lines": {"begin": 1}}
    assert json.loads(GitLabReporter(stream=StringIO()).report([])) == []


@pytest.mark.parametrize(
    "severity,expected",
    [
        (Severity.ERROR, "critical"),
        (Severity.WARNING, "major"),
        (Severity.INFO, "minor"),
    ],
)
def test_gitlab_severity(severity, expected):
    data = json.loads(
        GitLabReporter(stream=StringIO()).report([_issue(severity=severity)])
    )
    assert data[0]["severity"] == expected


def test_gitlab_paths_are_repository_relative():
    absolute = str(REPO_ROOT / "app" / "migrations" / "0001_x.py")
    data = json.loads(
        GitLabReporter(stream=StringIO()).report([_issue(file_path=absolute)])
    )
    assert data[0]["location"]["path"] == "app/migrations/0001_x.py"


def test_gitlab_fingerprints(sample_issues):
    """Stable across runs, unique per finding, line- and message-aware."""
    first = json.loads(GitLabReporter(stream=StringIO()).report(sample_issues))
    second = json.loads(GitLabReporter(stream=StringIO()).report(sample_issues))
    assert [e["fingerprint"] for e in first] == [e["fingerprint"] for e in second]
    assert len({e["fingerprint"] for e in first}) == 3

    common = dict(rule_id="SM035", severity=Severity.INFO, operation="RunSQL")
    pair = [
        _issue(message="first DDL", line_number=10, **common),
        _issue(message="second DDL", line_number=20, **common),
    ]
    data = json.loads(GitLabReporter(stream=StringIO()).report(pair))
    assert data[0]["fingerprint"] != data[1]["fingerprint"]


# --- factory -----------------------------------------------------------------


@pytest.mark.parametrize(
    "name,cls",
    [
        ("console", ConsoleReporter),
        ("json", JsonReporter),
        ("github", GitHubReporter),
        ("github-pr", GitHubPRReporter),
        ("gitlab", GitLabReporter),
        ("sarif", SarifReporter),
    ],
)
def test_get_reporter(name, cls):
    assert isinstance(get_reporter(name), cls)


def test_get_reporter_rejects_unknown_format():
    with pytest.raises(ValueError, match="Unknown format"):
        get_reporter("xml")
