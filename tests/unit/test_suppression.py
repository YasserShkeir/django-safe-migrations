"""Tests for inline suppression comments."""

from __future__ import annotations

import importlib
import logging
import sys
import uuid
from unittest.mock import patch

import pytest

from django_safe_migrations.analyzer import MigrationAnalyzer
from django_safe_migrations.rules.base import BaseRule, Severity
from django_safe_migrations.suppression import (
    Suppression,
    SuppressionRecord,
    SuppressionScope,
    find_migration_suppression,
    find_operation_suppression,
    find_suppression,
    format_suppression_report,
    get_suppressions_from_file,
    parse_suppression_comment,
)

OP = SuppressionScope.OPERATION
MIG = SuppressionScope.MIGRATION


class MyCustomRule(BaseRule):
    """An EXTRA_RULES-style rule with a non-SM ID."""

    rule_id = "MY001"
    severity = Severity.WARNING
    description = "custom"

    def check(self, operation, migration, **kwargs):
        return None


# (comment, expected (rules, scope, reason), or None when it is not a directive)
DIRECTIVES = [
    ("# safe-migrations: ignore SM001", ({"SM001"}, OP, None)),
    (
        "# safe-migrations: ignore SM001, SM002, SM003",
        ({"SM001", "SM002", "SM003"}, OP, None),
    ),
    ("# safe-migrations: ignore SM001 SM002", ({"SM001", "SM002"}, OP, None)),
    (
        "# safe-migrations: ignore SM001 -- intentional cleanup",
        ({"SM001"}, OP, "intentional cleanup"),
    ),
    ("# safe-migrations: ignore all", ({"all"}, OP, None)),
    ("# safe-migrations: ignore all -- reviewed", ({"all"}, OP, "reviewed")),
    ("# Safe-Migrations: Ignore SM001", ({"SM001"}, OP, None)),
    ("# safe-migrations: ignore sm001, Sm002", ({"SM001", "SM002"}, OP, None)),
    ("    ),  # safe-migrations: ignore SM002", ({"SM002"}, OP, None)),
    (
        "# safe-migrations: ignore RV001 -- rollback reviewed",
        ({"RV001"}, OP, "rollback reviewed"),
    ),
    ("# safe-migrations: ignore MY001", ({"MY001"}, OP, None)),
    (
        "# safe-migrations: ignore-migration SM038 -- intentional mix",
        ({"SM038"}, MIG, "intentional mix"),
    ),
    (
        "# safe-migrations: ignore-migration SM038, SM054",
        ({"SM038", "SM054"}, MIG, None),
    ),
    ("# safe-migrations: ignore-migration all", ({"all"}, MIG, None)),
    # Not directives at all.
    ("# This is a regular comment", None),
    ("migrations.AddField(", None),
    ("# safe-migration: ignore SM001", None),
    ("", None),
    ("# # safe-migrations: ignore all", None),
    ("# see `# safe-migrations: ignore all`", None),
    ("# TODO: safe-migrations: ignore all", None),
    # Malformed: the whole comment must be the directive.
    ("# safe-migrations: ignore SM0010", None),
    ("# safe-migrations: ignore SM001SM002", None),
    ("# safe-migrations: ignore allowed-by-reviewer", None),
    ("# safe-migrations: ignore SM001 reviewed by DBA", None),
    ("# safe-migrations: ignore-migrations SM038", None),
    ("# safe-migrations: ignore SM1", None),
]


@pytest.mark.parametrize("comment,expected", DIRECTIVES)
def test_parse_suppression_comment(comment, expected):
    result = parse_suppression_comment(comment, 7)
    if expected is None:
        assert result is None
        return
    rules, scope, reason = expected
    assert (result.rules, result.scope, result.reason) == (rules, scope, reason)
    assert result.line_number == 7


