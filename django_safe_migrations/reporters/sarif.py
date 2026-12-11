"""SARIF (Static Analysis Results Interchange Format) reporter.

This module outputs issues in SARIF 2.1.0 format, which is compatible
with GitHub Code Scanning and other security tools.

For more information about SARIF:
https://docs.oasis-open.org/sarif/sarif/v2.1.0/sarif-v2.1.0.html
"""

from __future__ import annotations

import json
import os  # noqa: F401 -- kept importable from this module
import re
import sys
from typing import TYPE_CHECKING, Any, TextIO

from django_safe_migrations.reporters.base import BaseReporter
from django_safe_migrations.rules import ALL_RULES

if TYPE_CHECKING:
    from django_safe_migrations.rules.base import Issue, Severity


# SARIF schema version
SARIF_SCHEMA = (
    "https://raw.githubusercontent.com/oasis-tcs/sarif-spec/"
    "master/Schemata/sarif-schema-2.1.0.json"
)
SARIF_VERSION = "2.1.0"

RULES_DOC_URI = (
    "https://github.com/YasserShkeir/django-safe-migrations/blob/main/docs/rules.md"
)

# Heading text of each rule's section in docs/rules.md; the help URI anchors to
# it. tests/unit/test_sarif_reporter.py checks this against the document.
_RULE_DOC_HEADINGS = {
    "SM001": "SM001: NOT NULL Without Default",
    "SM002": "SM002: Unsafe Column Drop",
    "SM003": "SM003: Unsafe Table Drop",
    "SM004": "SM004: Alter Column Type",
    "SM005": "SM005: Foreign Key Validates Existing Rows",
    "SM006": "SM006: Rename Column",
    "SM007": "SM007: RunSQL Without Reverse",
    "SM008": "SM008: Large Data Migration",
    "SM009": "SM009: Adding Unique Constraint",
    "SM010": "SM010: Non-Concurrent Index Creation",
    "SM011": "SM011: Non-Concurrent Unique Constraint",
    "SM012": "SM012: Enum Add Value in Transaction",
    "SM013": "SM013: Alter VARCHAR Length",
    "SM014": "SM014: Rename Model",
    "SM015": "SM015: Alter Unique Together (Deprecated)",
    "SM016": "SM016: RunPython Without Reverse",
    "SM017": "SM017: Adding Check Constraint",
    "SM018": "SM018: Concurrent Index in Atomic Migration",
    "SM019": "SM019: Reserved Keyword Column Name",
    "SM020": "SM020: AlterField to NOT NULL Without Backfill",
    "SM021": "SM021: Adding UNIQUE via AlterField",
    "SM022": "SM022: Expensive Default Callable",
    "SM023": "SM023: Adding ManyToMany Field",
    "SM024": "SM024: SQL Injection Pattern in RunSQL",
    "SM025": "SM025: Foreign Key Without Index",
    "SM026": "SM026: RunPython Without Batching",
    "SM027": "SM027: Missing Merge Migration",
    "SM028": "SM028: prefer_bigint_over_int",
    "SM029": "SM029: drop_not_null",
    "SM030": "SM030: require_concurrent_index_delete",
    "SM031": "SM031: prefer_text_over_varchar",
    "SM032": "SM032: prefer_timestamptz",
    "SM033": "SM033: adding_field_with_default",
    "SM034": "SM034: prefer_identity",
    "SM035": "SM035: require_lock_timeout",
    "SM036": "SM036: prefer_if_exists",
    "SM037": "SM037: direct_model_import_in_runpython",
    "SM038": "SM038: mixed_schema_and_data_operations",
    "SM040": "SM040: volatile_default_with_unique",
    "SM041": "SM041: adding_stored_generated_field",
    "SM042": "SM042: alter_composite_primary_key",
    "SM047": "SM047: constraint_missing_not_valid",
    "SM048": "SM048: truncate_in_runsql",
    "SM049": "SM049: transaction_nesting_in_runsql",
    "SM050": "SM050: drop_database_in_runsql",
    "SM051": "SM051: recommend_db_default",
    "SM054": "SM054: multiple_heavy_ops_same_table",
    "SM056": "SM056: adding_exclusion_constraint",
}
_REVERSE_DOC_HEADING = "Reverse-safety rules (RV0xx)"

