"""Inline suppression comment parsing for django-safe-migrations.

This module provides functionality to parse inline suppression comments
in migration files, allowing developers to suppress specific warnings
on a per-operation or whole-migration basis.

Supported formats:
    # safe-migrations: ignore SM001
    # safe-migrations: ignore SM001, SM002
    # safe-migrations: ignore SM001 SM002
    # safe-migrations: ignore SM001 -- intentional cleanup
    # safe-migrations: ignore all
    # safe-migrations: ignore RV001 -- rollback reviewed
    # safe-migrations: ignore MY001 -- a custom (EXTRA_RULES) rule
    # safe-migrations: ignore-migration SM038 -- schema/data mix reviewed

A rule ID is letters followed by three digits. IDs are separated by commas
or spaces, and the whole comment must be the directive: anything after the
IDs other than a ``-- reason`` makes the comment malformed. A malformed
directive suppresses nothing and is logged as a warning, so a typo such as
``ignore SM0010`` or ``ignore-migrations`` cannot silently disable (or
silently fail to disable) a check.

Where a directive counts
------------------------
A directive is honoured **only** when it is a real Python comment and the
directive starts at the very beginning of that comment. Concretely:

- Comments are located with :mod:`tokenize`, so the phrase is ignored inside
  docstrings, ``RunSQL`` string literals and any other string.
- The pattern is matched *anchored* to the start of the comment token, so a
  commented-out directive (``# # safe-migrations: ...``) or the phrase quoted
  in prose (``# never write `# safe-migrations: ignore all` here``) does not
  fire.

This matters because ``ignore-migration`` silences a rule for the whole file:
an accidental match anywhere would turn the entire migration into a blind
spot. When a file cannot be tokenised (syntax error), parsing degrades to an
anchored raw-line scan of the untokenisable tail rather than crashing.

Which operation an ``ignore`` directive covers
----------------------------------------------
An operation-scoped directive covers exactly one operation:

- a comment on the first line of an operation covers that operation;
- otherwise, the first operation that starts after the directive, provided
  only blank lines and comments lie between them.

The ``operations = [`` line itself may sit between a directive and the first
operation. A directive that matches neither rule (for example one placed
inside an operation's arguments) covers nothing and is logged as a warning.
When the file's ``operations`` list cannot be located, the previous placement
rule is used instead: the operation's own line or the one or two lines above
it.

Transition from the 0.7 reading
-------------------------------
Until 0.9.0, an operation is also silenced where the 0.7 reader would have
silenced it: an ``ignore`` comment on the operation's line or one of the two
lines above it, parsed with the old prefix-only pattern (``SM`` IDs, anything
after them ignored). When only that lenient reading silences a rule, the rule
stays silenced and a warning names the directive, the operation and the
corrected form. ``ignore-migration`` (new in this release) is read strictly
only, and an ID followed by more digits (``SM0010``) never counts as ``SM001``.

A rule covered by a directive is **skipped, not run-and-filtered**: whatever
the rule would have done (including raising) must not affect a migration the
author already silenced. Each skipped check is recorded as a
:class:`SuppressionRecord` by the analyzer and reported, so a clean run never
hides a skipped check.
"""

from __future__ import annotations

import ast
import io
import logging
import os
import re
import tokenize
from dataclasses import dataclass
from enum import Enum, unique
from typing import TYPE_CHECKING, Any, Iterable, Optional

logger = logging.getLogger("django_safe_migrations")

if TYPE_CHECKING:
    from django.db.migrations import Migration

# Pattern to match suppression comments.
#
# Matched with ``.match()`` against an isolated comment token (text starting at
# the comment's own ``#``) -- never ``.search()`` against a raw source line.
# The leading ``#`` therefore anchors the directive to the start of the
# comment, which is what rejects ``# # safe-migrations: ...`` and prose
# mentions.
_RULE_ID = r"[A-Z]+\d{3}"

SUPPRESSION_PATTERN = re.compile(
    r"#\s*safe-migrations:\s*"
    r"(?P<action>ignore-migration|ignore)\s+"
    rf"(?P<rules>all|{_RULE_ID}(?:(?:\s*,\s*|\s+){_RULE_ID})*)"
    r"\s*(?:--\s*(?P<reason>.*))?$",
    re.IGNORECASE,
)