@pytest.mark.parametrize(
    "comment,warning",
    [
        ("# safe-migrations: ignore SM0010", "malformed"),
        # Read leniently until 0.9.0: warned about where it is applied.
        ("# safe-migrations: ignore allowed-by-reviewer", None),
        ("# safe-migrations: ignore SM001 reviewed by DBA", None),
        ("# safe-migrations: ignore-migrations SM038", "malformed"),
        ("# safe-migrations: ignore SM999", "unknown rule(s): SM999"),
        ("# safe-migrations: ignore SM001, SM999", "unknown rule(s): SM999"),
        ("# safe-migrations: ignore MY001", "unknown rule(s): MY001"),
        ("# safe-migrations: ignore SM001", None),
        ("# safe-migrations: ignore RV004", None),
        ("# safe-migrations: ignore all", None),
        # Prose and commented-out directives are not attempts; no warning.
        ("# # safe-migrations: ignore all", None),
    ],
)
def test_directive_warnings(caplog, comment, warning):
    with caplog.at_level(logging.WARNING, logger="django_safe_migrations"):
        parse_suppression_comment(comment, 10)
    if warning is None:
        assert caplog.text == ""
    else:
        assert warning in caplog.text
        assert "Line 10" in caplog.text


def test_custom_rule_id_is_known_when_registered(caplog, settings):
    settings.SAFE_MIGRATIONS = {
        "EXTRA_RULES": ["tests.unit.test_suppression.MyCustomRule"]
    }
    from django_safe_migrations.rules import clear_extra_rules_cache

    clear_extra_rules_cache()
    try:
        with caplog.at_level(logging.WARNING, logger="django_safe_migrations"):
            result = parse_suppression_comment("# safe-migrations: ignore MY001", 1)
    finally:
        clear_extra_rules_cache()
    assert result.rules == {"MY001"}
    assert caplog.text == ""


@pytest.mark.parametrize(
    "rules,rule_id,suppressed",
    [
        ({"SM001", "SM002"}, "SM001", True),
        ({"SM001", "SM002"}, "SM002", True),
        ({"SM001"}, "SM002", False),
        ({"all"}, "SM999", True),
    ],
)
def test_suppression_suppresses(rules, rule_id, suppressed):
    assert (
        Suppression(rules=rules, reason=None, line_number=1).suppresses(rule_id)
        is suppressed
    )


def test_get_suppressions_from_file(tmp_path):
    path = tmp_path / "0002_x.py"
    path.write_text(
        "from django.db import migrations, models\n"
        "\n"
        "class Migration(migrations.Migration):\n"
        "    operations = [\n"
        "        # safe-migrations: ignore SM001 -- adding nullable first\n"
        "        migrations.AddField('user', 'email', models.TextField()),\n"
        "        # safe-migrations: ignore SM002, SM003\n"
        "        migrations.RemoveField('user', 'old_field'),\n"
        "    ]\n"
    )
    result = get_suppressions_from_file(str(path))

    assert sorted(result) == [5, 7]
    assert (result[5].rules, result[5].reason) == ({"SM001"}, "adding nullable first")
    assert result[7].rules == {"SM002", "SM003"}
    # Each directive covers the operation directly below it.
    assert result.bindings == {5: 6, 7: 8}

    empty = tmp_path / "empty.py"
    empty.write_text("")
    assert get_suppressions_from_file(str(empty)) == {}
    assert get_suppressions_from_file("/nonexistent/path/to/file.py") == {}


# Operations of a migration whose directives are under test. Each snippet is
# placed inside ``operations = [...]``; OPS_START is the first line of it.
MIGRATION_SHELL = """from django.db import migrations, models


class Migration(migrations.Migration):
{before}
    operations = [
{body}
    ]
"""