# The reverse-safety family (--check-reverse): id -> (name, description, level).
_REVERSE_RULES = {
    "RV001": ("ReverseDropsColumn", "Rollback of AddField drops the column", "warning"),
    "RV002": (
        "ReverseDropsTable",
        "Rollback of CreateModel drops the table",
        "warning",
    ),
    "RV003": ("ReverseDropsIndex", "Rolling back AddIndex drops the index", "note"),
    "RV004": ("ReverseDropsConstraint", "Rolling back AddConstraint drops it", "note"),
}


def doc_anchor(heading: str) -> str:
    """Return the anchor GitHub and MkDocs give a Markdown heading."""
    slug = re.sub(r"[^\w\- ]", "", heading.strip().lower())
    return slug.replace(" ", "-")


def rule_help_uri(rule_id: str) -> str:
    """Return the documentation URL for a rule (its section when known)."""
    if rule_id in _RULE_DOC_HEADINGS:
        return f"{RULES_DOC_URI}#{doc_anchor(_RULE_DOC_HEADINGS[rule_id])}"
    if rule_id in _REVERSE_RULES:
        return f"{RULES_DOC_URI}#{doc_anchor(_REVERSE_DOC_HEADING)}"
    return RULES_DOC_URI


def _severity_to_sarif_level(severity: Severity) -> str:
    """Convert our Severity to SARIF level.

    Args:
        severity: The issue severity.

    Returns:
        SARIF level string: "error", "warning", or "note".
    """
    from django_safe_migrations.rules.base import Severity

    mapping = {
        Severity.ERROR: "error",
        Severity.WARNING: "warning",
        Severity.INFO: "note",
    }
    return mapping.get(severity, "note")


def _get_rule_info() -> dict[str, dict[str, str]]:
    """Get information about every rule a result can reference.

    Built-in rules, ``EXTRA_RULES`` and the ``RV0xx`` reverse-safety family.

    Returns:
        Dictionary mapping rule_id to rule information.
    """
    from django_safe_migrations.rules import _load_extra_rules

    rule_info = {}
    for rule_cls in list(ALL_RULES) + _load_extra_rules():
        rule = rule_cls()
        rule_info[rule.rule_id] = {
            "id": rule.rule_id,
            "name": rule.__class__.__name__,
            "description": rule.description,
            "severity": rule.severity.value,
        }
    for rule_id, (name, description, level) in _REVERSE_RULES.items():
        rule_info[rule_id] = {
            "id": rule_id,
            "name": name,
            "description": description,
            "severity": "info" if level == "note" else level,
        }
    return rule_info


