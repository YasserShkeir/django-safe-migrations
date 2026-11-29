"""Tests for the SARIF reporter.

Output is validated against the official OASIS SARIF 2.1.0 JSON schema
(``tests/fixtures/sarif-schema-2.1.0.json``, a verbatim copy of
https://raw.githubusercontent.com/oasis-tcs/sarif-spec/master/Schemata/sarif-schema-2.1.0.json).
"""

from __future__ import annotations

import json
import re
from io import StringIO
from pathlib import Path
from urllib.parse import urlparse

import pytest
from django.core.management import call_command

from django_safe_migrations.reporters.sarif import (
    _RULE_DOC_HEADINGS,
    SarifReporter,
    doc_anchor,
)
from django_safe_migrations.rules import ALL_RULES
from django_safe_migrations.rules.base import Issue, Severity

REPO_ROOT = Path(__file__).resolve().parents[2]
SCHEMA_PATH = REPO_ROOT / "tests" / "fixtures" / "sarif-schema-2.1.0.json"


def _sarif(issues, **kwargs):
    stream = StringIO()
    SarifReporter(stream=stream, **kwargs).report(issues)
    return json.loads(stream.getvalue())


def _validate(document):
    jsonschema = pytest.importorskip("jsonschema")
    schema = json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))
    validator = jsonschema.validators.validator_for(schema)(schema)
    errors = sorted(validator.iter_errors(document), key=lambda e: list(e.path))
    assert not errors, [f"{list(e.path)}: {e.message}" for e in errors[:5]]


ISSUES = [
    Issue(
        rule_id="SM001",
        severity=Severity.ERROR,
        operation="AddField(user.email)",
        message="Adding NOT NULL field 'email' without a default",
        suggestion="Add as nullable first, then backfill",
        file_path="myapp/migrations/0002_add_email.py",
        line_number=15,
    ),
    Issue(
        rule_id="SM002",
        severity=Severity.WARNING,
        operation="RemoveField(user.old)",
        message="Dropping column",
        suggestion="Remove code references first",
    ),
    Issue(
        rule_id="RV001",
        severity=Severity.WARNING,
        operation="AddField(user.email)",
        message="Rolling back drops the column",
        file_path="myapp/migrations/0002_add_email.py",
    ),
    Issue(
        rule_id="CUSTOM001",
        severity=Severity.INFO,
        operation="RunPython",
        message="A finding from a rule passed to MigrationAnalyzer(rules=...)",
    ),
]


@pytest.mark.parametrize("issues", [[], ISSUES], ids=["empty", "mixed"])
def test_output_is_valid_sarif(issues):
    _validate(_sarif(issues))


def test_fixture_project_output_is_valid_sarif():
    out = StringIO()
    with pytest.raises(SystemExit):
        call_command(
            "check_migrations",
            "testapp",
            format="sarif",
            database_vendor="postgresql",
            check_reverse=True,
            stdout=out,
            stderr=StringIO(),
        )
    document = json.loads(out.getvalue())
    assert document["runs"][0]["results"]
    _validate(document)


def test_document_structure():
    document = _sarif(ISSUES, tool_version="9.9.9")
    assert document["version"] == "2.1.0"
    assert document["$schema"].endswith("sarif-schema-2.1.0.json")
    (run,) = document["runs"]
    assert run["invocations"] == [{"executionSuccessful": True}]
    driver = run["tool"]["driver"]
    assert (driver["name"], driver["version"]) == ("django-safe-migrations", "9.9.9")

    first, second, rv, custom = run["results"]
    assert first == {
        "ruleId": "SM001",
        "level": "error",
        "message": {"text": "Adding NOT NULL field 'email' without a default"},
        "locations": [
            {
                "physicalLocation": {
                    "artifactLocation": {"uri": "myapp/migrations/0002_add_email.py"},
                    "region": {"startLine": 15},
                }
            }
        ],
        "properties": {"suggestion": "Add as nullable first, then backfill"},
    }
    # No file: no location. The suggestion travels in the property bag
    # (SARIF "fixes" would require artifactChanges).
    assert "locations" not in second
    assert "fixes" not in second
    assert second["properties"] == {"suggestion": "Remove code references first"}
    assert (rv["level"], custom["level"]) == ("warning", "note")


def test_every_result_rule_is_declared():
    """Built-in, RV0xx and unregistered rule IDs all resolve to a rule."""
    run = _sarif(ISSUES)["runs"][0]
    declared = {rule["id"] for rule in run["tool"]["driver"]["rules"]}
    assert {r.rule_id for r in ALL_RULES} <= declared
    assert {"RV001", "RV002", "RV003", "RV004"} <= declared
    assert {result["ruleId"] for result in run["results"]} <= declared


def test_pretty_and_compact_output():
    pretty = StringIO()
    SarifReporter(stream=pretty, pretty=True).report([])
    compact = StringIO()
    SarifReporter(stream=compact, pretty=False).report([])
    assert "\n  " in pretty.getvalue()
    assert "\n  " not in compact.getvalue().strip()


@pytest.mark.parametrize(
    "file_path,uri",
    [
        (
            str(REPO_ROOT / "myapp" / "migrations" / "0001.py"),
            "myapp/migrations/0001.py",
        ),
        ("myapp/migrations/0001.py", "myapp/migrations/0001.py"),
    ],
    ids=["absolute", "relative"],
)
def test_artifact_uri_is_repository_relative(file_path, uri):
    issue = Issue("SM001", Severity.ERROR, "op", "m", file_path=file_path)
    location = _sarif([issue])["runs"][0]["results"][0]["locations"][0]
    artifact = location["physicalLocation"]["artifactLocation"]
    # No uriBaseId: GitHub rejects an undeclared one (the old "%SRCROOT%").
    assert artifact == {"uri": uri}


def test_help_uri_anchors_to_each_rule_section():
    """Each rule's helpUri points at its own heading in docs/rules.md."""
    doc = (REPO_ROOT / "docs" / "rules.md").read_text(encoding="utf-8")
    headings = {doc_anchor(h) for h in re.findall(r"^#+ (.+)$", doc, re.MULTILINE)}
    assert set(_RULE_DOC_HEADINGS) == {r.rule_id for r in ALL_RULES}

    for rule in _sarif([])["runs"][0]["tool"]["driver"]["rules"]:
        parsed = urlparse(rule["helpUri"])
        assert parsed.netloc == "github.com"
        assert parsed.path.endswith("/docs/rules.md")
        assert parsed.fragment in headings, rule["id"]