def _bound(tmp_path, body, before="", lenient=True):
    """Parse a migration and list the rules suppressed on each operation."""
    path = tmp_path / f"m_{uuid.uuid4().hex}.py"
    path.write_text(MIGRATION_SHELL.format(before=before, body=body))
    suppressions = get_suppressions_from_file(str(path))
    lines = path.read_text().splitlines()
    op_lines = [
        n
        for n, text in enumerate(lines, start=1)
        if text.strip().startswith("migrations.")
    ]
    return [
        sorted(
            rule
            for rule in ("SM001", "SM002")
            if find_suppression(rule, suppressions, str(path), n, lenient=lenient)
            is not None
        )
        for n in op_lines
    ]


def _op(name):
    field = "models.CharField(max_length=5)"
    return f'        migrations.AddField("item", "{name}", {field}),'


# (operations, lines above "operations = [", strict result, result in this
# release: strict plus the 0.7 two-lines-below reach, which warns)
@pytest.mark.parametrize(
    "body,before,strict,transition",
    [
        pytest.param(
            # Trailing comment on op a: covers a only (it used to bleed into b, c).
            "\n".join(
                [_op("a") + "  # safe-migrations: ignore SM001", _op("b"), _op("c")]
            ),
            "",
            [["SM001"], [], []],
            [["SM001"], ["SM001"], ["SM001"]],
            id="trailing_comment_covers_only_its_operation",
        ),
        pytest.param(
            "\n".join(["        # safe-migrations: ignore SM001", _op("a"), _op("b")]),
            "",
            [["SM001"], []],
            [["SM001"], ["SM001"]],
            id="line_above",
        ),
        pytest.param(
            "\n".join(
                ["        # safe-migrations: ignore SM001", "", _op("a"), _op("b")]
            ),
            "",
            [["SM001"], []],
            [["SM001"], []],
            id="blank_line_between",
        ),
        pytest.param(
            "\n".join(
                [
                    "        # safe-migrations: ignore SM001",
                    "        # safe-migrations: ignore SM002 -- second directive",
                    "        # a note",
                    _op("a"),
                    _op("b"),
                ]
            ),
            "",
            [["SM001", "SM002"], []],
            [["SM001", "SM002"], []],
            id="stacked_directives_and_comments",
        ),
        pytest.param(
            # The previous op's closing line carries the directive: next op.
            "\n".join(
                [
                    "        migrations.AddField(",
                    '            "item", "a", models.CharField(max_length=5)',
                    "        ),  # safe-migrations: ignore SM001",
                    _op("b"),
                ]
            ),
            "",
            [[], ["SM001"]],
            [[], ["SM001"]],
            id="closing_paren_of_previous_operation",
        ),
        pytest.param(
            # Inside an operation's arguments: covers nothing strictly; the
            # 0.7 reach still silences the next operation, with a warning.
            "\n".join(
                [
                    "        migrations.AddField(",
                    '            "item", "a", models.CharField(max_length=5),'
                    "  # safe-migrations: ignore SM001",
                    "        ),",
                    _op("b"),
                ]
            ),
            "",
            [[], []],
            [[], ["SM001"]],
            id="inside_operation_arguments",
        ),
        pytest.param(
            _op("a") + "\n" + _op("b"),
            "    # safe-migrations: ignore SM001",
            [["SM001"], []],
            [["SM001"], []],
            id="above_the_operations_list",
        ),
    ],
)
def test_ignore_directive_covers_exactly_one_operation(
    tmp_path, caplog, body, before, strict, transition
):
    assert _bound(tmp_path, body, before, lenient=False) == strict

    caplog.clear()
    with caplog.at_level(logging.WARNING, logger="django_safe_migrations"):
        assert _bound(tmp_path, body, before) == transition
    lenient_only = strict != transition
    assert ("from 0.9.0 it will not" in caplog.text) is lenient_only


def test_unbound_directive_warns(tmp_path, caplog):
    """A directive that reaches no operation under either reading."""
    body = "\n".join(
        [
            "        migrations.AddField(",
            '            "item",',
            '            "a",  # safe-migrations: ignore SM001',
            "            models.CharField(max_length=5),",
            "        ),",
        ]
    )
    with caplog.at_level(logging.WARNING, logger="django_safe_migrations"):
        assert _bound(tmp_path, body) == [[]]
    assert "not on or directly above an operation" in caplog.text