# A comment that starts like a directive. When it does not parse as one, it is
# reported as malformed instead of being silently ignored.
DIRECTIVE_PREFIX = re.compile(r"#\s*safe-migrations:", re.IGNORECASE)

# The 0.7 ``ignore`` pattern: no end anchor, SM IDs only. Kept for one release
# so directives it accepted keep working (with a warning). Unlike 0.7, an ID
# followed by another digit does not match (``SM0010`` is not ``SM001``).
LENIENT_PATTERN = re.compile(
    r"#\s*safe-migrations:\s*ignore\s+"
    r"(?P<rules>all|SM\d{3}(?!\d)(?:\s*,\s*SM\d{3}(?!\d))*)"
    r"(?:\s*--\s*(?P<reason>.*))?",
    re.IGNORECASE,
)

#: The release from which only the strict reading applies.
STRICT_FROM = "0.9.0"

# Cheap pre-filter for :func:`_parse_source`. Every directive SUPPRESSION_PATTERN
# can match contains this literal, so a file without it cannot hold one and does
# not need tokenising -- which is the expensive part of parsing, and is otherwise
# paid for every migration file on every run.
DIRECTIVE_HINT = re.compile(r"safe-migrations:", re.IGNORECASE)


@unique
class SuppressionScope(Enum):
    """Scope where a suppression applies."""

    OPERATION = "operation"
    MIGRATION = "migration"


@dataclass
class Suppression:
    """Represents a suppression comment.

    Attributes:
        rules: Set of rule IDs to suppress, or {"all"} for all rules.
        reason: Optional reason for the suppression.
        line_number: Line number where the suppression was found.
        scope: Suppression scope.
    """

    rules: set[str]
    reason: Optional[str]
    line_number: int
    scope: SuppressionScope = SuppressionScope.OPERATION

    def suppresses(self, rule_id: str) -> bool:
        """Check if this suppression applies to a rule.

        Args:
            rule_id: The rule ID to check.

        Returns:
            True if this suppression covers the rule.
        """
        return "all" in self.rules or rule_id.upper() in self.rules

    def report_rule_id(self, rule_id: str) -> str:
        """Return the label to report for a check this directive silenced.

        A blanket ``all`` directive covers every rule in the suite. Since a
        suppressed rule is never run, reporting it per rule would emit one
        line for each rule in the suite; ``all`` says the same thing once.

        Args:
            rule_id: The rule that was not run.

        Returns:
            ``"all"`` for a blanket directive, else ``rule_id``.
        """
        return "all" if "all" in self.rules else rule_id


@dataclass
class SuppressionRecord:
    """One check that a suppression comment silenced.

    A suppressed rule is skipped, not run-and-filtered, so this names the
    check that did not run rather than a confirmed finding. A blanket
    directive is recorded once as ``all`` (see
    :meth:`Suppression.report_rule_id`) instead of once per rule.

    Attributes:
        rule_id: The rule that was not run, or ``"all"``.
        scope: Whether the directive was operation- or migration-scoped.
        line_number: Line of the suppression comment itself.
        reason: The ``--`` reason from the comment, if any.
        file_path: Migration file the suppression lives in.
        app_label: App the migration belongs to.
        migration_name: Migration the suppression applies to.
        operation_line: For an operation-scoped directive, the first line of
            the operation it silenced. Records are kept per (directive,
            operation), so the count in the report is the number of checks
            that did not run.
    """

    rule_id: str
    scope: SuppressionScope
    line_number: int
    reason: Optional[str] = None
    file_path: Optional[str] = None
    app_label: Optional[str] = None
    migration_name: Optional[str] = None
    operation_line: Optional[int] = None

    def _key(self) -> tuple[str, str, int, str, int]:
        """Return the identity used to collapse duplicate records."""
        return (
            self.file_path or "",
            self.rule_id,
            self.line_number,
            self.scope.value,
            self.operation_line or 0,
        )

    def format(self) -> str:
        """Return a single human-readable audit line for this record."""
        location = self.file_path or ""
        if self.app_label and self.migration_name:
            label = f"{self.app_label}/{self.migration_name}"
            location = f"{location} ({label})" if location else label
        parts = [
            (
                f"{location}:{self.line_number}"
                if location
                else f"line {self.line_number}"
            ),
            self.rule_id,
            f"[{self.scope.value}]",
        ]
        if self.operation_line is not None and self.operation_line != self.line_number:
            parts.append(f"(operation on line {self.operation_line})")
        line = " ".join(parts)
        if self.reason:
            line = f"{line} -- {self.reason}"
        return line


