"""Integration tests for the check_migrations management command.

Every test runs the real command against ``tests/test_project``. The analyses
that many tests read (testapp on SQLite, on PostgreSQL, and with
``USE_TZ=False``) run once per module; each test then looks up its rule.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from io import StringIO
from typing import Any
from unittest.mock import patch

import pytest
from django.conf import settings
from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import connection
from django.test import override_settings

from django_safe_migrations.rules import ALL_RULES
from django_safe_migrations.rules.base import Issue, Severity


@dataclass
class Run:
    """The outcome of one command invocation."""

    code: int
    out: str
    err: str

    def json(self) -> Any:
        return json.loads(self.out)

    def pairs(self) -> set[tuple[str, str]]:
        """Return the (rule_id, migration_name) pairs of a JSON report."""
        return {(i["rule_id"], i["migration_name"]) for i in self.json()["issues"]}

    def rule_ids(self) -> set[str]:
        return {i["rule_id"] for i in self.json()["issues"]}


def run(*args: str, **options: Any) -> Run:
    """Run check_migrations and capture its exit code, stdout and stderr."""
    out, err = StringIO(), StringIO()
    try:
        call_command("check_migrations", *args, stdout=out, stderr=err, **options)
        code = 0
    except SystemExit as exc:
        code = int(exc.code or 0)
    return Run(code, out.getvalue(), err.getvalue())


@pytest.fixture(scope="module")
def sqlite_report() -> Run:
    return run("testapp", format="json", database_vendor="sqlite")


@pytest.fixture(scope="module")
def postgres_report() -> Run:
    return run("testapp", format="json", database_vendor="postgresql")


@pytest.fixture(scope="module")
def no_tz_report() -> Run:
    with override_settings(USE_TZ=False):
        return run("testapp", format="json", database_vendor="sqlite")


@pytest.fixture
def reports(sqlite_report, postgres_report, no_tz_report) -> dict[str, Run]:
    return {
        "sqlite": sqlite_report,
        "postgresql": postgres_report,
        "no_tz": no_tz_report,
    }


# (report, rule, migration): the fixture migration written for each rule.
DETECTED = [
    ("sqlite", "SM001", "0002_unsafe_not_null"),
    ("sqlite", "SM001", "0027_squashed_0002_0003"),
    ("sqlite", "SM002", "0005_drop_column"),
    ("sqlite", "SM003", "0010_delete_model"),
    ("sqlite", "SM007", "0006_run_sql_no_reverse"),
    ("sqlite", "SM009", "0008_unique_constraint"),
    ("sqlite", "SM016", "0009_run_python_no_reverse"),
    ("sqlite", "SM019", "0013_reserved_keyword_field"),
    ("sqlite", "SM020", "0014_alterfield_null_false"),
    ("sqlite", "SM022", "0016_expensive_default"),
    ("sqlite", "SM023", "0017_manytomany_field"),
    ("sqlite", "SM024", "0018_sql_injection_pattern"),
    ("sqlite", "SM025", "0019_fk_without_index"),
    ("sqlite", "SM026", "0020_run_python_no_batching"),
    ("sqlite", "SM028", "0021_autofield_primary_key"),
    ("sqlite", "SM029", "0022_drop_not_null"),
    ("sqlite", "SM033", "0024_field_with_default"),
    ("sqlite", "SM036", "0026_create_table_no_if_exists"),
    ("postgresql", "SM010", "0004_unsafe_index"),
    ("postgresql", "SM011", "0008_unique_constraint"),
    ("postgresql", "SM021", "0015_alterfield_unique"),
    ("postgresql", "SM030", "0023_remove_index"),
    ("postgresql", "SM031", "0002_unsafe_not_null"),
    ("postgresql", "SM035", "0025_run_sql_no_lock_timeout"),
    ("no_tz", "SM032", "0016_expensive_default"),
]

NOT_DETECTED = [
    # Suppressed by an inline comment.
    ("sqlite", "SM001", "0011_suppressed_not_null"),
    # On PostgreSQL, SM009 defers to SM011.
    ("postgresql", "SM009", "0008_unique_constraint"),
    # PostgreSQL-only rules do not run for SQLite.
    ("sqlite", "SM010", "0004_unsafe_index"),
    ("sqlite", "SM031", "0002_unsafe_not_null"),
    ("sqlite", "SM035", "0025_run_sql_no_lock_timeout"),
    # Profile.user is a OneToOneField: its column is user_id.
    ("sqlite", "SM019", "0001_initial"),
    # SM032 needs USE_TZ=False.
    ("sqlite", "SM032", "0016_expensive_default"),
    # A ManyToManyField needs no default.
    ("sqlite", "SM001", "0017_manytomany_field"),
]


@pytest.mark.parametrize("report,rule_id,migration", DETECTED)
def test_rule_detected_in_its_fixture(reports, report, rule_id, migration):
    assert (rule_id, migration) in reports[report].pairs()


@pytest.mark.parametrize("report,rule_id,migration", NOT_DETECTED)
def test_rule_not_detected(reports, report, rule_id, migration):
    assert (rule_id, migration) not in reports[report].pairs()


def test_sm018_concurrent_index_in_atomic_migration():
    """SM018 needs django.contrib.postgres, which needs a PostgreSQL driver."""
    pytest.importorskip("django.contrib.postgres.operations")
    report = run("testapp", format="json", database_vendor="postgresql")
    assert ("SM018", "0012_concurrent_index_in_atomic") in report.pairs()


def test_sm026_fires_once_with_the_function_name(sqlite_report):
    issues = [i for i in sqlite_report.json()["issues"] if i["rule_id"] == "SM026"]
    assert len(issues) == 1
    assert issues[0]["severity"] == "warning"
    assert "update_all_users" in issues[0]["message"]


def test_issue_messages_name_the_field_or_model(sqlite_report):
    messages = {
        (i["rule_id"], i["migration_name"]): i["message"].lower()
        for i in sqlite_report.json()["issues"]
    }
    assert "email" in messages[("SM001", "0002_unsafe_not_null")]
    assert "nickname" in messages[("SM002", "0005_drop_column")]
    assert "profile" in messages[("SM003", "0010_delete_model")]
    assert "order" in messages[("SM019", "0013_reserved_keyword_field")]


def test_connection_vendor_used_without_override():
    """Without --database-vendor, the database connection decides the vendor."""
    report = run("testapp", format="json")
    has_postgres_rules = bool(report.rule_ids() & {"SM010", "SM011", "SM031"})
    assert has_postgres_rules == (connection.vendor == "postgresql")


def test_database_vendor_override_activates_postgres_rules(postgres_report):
    assert postgres_report.rule_ids() & {"SM010", "SM011", "SM031", "SM005", "SM013"}


def test_json_report_structure(sqlite_report):
    data = sqlite_report.json()
    assert sqlite_report.code == 1
    assert data["total"] == len(data["issues"]) > 0
    for issue in data["issues"]:
        assert {"rule_id", "severity", "migration_name", "message"} <= set(issue)


def _sarif_rule_ids(out: str) -> set[str]:
    data = json.loads(out)
    assert data["version"] == "2.1.0"
    assert "sarif" in data["$schema"]
    (sarif_run,) = data["runs"]
    assert sarif_run["tool"]["driver"]["name"] == "django-safe-migrations"
    assert {r["level"] for r in sarif_run["results"]} <= {"error", "warning", "note"}
    return {r["ruleId"] for r in sarif_run["results"]}


def _gitlab_rule_ids(out: str) -> set[str]:
    data = json.loads(out)
    severities = {"blocker", "critical", "major", "minor", "info"}
    for entry in data:
        assert entry["type"] == "issue"
        assert entry["severity"] in severities
        assert entry["fingerprint"] and entry["location"]["path"]
    return {entry["check_name"] for entry in data}


def _github_rule_ids(out: str) -> set[str]:
    lines = [line for line in out.splitlines() if line]
    assert lines[0].startswith("::group::")
    assert all(line.startswith("::") for line in lines)
    return {
        line.split("title=[", 1)[1].split("]", 1)[0]
        for line in lines
        if "title=[" in line
    }


def _github_pr_rule_ids(out: str) -> set[str]:
    assert "## Django Safe Migrations" in out
    assert "| Severity | Rule | Line | Message |" in out
    return {
        line.split("|")[2].strip()
        for line in out.splitlines()
        if line.startswith("| ") and line.split("|")[2].strip().startswith("SM")
    }


@pytest.mark.parametrize(
    "fmt,rule_ids",
    [
        ("sarif", _sarif_rule_ids),
        ("gitlab", _gitlab_rule_ids),
        ("github", _github_rule_ids),
        ("github-pr", _github_pr_rule_ids),
    ],
)
def test_output_format_carries_every_rule(sqlite_report, fmt, rule_ids):
    """Each format parses and reports the same rules as the JSON report."""
    result = run("testapp", format=fmt, database_vendor="sqlite")
    assert result.code == 1
    assert rule_ids(result.out) == sqlite_report.rule_ids()


@pytest.mark.parametrize("fmt", ["json", "sarif"])
def test_output_option_writes_report_to_file(tmp_path, sqlite_report, fmt):
    path = tmp_path / f"report.{fmt}"
    result = run("testapp", format=fmt, database_vendor="sqlite", output=str(path))
    assert result.code == 1
    data = json.loads(path.read_text())
    if fmt == "json":
        assert data["issues"] == sqlite_report.json()["issues"]
    else:
        assert data["version"] == "2.1.0"


def test_console_output_lists_rules(sqlite_report):
    result = run("testapp", database_vendor="sqlite")
    assert result.code == 1
    for rule_id in sqlite_report.rule_ids():
        assert rule_id in result.out


class Terminal(StringIO):
    """A stream that says it is a terminal, so the report is coloured by default."""

    def isatty(self) -> bool:
        return True


def run_on_terminal(monkeypatch, env: dict[str, str], **options: Any) -> str:
    """Run the console report on a terminal and return what it printed."""
    monkeypatch.delenv("NO_COLOR", raising=False)
    for name, value in env.items():
        monkeypatch.setenv(name, value)
    out = Terminal()
    with pytest.raises(SystemExit):
        call_command(
            "check_migrations",
            "testapp",
            database_vendor="sqlite",
            stdout=out,
            stderr=Terminal(),
            **options,
        )
    return out.getvalue()


ANSI = "\x1b["


@pytest.mark.parametrize(
    "env, options, coloured",
    [
        ({}, {}, True),  # a terminal is coloured by default
        ({}, {"no_color": True}, False),
        ({"NO_COLOR": "1"}, {}, False),
        ({"NO_COLOR": ""}, {}, True),  # empty means unset (no-color.org)
        ({"NO_COLOR": "1"}, {"force_color": True}, True),  # the flag wins
    ],
)
def test_console_colour_follows_flags_and_no_color(monkeypatch, env, options, coloured):
    """Regression: --no-color and NO_COLOR were ignored on a terminal."""
    assert (ANSI in run_on_terminal(monkeypatch, env, **options)) is coloured


def test_force_color_colours_a_pipe(monkeypatch):
    monkeypatch.delenv("NO_COLOR", raising=False)
    assert ANSI not in run("testapp", database_vendor="sqlite").out
    assert ANSI in run("testapp", database_vendor="sqlite", force_color=True).out


# (SAFE_MIGRATIONS, rules that must be reported, rules that must not be)
SETTINGS_CASES = [
    ({"DISABLED_RULES": ["SM001"]}, {"SM002"}, {"SM001"}),
    (
        {"DISABLED_RULES": ["SM001", "SM002", "SM003"]},
        {"SM007"},
        {"SM001", "SM002", "SM003"},
    ),
    ({"DISABLED_CATEGORIES": ["destructive"]}, {"SM001"}, {"SM002", "SM003", "SM009"}),
    ({"DISABLED_CATEGORIES": ["reversibility"]}, {"SM001"}, {"SM007", "SM016"}),
    (
        {"ENABLED_CATEGORIES": ["destructive"], "DISABLED_RULES": []},
        {"SM002", "SM003"},
        {"SM001", "SM007"},
    ),
    (
        {"DISABLED_CATEGORIES": ["informational", "naming"]},
        {"SM001"},
        {"SM019", "SM023", "SM035", "SM036"},
    ),
    # Enabled rule does not run if entire category is disabled
    (
        {
            "DISABLED_CATEGORIES": ["informational", "naming"],
            "ENABLED_RULES": ["SM001", "SM019", "SM023", "SM035"],
        },
        {"SM001"},
        {"SM019", "SM023", "SM035", "SM036"},
    ),
    (
        {"APP_RULES": {"testapp": {"DISABLED_RULES": ["SM001", "SM002"]}}},
        {"SM007"},
        {"SM001", "SM002"},
    ),
    (
        {"APP_RULES": {"testapp": {"DISABLED_CATEGORIES": ["reversibility"]}}},
        {"SM001"},
        {"SM007", "SM016"},
    ),
    # An app entry with an empty list keeps the global disable.
    (
        {"DISABLED_RULES": ["SM001"], "APP_RULES": {"testapp": {"DISABLED_RULES": []}}},
        {"SM002", "SM007"},
        {"SM001"},
    ),
    # Enabled rules
    ({"ENABLED_RULES": ["SM001"]}, {"SM001"}, {"SM002"}),
    (
        {"ENABLED_RULES": ["SM001", "SM002", "SM003"]},
        {"SM001", "SM002", "SM003"},
        {"SM007"},
    ),
    # disabled rule overrides an enabled rule
    (
        {"ENABLED_RULES": ["SM001", "SM002", "SM003"], "DISABLED_RULES": ["SM001"]},
        {"SM002", "SM003"},
        {"SM001", "SM007"},
    ),
]


@pytest.mark.parametrize("config,present,absent", SETTINGS_CASES)
def test_settings_enable_and_disable_rules(config, present, absent):
    with override_settings(SAFE_MIGRATIONS=config):
        rule_ids = run("testapp", format="json", database_vendor="sqlite").rule_ids()
    assert present <= rule_ids
    assert not absent & rule_ids


@override_settings(
    SAFE_MIGRATIONS={
        "RULE_SEVERITY": {"SM002": "INFO"},
        "APP_RULES": {"testapp": {"RULE_SEVERITY": {"SM002": "ERROR"}}},
    }
)
def test_per_app_severity_overrides_global():
    report = run("testapp", format="json", database_vendor="sqlite").json()
    severities = {i["severity"] for i in report["issues"] if i["rule_id"] == "SM002"}
    assert severities == {"error"}


def _issue(rule_id: str, severity: Severity) -> Issue:
    return Issue(rule_id=rule_id, severity=severity, operation="op", message="m")


@pytest.mark.parametrize(
    "severity,options,config,expected",
    [
        (Severity.WARNING, {}, {}, 0),
        (Severity.WARNING, {"fail_on_warning": True}, {}, 1),
        (Severity.WARNING, {}, {"FAIL_ON_WARNING": True}, 1),
        (Severity.WARNING, {"warnings_as_errors": "SM002"}, {}, 1),
        (Severity.WARNING, {"warnings_as_errors": "SM999"}, {}, 0),
        (Severity.WARNING, {}, {"WARNINGS_AS_ERRORS": ["SM002"]}, 1),
        (Severity.INFO, {"fail_on_warning": True}, {}, 0),
        (Severity.ERROR, {}, {}, 1),
    ],
)
def test_exit_code(severity, options, config, expected):
    with (
        override_settings(SAFE_MIGRATIONS=config),
        patch(
            "django_safe_migrations.analyzer.MigrationAnalyzer.analyze_all",
            return_value=[_issue("SM002", severity)],
        ),
    ):
        assert run(**options).code == expected


def test_safe_app_reports_nothing():
    result = run("safeapp", format="json")
    assert result.code == 0
    assert result.json()["total"] == 0


def test_exclude_apps_removes_the_app():
    result = run(format="json", exclude_apps=["testapp"])
    assert result.code == 0
    assert all(i["app_label"] != "testapp" for i in result.json()["issues"])


WITH_SITES = [*settings.INSTALLED_APPS, "django.contrib.sites"]


def _apps_reported(**options: Any) -> set[str]:
    options.setdefault("exclude_apps", ["testapp"])
    result = run(format="json", database_vendor="postgresql", **options)
    return {i["app_label"] for i in result.json()["issues"]}


@override_settings(INSTALLED_APPS=WITH_SITES)
def test_every_django_contrib_app_is_excluded_by_default():
    """Every django.contrib app is excluded (regression).

    Only six contrib labels were, so Django's own sites/0002 failed the run
    with SM021 on PostgreSQL.
    """
    assert _apps_reported() == set()


@pytest.mark.parametrize(
    "config",
    [
        pytest.param({}, id="default-EXCLUDED_APPS"),
        pytest.param(
            {"EXCLUDED_APPS": ["auth", "sites"]}, id="listed-in-EXCLUDED_APPS"
        ),
    ],
)
@override_settings(INSTALLED_APPS=WITH_SITES)
def test_include_django_apps_includes_them(config):
    """--include-django-apps includes them (regression).

    The default EXCLUDED_APPS lists Django's apps, so the flag changed nothing.
    """
    with override_settings(SAFE_MIGRATIONS=config):
        assert {"auth", "contenttypes", "sites"} <= _apps_reported(
            include_django_apps=True
        )
        assert "auth" not in _apps_reported(
            include_django_apps=True, exclude_apps=["testapp", "auth"]
        )


@pytest.mark.parametrize(
    "config,reported",
    [
        pytest.param({}, True, id="default-EXCLUDED_APPS"),
        pytest.param({"EXCLUDED_APPS": ["sites"]}, False, id="listed-in-EXCLUDED_APPS"),
    ],
)
@override_settings(INSTALLED_APPS=WITH_SITES)
def test_django_app_named_on_the_command_line_is_checked(config, reported):
    """A Django app named on the command line is checked (regression).

    The django.contrib exclusion dropped it, so `check_migrations sites`
    reported nothing; EXCLUDED_APPS and --exclude-apps still apply.
    """
    with override_settings(SAFE_MIGRATIONS=config):
        result = run("sites", format="json", database_vendor="postgresql")
        assert ("SM021" in result.rule_ids()) is reported
        result = run(
            "sites", format="json", database_vendor="postgresql", exclude_apps=["sites"]
        )
        assert result.json()["total"] == 0


@pytest.mark.parametrize(
    "label,message",
    [
        ("testap", r"^No installed app with label 'testap'\.$"),
        # Django's message names the label when given the module path.
        (
            "tests.test_project.testapp",
            r"with label 'tests\.test_project\.testapp'\. Did you mean 'testapp'\?",
        ),
    ],
)
def test_unknown_app_label_is_an_error(label, message):
    """Regression: a mistyped label reported no issues and exited 0."""
    with pytest.raises(CommandError, match=message):
        run(label)


@pytest.mark.parametrize(
    "argv,expected",
    [
        (["safeapp"], 0),
        (["testapp"], 1),
        (["safeapp", "--format", "json"], 0),
        (["--exclude-apps", "testapp"], 0),
        (["testap"], 1),
    ],
)
def test_cli_exit_code(monkeypatch, argv, expected):
    """The standalone check-migrations entry point (used by the pre-commit hook)."""
    from django_safe_migrations.cli import main

    monkeypatch.setenv("DJANGO_SETTINGS_MODULE", "tests.settings.sqlite")
    assert main(argv) == expected


def test_list_rules_console():
    result = run(list_rules=True)
    assert result.code == 0
    assert "Available Rules:" in result.out
    for rule in ALL_RULES:
        assert rule.rule_id in result.out


def test_list_rules_json():
    result = run(list_rules=True, format="json")
    assert result.code == 0
    rules = result.json()
    assert {r["rule_id"] for r in rules} == {rule.rule_id for rule in ALL_RULES}
    for entry in rules:
        assert {"severity", "description"} <= set(entry)
        assert isinstance(entry["categories"], list)
        assert isinstance(entry["db_vendors"], list)
    sm010 = next(r for r in rules if r["rule_id"] == "SM010")
    assert sm010["db_vendors"] == ["postgresql"]


def test_suppression_comment_silences_only_its_rule(sqlite_report):
    """0011 carries `# safe-migrations: ignore SM001`; 0002 has no directive."""
    pairs = sqlite_report.pairs()
    assert ("SM001", "0011_suppressed_not_null") not in pairs
    assert ("SM001", "0002_unsafe_not_null") in pairs


def test_suppression_is_reported_on_stderr(sqlite_report):
    """A suppressed check is named on stderr, so stdout stays valid JSON."""
    report = sqlite_report.err
    assert "Suppressed" in report
    assert "SM001" in report
    assert "0011_suppressed_not_null" in report
    assert "[operation]" in report
    sqlite_report.json()


def test_squashed_migration_is_analyzed():
    """0027 replaces 0002/0003; the loader must not KeyError on replaced nodes."""
    result = run(format="json", database_vendor="sqlite")
    assert result.code == 1
    assert ("SM001", "0027_squashed_0002_0003") in result.pairs()


def test_diff_skips_unresolvable_migration():
    """--diff warns and continues on a file that resolves to no migration."""
    with patch(
        "django_safe_migrations.diff.get_changed_apps_and_migrations",
        return_value=[("nonexistent_app", "0001_bogus")],
    ):
        result = run(diff="main")
    assert result.code == 0
    assert "Skipping" in result.err


def test_since_commit_analyzes_only_committed_migrations():
    with patch(
        "django_safe_migrations.diff.get_committed_apps_and_migrations",
        return_value=[("testapp", "0005_drop_column")],
    ) as committed:
        result = run(since_commit="abc123", format="json")

    committed.assert_called_once_with("abc123")
    issues = result.json()["issues"]
    assert issues
    assert {i["migration_name"] for i in issues} == {"0005_drop_column"}


def test_diff_mode_builds_one_loader():
    """Diff mode reads the migration files once, not once per migration."""
    from django.db.migrations.loader import MigrationLoader

    changed = [
        ("testapp", "0002_unsafe_not_null"),
        ("testapp", "0005_drop_column"),
        ("testapp", "0014_alterfield_null_false"),  # resolves the old field
    ]
    built = []

    class CountingLoader(MigrationLoader):
        def __init__(self, *args, **kwargs):
            built.append(1)
            super().__init__(*args, **kwargs)

    with (
        patch(
            "django_safe_migrations.diff.get_changed_apps_and_migrations",
            return_value=changed,
        ),
        patch("django.db.migrations.loader.MigrationLoader", CountingLoader),
    ):
        result = run(diff="main", format="json")

    assert len(built) == 1
    names = {i["migration_name"] for i in result.json()["issues"]}
    assert names == {name for _, name in changed}


def test_diff_and_since_commit_are_mutually_exclusive():
    result = run(diff="main", since_commit="abc123")
    assert result.code == 2
    assert "only one of" in result.err.lower()


def test_cache_file_written_and_reused(tmp_path):
    cache_file = tmp_path / "dsm.json"

    first = run("testapp", format="json", cache_file=str(cache_file))
    assert json.loads(cache_file.read_text())["entries"]
    second = run("testapp", format="json", cache_file=str(cache_file))

    assert first.json()["issues"] == second.json()["issues"]


def test_check_reverse_adds_rv_issues_only_with_the_flag(sqlite_report):
    assert not any(r.startswith("RV") for r in sqlite_report.rule_ids())
    result = run("testapp", format="json", database_vendor="sqlite", check_reverse=True)
    assert any(r.startswith("RV") for r in result.rule_ids())


def test_classify_phase_json():
    """--classify-phase reports phases and exits 0 even with unsafe migrations."""
    result = run("testapp", format="json", classify_phase=True)
    assert result.code == 0
    migrations = result.json()["migrations"]
    assert migrations
    for m in migrations:
        assert m["app_label"] == "testapp"
        assert m["phase"] in {"expand", "contract", "data", "mixed", "empty"}


def test_baseline_generate_then_filter(tmp_path):
    baseline = tmp_path / "baseline.json"

    generated = run("testapp", generate_baseline=str(baseline))
    assert "Generated baseline" in generated.out
    data = json.loads(baseline.read_text(encoding="utf-8"))
    assert data["version"] == 2
    assert data["count"] == len(data["issues"]) > 0

    filtered = run("testapp", format="json", baseline=str(baseline))
    assert (filtered.code, filtered.json()["total"]) == (0, 0)


def test_baseline_keeps_issues_it_does_not_list(tmp_path):
    baseline = tmp_path / "baseline.json"
    run("safeapp", generate_baseline=str(baseline))

    result = run("testapp", format="json", baseline=str(baseline))
    assert result.code == 1
    assert result.json()["total"] > 0


def test_interactive_skip_all(monkeypatch):
    monkeypatch.setattr("builtins.input", lambda _: "s")
    result = run("testapp", format="json", interactive=True)
    assert (result.code, result.json()["total"]) == (0, 0)


def test_verbose_reports_progress_on_stderr(capsys):
    result = run("testapp", verbose=True)
    assert result.code == 1
    assert "Checking testapp (" in capsys.readouterr().err


def test_watch_hands_off_to_the_watcher():
    """--watch starts the watcher instead of running one analysis."""
    out = StringIO()
    with patch("django_safe_migrations.watch.watch_migrations") as watch:
        call_command("check_migrations", watch=True, stdout=out)

    watch.assert_called_once()
    assert set(watch.call_args.kwargs) == {"callback"}
    assert out.getvalue() == ""  # no analysis until the watcher calls back