# One case per path that only the 0.7 reading suppresses. Each still
# suppresses in this release and warns with the corrected form.
LENIENT_ONLY = [
    pytest.param(
        _op("a") + "  # safe-migrations: ignore SM001\n" + _op("b"),
        1,
        "SM001",
        ["covers the operation on line", "move the directive onto"],
        id="spill_over_onto_next_operation",
    ),
    pytest.param(
        "        # safe-migrations: ignore SM001 reviewed by DBA\n" + _op("a"),
        0,
        "SM001",
        ["'# safe-migrations: ignore SM001 -- reviewed by DBA'"],
        id="reason_without_dashes",
    ),
    pytest.param(
        "        # safe-migrations: ignore SM001  # noqa\n" + _op("a"),
        0,
        "SM001",
        ["'# safe-migrations: ignore SM001 -- noqa'"],
        id="trailing_noqa",
    ),
    pytest.param(
        "        # safe-migrations: ignore allowed-by-reviewer\n" + _op("a"),
        0,
        "SM002",
        ["'# safe-migrations: ignore all -- allowed-by-reviewer'"],
        id="non_id_word_read_as_all",
    ),
]


@pytest.mark.parametrize("body,op_index,rule_id,hints", LENIENT_ONLY)
def test_lenient_reading_still_suppresses_and_warns(
    tmp_path, caplog, body, op_index, rule_id, hints
):
    with caplog.at_level(logging.WARNING, logger="django_safe_migrations"):
        assert rule_id in _bound(tmp_path, body)[op_index]
    assert rule_id not in _bound(tmp_path, body, lenient=False)[op_index]
    assert "It still suppresses" in caplog.text
    assert "from 0.9.0 it will not" in caplog.text
    for hint in hints:
        assert hint in caplog.text


def test_id_with_extra_digit_suppresses_nothing(tmp_path, caplog):
    """``ignore SM0010`` has no lenient reading: it never meant SM001."""
    body = "        # safe-migrations: ignore SM0010\n" + _op("a")
    with caplog.at_level(logging.WARNING, logger="django_safe_migrations"):
        assert _bound(tmp_path, body) == [[]]
    assert "malformed" in caplog.text
    assert "suppresses nothing" in caplog.text


def test_lenient_directive_out_of_reach_suppresses_nothing(tmp_path, caplog):
    """A malformed directive more than two lines above any operation."""
    body = "\n".join(
        [
            "        # safe-migrations: ignore SM001 reviewed by DBA",
            "        # one",
            "        # two",
            _op("a"),
        ]
    )
    with caplog.at_level(logging.WARNING, logger="django_safe_migrations"):
        assert _bound(tmp_path, body) == [[]]
    assert "suppresses nothing" in caplog.text
    assert "'# safe-migrations: ignore SM001 -- reviewed by DBA'" in caplog.text


def test_lenient_warning_once_per_directive_and_operation(tmp_path, caplog):
    body = "        # safe-migrations: ignore SM001, SM002 reviewed\n" + _op("a")
    with caplog.at_level(logging.WARNING, logger="django_safe_migrations"):
        assert _bound(tmp_path, body) == [["SM001", "SM002"]]
    assert caplog.text.count("It still suppresses") == 1


# Without bindings (a plain dict, or a file whose operations list cannot be
# found) the previous rule applies: the operation's line or the two above.
@pytest.mark.parametrize(
    "directive_line,scope,rule_id,operation_line,suppressed",
    [
        (4, OP, "SM001", 4, True),
        (3, OP, "SM001", 4, True),
        (2, OP, "SM001", 4, True),
        (1, OP, "SM001", 4, False),
        (3, OP, "SM002", 4, False),
        (3, MIG, "SM001", 4, False),
    ],
)
def test_operation_suppression_without_bindings(
    directive_line, scope, rule_id, operation_line, suppressed
):
    suppressions = {
        directive_line: Suppression(
            rules={"SM001"}, reason=None, line_number=directive_line, scope=scope
        )
    }
    assert (
        find_operation_suppression(
            "/fake/path.py", operation_line, rule_id, suppressions
        )
        is not None
    ) is suppressed