@dataclass
class LenientDirective:
    """An ``ignore`` comment as the 0.7 reader understood it.

    Attributes:
        suppression: The rules and reason the lenient reading found.
        text: The comment as written.
        malformed: Whether the strict reading rejects the comment.
        corrected: The strict form with the lenient meaning.
    """

    suppression: Suppression
    text: str
    malformed: bool
    corrected: str


def format_suppression_report(records: Iterable[SuppressionRecord]) -> str:
    """Render suppression records as an auditable, deterministic block.

    Args:
        records: Records collected during analysis.

    Returns:
        A multi-line string, or ``""`` when nothing was suppressed.
    """
    unique_records: dict[tuple[str, str, int, str, int], SuppressionRecord] = {}
    for record in records:
        unique_records.setdefault(record._key(), record)

    if not unique_records:
        return ""

    ordered = [unique_records[key] for key in sorted(unique_records)]
    lines = [f"Suppressed {len(ordered)} check(s) via inline comments:"]
    lines.extend(f"  {record.format()}" for record in ordered)
    return "\n".join(lines)


def _known_rule_ids() -> set[str]:
    """Return every rule ID a directive may name.

    Built-in and ``EXTRA_RULES`` IDs, plus the ``RV0xx`` reverse-safety IDs.
    """
    from django_safe_migrations.reverse import REVERSE_RULE_IDS
    from django_safe_migrations.rules import ALL_RULES, get_all_rule_ids

    try:
        rule_ids = get_all_rule_ids()
    except Exception:  # noqa: BLE001 -- e.g. settings not configured
        rule_ids = {rule.rule_id for rule in ALL_RULES}
    return rule_ids | REVERSE_RULE_IDS


def _where(origin: Optional[str], line_number: int) -> str:
    return f"{origin}:{line_number}" if origin else f"Line {line_number}"


def _parse_comment_token(
    comment: str,
    line_number: int,
    origin: Optional[str] = None,
    warn_malformed: bool = True,
) -> Optional[Suppression]:
    """Parse an isolated comment token for a suppression directive.

    Args:
        comment: The comment text, starting at its own ``#``.
        line_number: The line number in the file.
        origin: The file the comment comes from, for warnings.
        warn_malformed: Warn when the comment looks like a directive but
            parses under neither the strict nor the lenient reading.

    Returns:
        A Suppression object if the comment *is* a directive, None otherwise.
    """
    # Anchored at both ends: the directive must be the whole comment, not
    # something the comment merely mentions or has commented out.
    text = comment.strip()
    match = SUPPRESSION_PATTERN.match(text)
    if not match:
        if (
            warn_malformed
            and DIRECTIVE_PREFIX.match(text)
            and not LENIENT_PATTERN.match(text)
        ):
            logger.warning(
                "%s: malformed safe-migrations directive %r suppresses nothing. "
                "Expected '# safe-migrations: ignore|ignore-migration "
                "<RULE_ID>[, <RULE_ID>...] [-- reason]' or '... ignore all'.",
                _where(origin, line_number),
                text,
            )
        return None

    rules_str = match.group("rules")
    reason = match.group("reason")
    action = match.group("action").lower()
    scope = (
        SuppressionScope.MIGRATION
        if action == "ignore-migration"
        else SuppressionScope.OPERATION
    )

    if rules_str.lower() == "all":
        rules = {"all"}
    else:
        # Comma- or space-separated rule IDs.
        rules = {r.upper() for r in re.split(r"[\s,]+", rules_str) if r}

        unknown = rules - _known_rule_ids()
        if unknown:
            logger.warning(
                "%s: suppression references unknown rule(s): %s",
                _where(origin, line_number),
                ", ".join(sorted(unknown)),
            )

    return Suppression(
        rules=rules,
        reason=reason.strip() if reason else None,
        line_number=line_number,
        scope=scope,
    )


def parse_suppression_comment(line: str, line_number: int) -> Optional[Suppression]:
    """Parse a single raw source line for a suppression comment.

    The directive must begin at the start of the line's comment, so a
    commented-out directive or a directive quoted inside prose is not honoured.
    This is the string-unaware fallback; :func:`get_suppressions_from_file`
    tokenises instead, which additionally ignores directives inside string
    literals.

    Args:
        line: The line of code to parse.
        line_number: The line number in the file.

    Returns:
        A Suppression object if found, None otherwise.
    """
    comment_start = line.find("#")
    if comment_start == -1:
        return None
    return _parse_comment_token(line[comment_start:], line_number)


