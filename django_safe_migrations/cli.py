"""Command-line interface for django-safe-migrations.

This module provides a standalone CLI (``check-migrations``, also the entry of
the shipped pre-commit hook) that runs without ``manage.py``. After setting up
Django it runs the ``check_migrations`` management command with the same
options, so both entry points analyse, report and exit identically.
"""

from __future__ import annotations

import argparse
import os
import sys
from typing import TYPE_CHECKING

from django_safe_migrations.cache import DEFAULT_CACHE_FILE as _DEFAULT_CACHE_FILE

if TYPE_CHECKING:
    from argparse import Namespace


def setup_django() -> bool:
    """Configure Django settings for standalone CLI usage.

    Returns:
        True if Django was set up successfully, False otherwise.
    """
    # Try to configure Django
    settings_module = os.environ.get("DJANGO_SETTINGS_MODULE")

    if not settings_module:
        # Try common settings module names
        for candidate in ["settings", "config.settings", "project.settings"]:
            try:
                os.environ["DJANGO_SETTINGS_MODULE"] = candidate
                import django

                django.setup()
                return True
            except Exception:  # noqa: S110, BLE001  # nosec B112
                # Continue trying other candidates
                continue

        # Reset if none worked
        if "DJANGO_SETTINGS_MODULE" in os.environ:
            del os.environ["DJANGO_SETTINGS_MODULE"]
        return False

    # DJANGO_SETTINGS_MODULE is explicitly set: surface the real error instead
    # of failing silently with a misleading "please set DJANGO_SETTINGS_MODULE".
    try:
        import django

        django.setup()
        return True
    except Exception as exc:  # noqa: BLE001
        print(
            f"Error: failed to configure Django with "
            f"DJANGO_SETTINGS_MODULE='{settings_module}': "
            f"{type(exc).__name__}: {exc}",
            file=sys.stderr,
        )
        return False


def list_rules(output_format: str = "console") -> int:
    """List all available rules.

    Lists both built-in rules and any custom rules configured via EXTRA_RULES.

    Args:
        output_format: Output format ('console' or 'json').

    Returns:
        Exit code (always 0).
    """
    import json as json_module

    from django_safe_migrations.conf import get_category_for_rule
    from django_safe_migrations.rules import ALL_RULES, _load_extra_rules

    # Collect both built-in and custom rules
    all_rule_classes = list(ALL_RULES) + _load_extra_rules()

    rules_data = []
    for rule_cls in all_rule_classes:
        rule = rule_cls()
        categories = get_category_for_rule(rule.rule_id)
        db_vendors = rule.db_vendors if rule.db_vendors else ["all"]

        rules_data.append(
            {
                "rule_id": rule.rule_id,
                "severity": rule.severity.value,
                "description": rule.description,
                "categories": categories,
                "db_vendors": db_vendors,
            }
        )

    if output_format == "json":
        print(json_module.dumps(rules_data, indent=2))
    else:
        # Console table format
        print("Available Rules:")
        print("-" * 80)
        for rule_info in rules_data:
            severity_str = str(rule_info["severity"]).upper()
            categories_str = ", ".join(rule_info["categories"]) or "none"
            db_str = ", ".join(rule_info["db_vendors"])
            print(f"{rule_info['rule_id']} [{severity_str}] {rule_info['description']}")
            print(f"    Categories: {categories_str}")
            print(f"    Databases: {db_str}")
            print()

    return 0