def test_operation_suppression_reads_the_file_when_not_given(tmp_path):
    """Without pre-parsed suppressions, the file is read.

    The file has no operations list, so the previous placement rule applies.
    """
    path = tmp_path / "snippet.py"
    path.write_text("x = 1\n# safe-migrations: ignore SM001\nmigrations.AddField(\n")

    assert get_suppressions_from_file(str(path)).bindings is None
    assert (find_operation_suppression(str(path), 3, "SM001") is not None) is True
    assert (find_operation_suppression(str(path), 3, "SM002") is not None) is False
    assert (find_operation_suppression(None, 3, "SM001") is not None) is False
    assert (find_operation_suppression(str(path), None, "SM001") is not None) is False


def test_rule_ids_fall_back_to_built_ins_when_extra_rules_fail(caplog):
    with patch(
        "django_safe_migrations.rules.get_all_rule_ids",
        side_effect=RuntimeError("settings not configured"),
    ):
        with caplog.at_level(logging.WARNING, logger="django_safe_migrations"):
            result = parse_suppression_comment("# safe-migrations: ignore SM001", 1)
    assert result.rules == {"SM001"}
    assert caplog.text == ""


@pytest.mark.parametrize(
    "rules,scope,rule_id,suppressed",
    [
        ({"SM038"}, MIG, "SM038", True),
        ({"SM038"}, MIG, "SM001", False),
        ({"all"}, MIG, "SM001", True),
        ({"SM038"}, OP, "SM038", False),
    ],
)
def test_find_migration_suppression(rules, scope, rule_id, suppressed):
    suppressions = {
        2: Suppression(rules=rules, reason=None, line_number=2, scope=scope)
    }
    assert (find_migration_suppression(rule_id, suppressions) is not None) is suppressed


def test_record_names_the_operation_it_silenced():
    record = SuppressionRecord(
        rule_id="SM001",
        scope=OP,
        line_number=17,
        reason="backfilled",
        file_path="app/migrations/0002.py",
        app_label="app",
        migration_name="0002",
        operation_line=18,
    )
    assert record.format() == (
        "app/migrations/0002.py (app/0002):17 SM001 [operation] "
        "(operation on line 18) -- backfilled"
    )


# ---------------------------------------------------------------------------
# Blast-radius regression tests.
#
# ``ignore-migration`` silences a rule for an entire file, so a directive that
# fires from the wrong place turns the whole migration into a blind spot.
# These tests pin down that a directive counts only when it is a real comment
# whose text *starts* with the directive.
# ---------------------------------------------------------------------------

MIGRATION_TEMPLATE = '''{header}

from django.db import migrations, models

{extra}


class Migration(migrations.Migration):
    """A migration with several genuinely unsafe operations."""

    dependencies = []

    operations = [
        migrations.AddField(
            model_name="user",
            name="email",
            field=models.CharField(max_length=255, null=False, default="x"),
        ),
        migrations.RunSQL(sql="UPDATE app_user SET email = 'a@b.c' {sql_extra}"),
        migrations.RemoveField(model_name="user", name="legacy"),
        migrations.RunPython(code=lambda apps, schema_editor: None),
        migrations.AddIndex(
            model_name="user",
            index=models.Index(fields=["email"], name="user_email_idx"),
        ),
    ]
'''

PLAIN_HEADER = '"""A migration."""'

REFUSAL_DOCSTRING = '''"""Reviewer notes for this migration.

The team discussed blanket suppression and decided NOT to use
# safe-migrations: ignore-migration all
because it would hide every check in this file.
"""'''