def _parse_lenient(
    comment: str, line_number: int, strict: Optional[Suppression]
) -> Optional[LenientDirective]:
    """Read a comment the way the 0.7 reader did, for the transition.

    Args:
        comment: The comment text, starting at its own ``#``.
        line_number: The line number in the file.
        strict: The strict reading of the same comment, if any.

    Returns:
        The lenient reading of an ``ignore`` comment, or None.
    """
    text = comment.strip()
    match = LENIENT_PATTERN.match(text)
    if not match:
        return None
    rules_str = match.group("rules")
    if rules_str.lower() == "all":
        rules = {"all"}
    else:
        rules = {r.strip().upper() for r in rules_str.split(",")}
    reason = match.group("reason")
    suppression = Suppression(
        rules=rules,
        reason=reason.strip() if reason else None,
        line_number=line_number,
        scope=SuppressionScope.OPERATION,
    )

    rest = text[match.end() :]
    if rest and text[match.end() - 1].isalnum() and rest[0].isalnum():
        # The match stopped inside a word ("all" of "allowed"): keep the word.
        word_start = match.start("rules") + len(rules_str)
        while word_start > match.start("rules") and text[word_start - 1].isalnum():
            word_start -= 1
        rest = text[word_start:]
    rest = rest.strip().lstrip("#").strip()
    ids = "all" if rules == {"all"} else ", ".join(sorted(rules))
    corrected = f"# safe-migrations: ignore {ids}"
    explanation = " ".join(part for part in (suppression.reason, rest) if part)
    if explanation:
        corrected += f" -- {explanation}"

    return LenientDirective(
        suppression=suppression,
        text=text,
        malformed=strict is None,
        corrected=corrected,
    )


class SuppressionMap(dict[int, Suppression]):
    """Directives by line number, plus the operation each ``ignore`` covers.

    A ``dict[int, Suppression]`` subclass, so existing callers keep working.
    ``bindings`` maps the line of each operation-scoped directive to the first
    line of the one operation it covers; it is ``None`` when the file's
    ``operations`` list could not be located, in which case the previous
    line-offset rule applies.
    """

    bindings: Optional[dict[int, int]] = None
    #: Where each directive-like comment sits: the operation it would cover
    #: under the strict placement rule (None when it covers none).
    placement: Optional[dict[int, Optional[int]]] = None
    #: The 0.7 reading of each ``ignore`` comment, honoured until 0.9.0.
    lenient: Optional[dict[int, LenientDirective]] = None

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        """Create an empty map (or one filled like a ``dict``)."""
        super().__init__(*args, **kwargs)
        self._warned: set[tuple[int, int]] = set()


_NON_CODE_TOKENS = {
    tokenize.COMMENT,
    tokenize.NL,
    tokenize.NEWLINE,
    tokenize.INDENT,
    tokenize.DEDENT,
    tokenize.ENCODING,
    tokenize.ENDMARKER,
}


def _tokenize_comments(
    source: str,
) -> tuple[dict[int, str], Optional[int], set[int]]:
    """Extract real comment tokens, and the lines holding code, from source.

    Args:
        source: The file's source text.

    Returns:
        A ``(comments, tokenized_through, code_lines)`` triple. ``comments``
        maps line numbers to comment token text. ``tokenized_through`` is
        ``None`` when the whole file tokenised cleanly, otherwise the last line
        the tokenizer managed to reach (lines past it need the raw-line
        fallback). ``code_lines`` holds every line with a non-comment token.
    """
    comments: dict[int, str] = {}
    code_lines: set[int] = set()
    last_line = 0
    try:
        readline = io.StringIO(source).readline
        for token in tokenize.generate_tokens(readline):
            last_line = max(last_line, token.end[0])
            if token.type == tokenize.COMMENT:
                comments[token.start[0]] = token.string
            elif token.type not in _NON_CODE_TOKENS:
                code_lines.update(range(token.start[0], token.end[0] + 1))
    except (tokenize.TokenError, IndentationError, SyntaxError, ValueError) as exc:
        # A migration that does not tokenise is broken anyway; degrade to the
        # anchored line scan for the tail rather than losing every directive.
        logger.debug("Tokenizing failed (%s); falling back to line scan", exc)
        return comments, last_line, code_lines
    return comments, None, code_lines