class SarifReporter(BaseReporter):
    """Reporter that outputs issues in SARIF 2.1.0 format.

    SARIF (Static Analysis Results Interchange Format) is a standard
    format for the output of static analysis tools. It's supported by
    GitHub Code Scanning, Azure DevOps, and many other tools.

    Example usage with GitHub Actions:

        ```yaml
        - name: Check migrations
          run: python manage.py check_migrations --format=sarif --output=results.sarif

        - name: Upload SARIF
          uses: github/codeql-action/upload-sarif@v2
          with:
            sarif_file: results.sarif
        ```
    """

    def __init__(
        self,
        stream: TextIO | None = None,
        pretty: bool = True,
        tool_version: str | None = None,
    ):
        """Initialize the SARIF reporter.

        Args:
            stream: Output stream. Defaults to sys.stdout.
            pretty: Whether to pretty-print the JSON.
            tool_version: Version of django-safe-migrations. Auto-detected if None.
        """
        super().__init__(stream or sys.stdout)
        self.pretty = pretty
        self._tool_version = tool_version

    def _relative_uri(self, file_path: str) -> str:
        """Return *file_path* as a forward-slashed, repo-root-relative URI.

        GitHub Code Scanning resolves artifact URIs against the repository
        root, so paths are made relative to the git root (falling back to the
        current working directory). The git root is resolved once and cached.
        """
        return self._relative_path(file_path)

    @property
    def tool_version(self) -> str:
        """Get the tool version."""
        if self._tool_version:
            return self._tool_version
        try:
            from django_safe_migrations import __version__

            return __version__
        except ImportError:
            return "unknown"

    def report(self, issues: list[Issue]) -> str:
        """Generate a SARIF report for the issues.

        Args:
            issues: List of issues to report.

        Returns:
            The SARIF report as a JSON string.
        """
        sarif_data = self._build_sarif(issues)

        if self.pretty:
            output = json.dumps(sarif_data, indent=2)
        else:
            output = json.dumps(sarif_data)

        self.write(output)
        return output

    def _build_sarif(self, issues: list[Issue]) -> dict[str, Any]:
        """Build the complete SARIF structure.

        Args:
            issues: List of issues to include.

        Returns:
            Complete SARIF data structure.
        """
        return {
            "$schema": SARIF_SCHEMA,
            "version": SARIF_VERSION,
            "runs": [self._build_run(issues)],
        }

    def _build_run(self, issues: list[Issue]) -> dict[str, Any]:
        """Build a SARIF run object.

        Args:
            issues: List of issues for this run.

        Returns:
            SARIF run object.
        """
        return {
            "tool": self._build_tool(issues),
            "results": [self._build_result(issue) for issue in issues],
            "invocations": [
                {
                    "executionSuccessful": True,
                }
            ],
        }

    def _build_tool(self, issues: list[Issue] | None = None) -> dict[str, Any]:
        """Build the SARIF tool descriptor.

        Args:
            issues: The reported issues. A rule they reference that is not
                registered (e.g. one passed to ``MigrationAnalyzer(rules=...)``)
                is declared too, so every ``ruleId`` resolves.

        Returns:
            SARIF tool object with driver information.
        """
        rule_info = _get_rule_info()
        for issue in issues or []:
            if issue.rule_id not in rule_info:
                rule_info[issue.rule_id] = {
                    "id": issue.rule_id,
                    "name": issue.rule_id,
                    "description": issue.rule_id,
                    "severity": issue.severity.value,
                }

        rules = [
            {
                "id": info["id"],
                "name": info["name"],
                "shortDescription": {"text": info["description"]},
                "fullDescription": {"text": info["description"]},
                "defaultConfiguration": {
                    "level": _severity_to_sarif_level_from_str(info["severity"]),
                },
                "helpUri": rule_help_uri(info["id"]),
            }
            for info in rule_info.values()
        ]

        return {
            "driver": {
                "name": "django-safe-migrations",
                "version": self.tool_version,
                "informationUri": (
                    "https://github.com/YasserShkeir/django-safe-migrations"
                ),
                "rules": rules,
            }
        }

    def _build_result(self, issue: Issue) -> dict[str, Any]:
        """Build a SARIF result object for an issue.

        Args:
            issue: The issue to convert.

        Returns:
            SARIF result object.
        """
        result: dict[str, Any] = {
            "ruleId": issue.rule_id,
            "level": _severity_to_sarif_level(issue.severity),
            "message": {"text": issue.message},
        }

        # Add location if available
        if issue.file_path:
            # Emit a forward-slashed, repo-root-relative URI. No uriBaseId is
            # set: GitHub Code Scanning resolves relative URIs against the repo
            # root, and an undeclared uriBaseId (the old "%SRCROOT%") is invalid
            # SARIF that GitHub rejects.
            file_uri = self._relative_uri(issue.file_path)

            location: dict[str, Any] = {
                "physicalLocation": {
                    "artifactLocation": {
                        "uri": file_uri,
                    }
                }
            }

            if issue.line_number:
                location["physicalLocation"]["region"] = {
                    "startLine": issue.line_number,
                }

            result["locations"] = [location]

        # The suggestion is advice, not an automated edit. SARIF ``fixes``
        # require ``artifactChanges`` (and GitHub validates uploads), so the
        # text goes in the result's property bag instead.
        if issue.suggestion:
            result["properties"] = {"suggestion": issue.suggestion}

        return result


def _severity_to_sarif_level_from_str(severity_str: str) -> str:
    """Convert severity string to SARIF level.

    Args:
        severity_str: Severity as string ("error", "warning", "info").

    Returns:
        SARIF level string.
    """
    mapping = {
        "error": "error",
        "warning": "warning",
        "info": "note",
    }
    return mapping.get(severity_str, "note")