@pytest.fixture
def analyze_migration_source(tmp_path, monkeypatch):
    """Write a migration module to disk, import it and analyse it.

    Returns a callable taking the module source and giving back the
    ``(sorted rule IDs found, analyzer)`` pair. The analyzer is returned so
    tests can inspect ``suppression_records``. Pass ``rules`` to analyse with
    a custom rule set instead of the built-in suite.
    """
    monkeypatch.syspath_prepend(str(tmp_path))

    def _analyze(source: str, check_reverse: bool = False, rules=None):
        module_name = f"dsm_suppression_fixture_{uuid.uuid4().hex}"
        (tmp_path / f"{module_name}.py").write_text(source, encoding="utf-8")
        module = importlib.import_module(module_name)
        try:
            migration = module.Migration("0001_test", "testapp")
            analyzer = MigrationAnalyzer(
                db_vendor="postgresql", check_reverse=check_reverse, rules=rules
            )
            issues = analyzer.analyze_migration(
                migration, app_label="testapp", migration_name="0001_test"
            )
            analyzer.test_issues = issues  # for tests that need line numbers
            return sorted({issue.rule_id for issue in issues}), analyzer
        finally:
            sys.modules.pop(module_name, None)

    return _analyze


def build_migration(header: str = PLAIN_HEADER, extra: str = "", sql_extra: str = ""):
    """Render a migration module with an optional poisoned fragment."""
    return MIGRATION_TEMPLATE.format(header=header, extra=extra, sql_extra=sql_extra)