def _operation_start_lines(source: str) -> Optional[tuple[list[int], int]]:
    """Locate the entries of ``Migration.operations``.

    Mirrors how the analyzer locates operations
    (:func:`django_safe_migrations.utils.get_operation_line_number`).

    Args:
        source: The file's source text.

    Returns:
        ``(first line of each operation, line of the operations assignment)``,
        or None when the list cannot be found.
    """
    try:
        tree = ast.parse(source)
    except (SyntaxError, ValueError):
        return None
    for node in ast.walk(tree):
        if isinstance(node, ast.ClassDef) and node.name == "Migration":
            for item in node.body:
                if not isinstance(item, ast.Assign):
                    continue
                if any(
                    isinstance(t, ast.Name) and t.id == "operations"
                    for t in item.targets
                ) and isinstance(item.value, ast.List):
                    starts = [element.lineno for element in item.value.elts]
                    return starts, item.lineno
    return None


def _place_directives(
    lines: Iterable[int],
    operation_lines: list[int],
    list_line: int,
    code_lines: set[int],
) -> dict[int, Optional[int]]:
    """Find the one operation each directive line covers (strict placement).

    Args:
        lines: Lines holding ``ignore`` directives.
        operation_lines: First line of each operation, in file order.
        list_line: The ``operations = [`` line. It may sit between a directive
            and the first operation, which keeps a directive written just above
            the list covering the first operation, as it always has.
        code_lines: Lines that hold code (not just comments or whitespace).

    Returns:
        ``{directive line: operation first line, or None}``.
    """
    starts = sorted(set(operation_lines))
    opaque = code_lines - {list_line}
    placement: dict[int, Optional[int]] = {}
    for line in lines:
        if line in starts:
            # Trailing comment on the operation's first line.
            placement[line] = line
            continue
        following = next((start for start in starts if start > line), None)
        if following is not None and not any(
            between in opaque for between in range(line + 1, following)
        ):
            placement[line] = following
        else:
            placement[line] = None
    return placement


def _lenient_window(line: int, operation_lines: list[int]) -> list[int]:
    """Operations the 0.7 rule reaches from a directive: its line or 2 below."""
    return [start for start in operation_lines if 0 <= start - line <= 2]


def _warn_directives(
    suppressions: SuppressionMap,
    operation_lines: list[int],
    origin: Optional[str],
) -> None:
    """Warn, at parse time, about ``ignore`` comments that silence nothing.

    A comment the lenient reading still applies to some operation is warned
    about when it is applied (see :func:`find_operation_suppression`).
    """
    placement = suppressions.placement or {}
    lenient = suppressions.lenient or {}
    for line in sorted(placement):
        if _lenient_window(line, operation_lines) and line in lenient:
            continue
        strict = suppressions.get(line)
        if strict is not None:
            if placement[line] is None:
                logger.warning(
                    "%s: 'ignore' directive is not on or directly above an "
                    "operation, so it suppresses nothing. Put it on the "
                    "operation's first line or on its own line just above "
                    "the operation.",
                    _where(origin, line),
                )
        elif line in lenient:
            logger.warning(
                "%s: malformed safe-migrations directive %r suppresses nothing. "
                "Write %r.",
                _where(origin, line),
                lenient[line].text,
                lenient[line].corrected,
            )