def main(argv: list[str] | None = None) -> int:
    """Run the migration checker CLI.

    Args:
        argv: Command-line arguments. Defaults to sys.argv[1:].

    Returns:
        Exit code (0 for success, 1 for issues found).
    """
    parser = argparse.ArgumentParser(
        description="Check Django migrations for unsafe operations",
        prog="check-migrations",
        epilog="""
Examples:
  %(prog)s                      Check all migrations
  %(prog)s myapp                Check specific app
  %(prog)s --new-only           Check unapplied migrations only
  %(prog)s --format=json        Output as JSON
  %(prog)s --format=gitlab      GitLab Code Quality output
  %(prog)s --list-rules         Show all available rules
  %(prog)s --interactive        Review issues one-by-one
  %(prog)s --diff               Only check changed migrations
  %(prog)s --baseline base.json Exclude baselined issues

Documentation: https://django-safe-migrations.readthedocs.io/
""",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument(
        "app_labels",
        nargs="*",
        help="App labels to check. If empty, checks all apps.",
    )
    parser.add_argument(
        "--format",
        choices=["console", "json", "github", "github-pr", "gitlab", "sarif"],
        default="console",
        help="Output format (default: console)",
    )
    parser.add_argument(
        "--output",
        "-o",
        type=str,
        default=None,
        help="Output file path (defaults to stdout)",
    )
    parser.add_argument(
        "--list-rules",
        action="store_true",
        help="List all available rules and exit",
    )
    parser.add_argument(
        "--fail-on-warning",
        action="store_true",
        help="Exit with error code on warnings (not just errors)",
    )
    parser.add_argument(
        "--new-only",
        action="store_true",
        help="Only check unapplied migrations",
    )
    parser.add_argument(
        "--no-suggestions",
        action="store_true",
        help="Hide fix suggestions in output",
    )
    parser.add_argument(
        "--exclude-apps",
        nargs="*",
        default=[],
        help="Apps to exclude from checking",
    )
    parser.add_argument(
        "--include-django-apps",
        action="store_true",
        help="Include Django's built-in apps (auth, admin, etc.)",
    )
    parser.add_argument(
        "--verbose",
        "-v",
        action="store_true",
        help="Show progress information during analysis",
    )
    parser.add_argument(
        "--interactive",
        "-i",
        action="store_true",
        help="Interactively review each issue",
    )
    parser.add_argument(
        "--diff",
        nargs="?",
        const="main",
        default=None,
        metavar="BASE_REF",
        help="Only check migrations changed since BASE_REF (default: main)",
    )
    parser.add_argument(
        "--since-commit",
        type=str,
        default=None,
        metavar="COMMIT",
        help=(
            "Only check migrations committed in COMMIT..HEAD "
            "(committed changes only; ignores the working tree)"
        ),
    )
    parser.add_argument(
        "--baseline",
        type=str,
        default=None,
        metavar="FILE",
        help="Exclude issues present in baseline file",
    )
    parser.add_argument(
        "--generate-baseline",
        type=str,
        default=None,
        metavar="FILE",
        help="Generate baseline file from current issues and exit",
    )
    parser.add_argument(
        "--watch",
        action="store_true",
        help="Watch migration files for changes and re-run analysis",
    )
    parser.add_argument(
        "--database-vendor",
        choices=["postgresql", "mysql", "sqlite", "mariadb"],
        default=None,
        help="Override the detected database vendor for rule analysis",
    )
    parser.add_argument(
        "--warnings-as-errors",
        type=str,
        default=None,
        metavar="SM002,SM003",
        help="Comma-separated rule IDs whose warnings should fail (exit 1)",
    )
    parser.add_argument(
        "--cache",
        action="store_true",
        help=(
            "Cache analysis results to speed up repeat runs (default file: "
            f"{_DEFAULT_CACHE_FILE})"
        ),
    )
    parser.add_argument(
        "--cache-file",
        type=str,
        default=None,
        metavar="PATH",
        help="Path to the cache file (implies --cache)",
    )
    parser.add_argument(
        "--check-reverse",
        action="store_true",
        help=(
            "Also check each migration's rollback path for destructive "
            "operations (RV0xx issues)"
        ),
    )
    parser.add_argument(
        "--classify-phase",
        action="store_true",
        help=(
            "Classify each migration's deployment phase "
            "(expand/contract/data/mixed) and exit"
        ),
    )

    args: Namespace = parser.parse_args(argv)

    # Handle --list-rules before Django setup (doesn't need full Django)
    if args.list_rules:
        return list_rules(args.format)

    # Setup Django. When DJANGO_SETTINGS_MODULE was explicitly set,
    # setup_django() already reported the underlying error; only show the
    # "please set it" hint when it is genuinely not set.
    if not setup_django():
        if not os.environ.get("DJANGO_SETTINGS_MODULE"):
            print(
                "Error: Could not configure Django. "
                "Please set the DJANGO_SETTINGS_MODULE environment variable.",
                file=sys.stderr,
            )
        return 1

    return _run_command(args)


def _run_command(args: Namespace) -> int:
    """Run ``check_migrations`` with the parsed CLI options.

    Args:
        args: The parsed command-line arguments.

    Returns:
        The command's exit code: 0, 1 for failing issues, 2 for usage errors.
    """
    from django.core.management import call_command
    from django.core.management.base import CommandError

    options = vars(args).copy()
    app_labels = options.pop("app_labels")
    options.pop("list_rules")
    try:
        call_command("check_migrations", *app_labels, **options)
    except SystemExit as exc:
        if exc.code is None:
            return 0
        return exc.code if isinstance(exc.code, int) else 1
    except CommandError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