class TestSuppressionBlastRadius:
    """A stray occurrence of the phrase must not silence a migration."""

    def test_baseline_migration_reports_issues(self, analyze_migration_source) -> None:
        """The unpoisoned fixture reports several rules (guards the others)."""
        found, _ = analyze_migration_source(build_migration())

        assert len(found) >= 5
        assert {"SM007", "SM016", "SM038"} <= set(found)

    @pytest.mark.parametrize(
        "fragment",
        [
            # (a) a docstring that explicitly refuses the directive
            {"header": REFUSAL_DOCSTRING},
            # (b) a directive commented out with a second '#'
            {"extra": "# # safe-migrations: ignore-migration all"},
            # (c) the phrase inside a RunSQL string is data
            {"sql_extra": "-- # safe-migrations: ignore-migration all"},
            # (d) the directive quoted in prose inside a comment
            {"extra": "# never write `# safe-migrations: ignore-migration all` here"},
        ],
        ids=["module_docstring", "commented_out", "string_literal", "quoted_in_prose"],
    )
    def test_stray_phrase_suppresses_nothing(
        self, analyze_migration_source, fragment
    ) -> None:
        baseline, _ = analyze_migration_source(build_migration())
        found, analyzer = analyze_migration_source(build_migration(**fragment))

        assert found == baseline
        assert analyzer.suppression_records == []

    def test_real_directive_still_suppresses(self, analyze_migration_source) -> None:
        """A genuine migration-level directive still silences the whole file."""
        baseline, _ = analyze_migration_source(build_migration())
        found, analyzer = analyze_migration_source(
            build_migration(
                extra="# safe-migrations: ignore-migration all -- reviewed by DBA"
            )
        )

        assert found == []
        assert baseline  # the fixture really did have something to suppress
        # Suppressed rules are skipped, so the report cannot claim which of
        # them would have fired: a blanket directive is reported as ``all``.
        assert [r.rule_id for r in analyzer.suppression_records] == ["all"]

    def test_real_scoped_directive_suppresses_only_named_rule(
        self, analyze_migration_source
    ) -> None:
        """``ignore-migration SM038`` drops SM038 and leaves the rest alone."""
        baseline, _ = analyze_migration_source(build_migration())
        found, analyzer = analyze_migration_source(
            build_migration(extra="# safe-migrations: ignore-migration SM038")
        )

        assert "SM038" in baseline
        assert found == [rule_id for rule_id in baseline if rule_id != "SM038"]
        assert [r.rule_id for r in analyzer.suppression_records] == ["SM038"]

    def test_unknown_rule_id_fails_safe(self, analyze_migration_source) -> None:
        """An unknown rule ID suppresses nothing rather than everything."""
        baseline, _ = analyze_migration_source(build_migration())
        found, analyzer = analyze_migration_source(
            build_migration(extra="# safe-migrations: ignore-migration SM999")
        )

        assert found == baseline
        assert analyzer.suppression_records == []

    def test_suppression_report_names_what_was_suppressed(
        self, analyze_migration_source
    ) -> None:
        """The report names each silenced rule and the directive's line."""
        _, analyzer = analyze_migration_source(
            build_migration(
                extra="# safe-migrations: ignore-migration SM038 -- reviewed by DBA"
            )
        )

        report = format_suppression_report(analyzer.suppression_records)

        assert "Suppressed 1 check(s)" in report
        assert "SM038" in report
        assert "[migration]" in report
        assert "reviewed by DBA" in report
        record = analyzer.suppression_records[0]
        assert f":{record.line_number}" in report
        assert record.file_path is not None
        assert record.app_label == "testapp"

    def test_empty_report_when_nothing_suppressed(
        self, analyze_migration_source
    ) -> None:
        """No suppressions means no report noise."""
        _, analyzer = analyze_migration_source(build_migration())

        assert format_suppression_report(analyzer.suppression_records) == ""

    def test_operation_directive_still_works(self, analyze_migration_source) -> None:
        """Operation-scoped suppression is unaffected by the anchoring fix."""
        source = build_migration().replace(
            '        migrations.RunSQL(sql="UPDATE',
            "        # safe-migrations: ignore SM007 -- reviewed\n"
            '        migrations.RunSQL(sql="UPDATE',
        )
        baseline, _ = analyze_migration_source(build_migration())
        found, analyzer = analyze_migration_source(source)

        assert "SM007" in baseline
        assert "SM007" not in found
        records = [r for r in analyzer.suppression_records if r.rule_id == "SM007"]
        assert records and records[0].scope is SuppressionScope.OPERATION
        assert records[0].reason == "reviewed"

    def test_ignore_migration_all_covers_reverse_rules(
        self, analyze_migration_source
    ) -> None:
        """``all`` also silences RV0xx, matching the documented contract."""
        baseline, _ = analyze_migration_source(build_migration(), check_reverse=True)
        found, analyzer = analyze_migration_source(
            build_migration(extra="# safe-migrations: ignore-migration all"),
            check_reverse=True,
        )

        assert any(rule_id.startswith("RV") for rule_id in baseline)
        assert found == []
        # The reverse pass reports through the same label and de-duplication
        # as the forward pass, so the blanket directive appears once.
        assert [r.rule_id for r in analyzer.suppression_records] == ["all"]

    def test_rv_rule_can_be_named(self, analyze_migration_source) -> None:
        """``ignore RV001`` silences the rollback warning for its operation."""
        source = build_migration().replace(
            "        migrations.AddField(\n",
            "        # safe-migrations: ignore RV001 -- rollback reviewed\n"
            "        migrations.AddField(\n",
            1,
        )
        baseline, _ = analyze_migration_source(build_migration(), check_reverse=True)
        found, analyzer = analyze_migration_source(source, check_reverse=True)

        assert "RV001" in baseline
        assert "RV001" not in found
        assert [r.rule_id for r in analyzer.suppression_records] == ["RV001"]

    def test_trailing_directive_spill_warns(
        self, analyze_migration_source, caplog
    ) -> None:
        """The 0.7 spill-over still suppresses this release, with warnings."""
        operations = "\n".join(
            f'        migrations.AddField("user", "{name}", '
            f"models.CharField(max_length=5)),{comment}"
            for name, comment in [
                ("a", "  # safe-migrations: ignore SM001"),
                ("b", ""),
                ("c", ""),
            ]
        )
        source = (
            "from django.db import migrations, models\n\n\n"
            "class Migration(migrations.Migration):\n"
            "    dependencies = []\n"
            f"    operations = [\n{operations}\n    ]\n"
        )
        with caplog.at_level(logging.WARNING, logger="django_safe_migrations"):
            _, analyzer = analyze_migration_source(source)
        sm001_lines = [
            i.line_number for i in analyzer.test_issues if i.rule_id == "SM001"
        ]

        assert sm001_lines == []
        # One record per silenced operation: a strictly, b and c leniently.
        report = format_suppression_report(analyzer.suppression_records)
        assert report.startswith("Suppressed 3 check(s)")
        for line in (8, 9):
            assert f"on the operation on line {line}" in caplog.text
        assert "on the operation on line 7" not in caplog.text