def _parse_source(source: str, origin: Optional[str] = None) -> SuppressionMap:
    """Collect suppressions from source text.

    Args:
        source: The file's source text.
        origin: The file the source comes from, for warnings.

    Returns:
        A :class:`SuppressionMap` of line numbers to Suppression objects.
    """
    suppressions = SuppressionMap()

    # Skip the tokenizer entirely when the file cannot contain a directive.
    # Purely a shortcut: the literal is a necessary part of every match, so
    # this can only skip files that would have yielded nothing.
    if not DIRECTIVE_HINT.search(source):
        return suppressions

    lenient: dict[int, LenientDirective] = {}

    def read(comment: str, line_number: int) -> None:
        strict = _parse_comment_token(comment, line_number, origin)
        if strict:
            suppressions[line_number] = strict
        reading = _parse_lenient(comment, line_number, strict)
        if reading is not None:
            lenient[line_number] = reading

    comments, tokenized_through, code_lines = _tokenize_comments(source)
    for line_number, comment in comments.items():
        read(comment, line_number)

    if tokenized_through is not None:
        for line_number, line in enumerate(source.splitlines(), start=1):
            if line_number <= tokenized_through:
                continue
            comment_start = line.find("#")
            if comment_start != -1:
                read(line[comment_start:], line_number)

    suppressions.lenient = lenient

    located = _operation_start_lines(source)
    if located is not None and tokenized_through is None:
        operation_lines, list_line = located
        directive_lines = set(lenient) | {
            line
            for line, suppression in suppressions.items()
            if suppression.scope is SuppressionScope.OPERATION
        }
        suppressions.placement = _place_directives(
            directive_lines, operation_lines, list_line, code_lines
        )
        suppressions.bindings = {
            line: bound
            for line, bound in suppressions.placement.items()
            if bound is not None
            and line in suppressions
            and suppressions[line].scope is SuppressionScope.OPERATION
        }
        _warn_directives(suppressions, operation_lines, origin)

    return suppressions


def get_suppressions_for_migration(migration: Migration) -> SuppressionMap:
    """Get all suppression comments from a migration file.

    Args:
        migration: A Django migration instance.

    Returns:
        A dictionary mapping line numbers to Suppression objects.
    """
    from django_safe_migrations.utils import get_migration_file_path

    file_path = get_migration_file_path(migration)
    if not file_path or not os.path.exists(file_path):
        return SuppressionMap()

    return get_suppressions_from_file(file_path)


def get_suppressions_from_file(file_path: str) -> SuppressionMap:
    """Get all suppression comments from a file.

    Args:
        file_path: Path to the migration file.

    Returns:
        A dictionary mapping line numbers to Suppression objects.
    """
    try:
        with open(file_path, "r", encoding="utf-8") as f:
            source = f.read()
    except (OSError, UnicodeDecodeError):
        return SuppressionMap()

    return _parse_source(source, origin=file_path)


def find_operation_suppression(
    file_path: Optional[str],
    operation_line: Optional[int],
    rule_id: str,
    suppressions: Optional[dict[int, Suppression]] = None,
    lenient: bool = True,
) -> Optional[Suppression]:
    """Return the operation-scoped suppression covering a rule, if any.

    Each ``ignore`` directive covers exactly one operation: the one whose first
    line carries it, or else the first operation below it with only blank lines
    and comments in between (see the module docstring). When ``suppressions``
    carries no bindings (a plain dict, or a file whose ``operations`` list
    could not be located), the previous rule applies: a directive on the
    operation's line or on one of the two lines above it.

    Until 0.9.0, a rule the strict reading leaves unsuppressed is still
    suppressed where the 0.7 reading would have suppressed it, with a warning
    (see :class:`LenientDirective`).

    Args:
        file_path: Path to the migration file.
        operation_line: Line number of the operation.
        rule_id: The rule ID to check.
        suppressions: Pre-parsed suppressions (optional, for performance).
        lenient: Also apply the 0.7 reading (the default during the
            transition). The reverse-safety pass, which 0.7 never suppressed,
            passes ``False``.

    Returns:
        The matching Suppression, or None.
    """
    if operation_line is None:
        return None
    if suppressions is None:
        if not file_path:
            return None
        suppressions = get_suppressions_from_file(file_path)

    bindings = getattr(suppressions, "bindings", None)
    if bindings is not None:
        candidates = sorted(
            line for line, bound in bindings.items() if bound == operation_line
        )
    else:
        candidates = [operation_line + offset for offset in (0, -1, -2)]

    for line in candidates:
        candidate = suppressions.get(line)
        if (
            candidate is not None
            and candidate.scope is SuppressionScope.OPERATION
            and candidate.suppresses(rule_id)
        ):
            return candidate

    readings: Optional[dict[int, LenientDirective]] = (
        getattr(suppressions, "lenient", None) if lenient else None
    )
    if not readings:
        return None
    for line in (operation_line, operation_line - 1, operation_line - 2):
        reading = readings.get(line)
        if reading is not None and reading.suppression.suppresses(rule_id):
            _warn_lenient(suppressions, reading, operation_line, file_path)
            return reading.suppression
    return None