class ExplodingRule(BaseRule):
    """A third-party style rule that raises instead of returning a verdict.

    Rules loaded through the plugin / entry-point path are arbitrary user
    code, and nothing in the analyzer guards their execution. This stands in
    for one that is simply broken.
    """

    rule_id = "SM001"
    severity = Severity.ERROR
    description = "Always raises."

    def check(self, operation, migration, **kwargs):
        """Raise instead of checking the operation."""
        raise RuntimeError("rule exploded")

    def check_migration(self, migration):
        """Raise instead of checking the migration."""
        raise RuntimeError("rule exploded")


class TestSuppressedRulesAreNotRun:
    """A suppressed rule must be skipped, not run and then filtered out.

    Filtering after the fact makes the run depend on the behaviour of rules
    the author explicitly silenced -- so a broken third-party rule aborts the
    whole analysis over a migration nobody is even checking.
    """

    def test_raising_rule_aborts_when_not_suppressed(
        self, analyze_migration_source
    ) -> None:
        """Guard: the rule really is reached when nothing suppresses it."""
        with pytest.raises(RuntimeError, match="rule exploded"):
            analyze_migration_source(build_migration(), rules=[ExplodingRule()])

    def test_raising_rule_does_not_abort_suppressed_migration(
        self, analyze_migration_source
    ) -> None:
        """A fully suppressed migration never runs the rule, so it cannot fail."""
        found, analyzer = analyze_migration_source(
            build_migration(extra="# safe-migrations: ignore-migration all"),
            rules=[ExplodingRule()],
        )

        assert found == []
        # The skip is still reported: silently skipped must not look checked.
        assert [r.rule_id for r in analyzer.suppression_records] == ["all"]

    def test_raising_rule_does_not_abort_rule_scoped_suppression(
        self, analyze_migration_source
    ) -> None:
        """Naming the rule is enough; the whole-file ``all`` is not required."""
        found, analyzer = analyze_migration_source(
            build_migration(extra="# safe-migrations: ignore-migration SM001"),
            rules=[ExplodingRule()],
        )

        assert found == []
        assert [r.rule_id for r in analyzer.suppression_records] == ["SM001"]


class TestSuppressionAnchoring:
    """Unit-level checks on where a directive is allowed to start."""

    def test_untokenizable_file_falls_back_without_crashing(self, tmp_path) -> None:
        """A syntax error degrades to the anchored line scan, not an exception."""
        path = tmp_path / "broken.py"
        path.write_text(
            "def broken(:\n"
            "# safe-migrations: ignore SM001\n"
            "# # safe-migrations: ignore SM002\n",
            encoding="utf-8",
        )

        result = get_suppressions_from_file(str(path))

        assert result[2].rules == {"SM001"}
        # The commented-out directive stays inert in the fallback path too.
        assert 3 not in result
        # Without a parsable operations list the previous placement rule applies.
        assert result.bindings is None