def _warn_lenient(
    suppressions: dict[int, Suppression],
    reading: LenientDirective,
    operation_line: int,
    origin: Optional[str],
) -> None:
    """Warn (once per directive and operation) that only 0.7 rules apply."""
    line = reading.suppression.line_number
    warned = getattr(suppressions, "_warned", None)
    if warned is not None:
        if (line, operation_line) in warned:
            return
        warned.add((line, operation_line))

    problems = []
    if reading.malformed:
        problems.append(
            f"{reading.text!r} is not a valid directive (write "
            f"{reading.corrected!r})"
        )
    placement = getattr(suppressions, "placement", None) or {}
    if line in placement and placement[line] != operation_line:
        covered = placement[line]
        problems.append(
            "by its position it covers "
            + (f"the operation on line {covered}" if covered else "no operation")
            + f", not the one on line {operation_line} (to keep silencing that "
            "operation, move the directive onto its first line or the line "
            "just above it)"
        )
    if not problems:  # e.g. no operations list: only the grammar differs
        problems.append(f"{reading.text!r} is read leniently")
    rules = sorted(reading.suppression.rules)
    logger.warning(
        "%s: %s. It still suppresses %s on the operation on line %d in this "
        "release; from %s it will not.",
        _where(origin, line),
        "; ".join(problems),
        ", ".join(rules),
        operation_line,
        STRICT_FROM,
    )


def is_operation_suppressed(
    file_path: str,
    operation_line: int,
    rule_id: str,
    suppressions: Optional[dict[int, Suppression]] = None,
) -> bool:
    """Check if an operation is suppressed for a specific rule.

    Args:
        file_path: Path to the migration file.
        operation_line: Line number of the operation.
        rule_id: The rule ID to check.
        suppressions: Pre-parsed suppressions (optional, for performance).

    Returns:
        True if the operation is suppressed for this rule.
    """
    return (
        find_operation_suppression(file_path, operation_line, rule_id, suppressions)
        is not None
    )


def find_migration_suppression(
    rule_id: str,
    suppressions: dict[int, Suppression],
) -> Optional[Suppression]:
    """Return the migration-scoped suppression covering a rule, if any.

    Args:
        rule_id: The rule ID to check.
        suppressions: Pre-parsed suppressions for the migration file.

    Returns:
        The matching Suppression, or None.
    """
    for line_number in sorted(suppressions):
        candidate = suppressions[line_number]
        if candidate.scope is SuppressionScope.MIGRATION and candidate.suppresses(
            rule_id
        ):
            return candidate
    return None


def is_migration_suppressed(
    rule_id: str,
    suppressions: dict[int, Suppression],
) -> bool:
    """Check if a migration is suppressed for a specific rule.

    Args:
        rule_id: The rule ID to check.
        suppressions: Pre-parsed suppressions for the migration file.

    Returns:
        True if any migration-level suppression covers the rule.
    """
    return find_migration_suppression(rule_id, suppressions) is not None


def find_suppression(
    rule_id: str,
    suppressions: dict[int, Suppression],
    file_path: Optional[str] = None,
    operation_line: Optional[int] = None,
    lenient: bool = True,
) -> Optional[Suppression]:
    """Return whichever suppression silences ``rule_id`` here, if any.

    Migration-scoped directives win because they cover the whole file; an
    operation-scoped directive only applies next to its operation.

    Args:
        rule_id: The rule ID to check.
        suppressions: Pre-parsed suppressions for the migration file.
        file_path: Path to the migration file.
        operation_line: Line number of the operation, if operation-scoped
            suppression should also be considered.
        lenient: Also apply the 0.7 reading of ``ignore`` comments (see
            :func:`find_operation_suppression`).

    Returns:
        The matching Suppression, or None.
    """
    migration_level = find_migration_suppression(rule_id, suppressions)
    if migration_level is not None:
        return migration_level
    return find_operation_suppression(
        file_path, operation_line, rule_id, suppressions, lenient=lenient
    )


def get_suppression_reason(
    file_path: str,
    operation_line: int,
    rule_id: str,
    suppressions: Optional[dict[int, Suppression]] = None,
) -> Optional[str]:
    """Get the reason for a suppression, if any.

    Args:
        file_path: Path to the migration file.
        operation_line: Line number of the operation.
        rule_id: The rule ID to check.
        suppressions: Pre-parsed suppressions (optional, for performance).

    Returns:
        The suppression reason if found, None otherwise.
    """
    suppression = find_operation_suppression(
        file_path, operation_line, rule_id, suppressions
    )
    return suppression.reason if suppression else None
