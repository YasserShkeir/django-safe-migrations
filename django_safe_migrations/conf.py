"""Configuration handling for django-safe-migrations.

This module provides a way to configure django-safe-migrations via
Django settings. Add a SAFE_MIGRATIONS dictionary to your settings
to customize behavior.

Example::

    # settings.py
    SAFE_MIGRATIONS = {
        # Disable specific rules
        "DISABLED_RULES": ["SM006", "SM008"],

        # Disable entire categories
        "DISABLED_CATEGORIES": ["reversibility"],

        # Enable only specific categories (whitelist mode)
        # "ENABLED_CATEGORIES": ["destructive", "postgresql"],

        # Change severity levels
        "RULE_SEVERITY": {
            "SM002": "INFO",  # Downgrade to INFO
        },

        # Exclude apps by default
        "EXCLUDED_APPS": ["django_celery_beat", "oauth2_provider"],

        # Fail on warning in addition to errors
        "FAIL_ON_WARNING": False,

        # Per-app rule configuration (applied on top of the global settings)
        "APP_RULES": {
            "legacy_app": {
                "DISABLED_RULES": ["SM001", "SM002"],  # Allow these for legacy
            },
            "new_app": {
                "ENABLED_CATEGORIES": ["high-risk"],  # Only high-risk for new app
            },
        },
    }
"""

from __future__ import annotations

import difflib
import logging
from collections.abc import Iterable, Mapping
from functools import lru_cache
from typing import Any, Optional

from django.conf import settings

from django_safe_migrations._deprecation import deprecated
from django_safe_migrations.rules.base import Severity

logger = logging.getLogger("django_safe_migrations")

# Rule categories for grouping related rules
# Each category maps to a list of rule IDs
RULE_CATEGORIES: dict[str, list[str]] = {
    # Database-specific rules
    "postgresql": [
        "SM005",
        "SM010",
        "SM011",
        "SM012",
        "SM013",
        "SM017",
        "SM018",
        "SM021",
        "SM030",
        "SM031",
        "SM034",
        "SM047",
        "SM056",
    ],
    "mysql": [],  # Currently no MySQL-specific rules
    "sqlite": [],  # Currently no SQLite-specific rules
    # Operation type categories
    "indexes": ["SM010", "SM011", "SM018", "SM021", "SM030"],
    "constraints": [
        "SM009",
        "SM011",
        "SM015",
        "SM017",
        "SM020",
        "SM021",
        "SM040",
        "SM047",
        "SM056",
    ],
    "destructive": ["SM002", "SM003", "SM009", "SM048", "SM050"],
    "relations": ["SM005", "SM023", "SM025"],
    # Safety concern categories
    "locking": [
        "SM004",
        "SM005",
        "SM010",
        "SM011",
        "SM013",
        "SM020",
        "SM021",
        "SM030",
        "SM041",
        "SM047",
        "SM054",
        "SM056",
    ],
    "data-loss": ["SM002", "SM003", "SM009", "SM029", "SM040", "SM048", "SM050"],
    "reversibility": ["SM007", "SM016", "SM017", "SM049"],
    "data-migrations": [
        "SM007",
        "SM008",
        "SM016",
        "SM017",
        "SM022",
        "SM026",
        "SM037",
        "SM038",
    ],
    "security": ["SM024"],
    # Severity-based categories
    "high-risk": [
        "SM001",
        "SM002",
        "SM003",
        "SM010",
        "SM011",
        "SM018",
        "SM020",
        "SM021",
        "SM024",
        "SM027",
        "SM030",
        "SM040",
        "SM042",
        "SM049",
        "SM050",
    ],
    "informational": [
        "SM006",
        "SM014",
        "SM019",
        "SM023",
        "SM031",
        "SM032",
        "SM034",
        "SM035",
        "SM036",
        "SM051",
    ],
    # Feature categories
    "naming": ["SM019"],
    "schema-changes": [
        "SM001",
        "SM002",
        "SM003",
        "SM004",
        "SM006",
        "SM013",
        "SM014",
        "SM020",
        "SM021",
        "SM023",
        "SM027",
        "SM028",
        "SM029",
        "SM033",
        "SM038",
        "SM041",
        "SM042",
        "SM051",
    ],
    "performance": ["SM022", "SM025", "SM026", "SM028", "SM033", "SM041", "SM054"],
}

# Default configuration values
DEFAULTS: dict[str, Any] = {
    "DISABLED_RULES": [],
    "DISABLED_CATEGORIES": [],
    "ENABLED_CATEGORIES": [],  # Empty = all categories enabled
    "ENABLED_RULES": [],  # Empty = all rules enabled
    "RULE_SEVERITY": {},
    "EXCLUDED_APPS": [
        "admin",
        "auth",
        "contenttypes",
        "sessions",
        "messages",
        "staticfiles",
    ],
    "FAIL_ON_WARNING": False,
    "APP_RULES": {},  # Per-app rule configuration
    "EXTRA_RULES": [],  # Custom rule class paths to load
    "DATABASE_VENDOR": None,  # Override auto-detected DB vendor
    "WARNINGS_AS_ERRORS": [],  # Rule IDs whose warnings fail the build
    "BLOCK_UNSAFE": False,  # Block migrate via system check on ERROR issues
    "BASELINE": None,  # Baseline file the BLOCK_UNSAFE check ignores issues from
    "LINT_ON_MAKEMIGRATIONS": True,  # Lint new migrations after makemigrations
}


def _read_pyproject_section(path: str = "pyproject.toml") -> dict[str, Any]:
    """Read ``[tool.django_safe_migrations]`` from a pyproject.toml file.

    Keys are upper-cased to match the ``SAFE_MIGRATIONS`` setting keys
    (e.g. ``disabled_rules`` -> ``DISABLED_RULES``). Returns ``{}`` when the
    file or section is absent, or when no TOML parser is available
    (Python < 3.11 without ``tomli`` installed).
    """
    try:
        import tomllib
    except ModuleNotFoundError:  # Python < 3.11
        try:
            import tomli as tomllib
        except ModuleNotFoundError:
            return {}
    try:
        with open(path, "rb") as fh:
            data = tomllib.load(fh)
    except (FileNotFoundError, OSError, ValueError):
        return {}
    section = data.get("tool", {}).get("django_safe_migrations", {})
    return {str(key).upper(): value for key, value in section.items()}


@lru_cache(maxsize=1)
def load_pyproject_config() -> dict[str, Any]:
    """Load the cached ``[tool.django_safe_migrations]`` pyproject config."""
    return _read_pyproject_section()


def get_config() -> dict[str, Any]:
    """Get the merged configuration from Django settings.

    Returns:
        A dictionary with all configuration values, using defaults
        for any values not specified in settings.
    """
    # ``SAFE_MIGRATIONS = None`` means "no configuration".
    user_config = getattr(settings, "SAFE_MIGRATIONS", None) or {}

    # Precedence: defaults < pyproject.toml < Django settings.
    config = DEFAULTS.copy()
    config.update(load_pyproject_config())
    config.update(user_config)

    return config


def get_database_vendor() -> Optional[str]:
    """Get the configured database-vendor override, or None for auto-detect."""
    vendor = get_config().get("DATABASE_VENDOR")
    return str(vendor) if vendor else None


def get_warnings_as_errors() -> list[str]:
    """Get the list of rule IDs whose warnings should fail the build."""
    value = get_config().get("WARNINGS_AS_ERRORS", [])
    return list(value) if value else []


def get_block_unsafe() -> bool:
    """Get whether a system check should block migrate on ERROR-level issues."""
    return bool(get_config().get("BLOCK_UNSAFE", False))


def get_baseline_path() -> Optional[str]:
    """Get the ``BASELINE`` file path the BLOCK_UNSAFE check honours, or None."""
    value = get_config().get("BASELINE")
    return str(value) if value else None


def get_lint_on_makemigrations() -> bool:
    """Get whether ``makemigrations`` lints the migrations it creates."""
    return bool(get_config().get("LINT_ON_MAKEMIGRATIONS", True))


def get_disabled_rules() -> list[str]:
    """Get list of disabled rule IDs.

    Returns:
        A list of rule IDs to disable (e.g., ["SM006", "SM008"]).
    """
    config = get_config()
    disabled: list[str] = config.get("DISABLED_RULES", [])
    return disabled


def get_enabled_rules() -> list[str]:
    """Get list of enabled rule IDs.

    Rule disablement holds precedence over rule enablement.

    Returns:
        A list of rule IDs to be enabled (e.g., ["SM006", "SM008"]).
    """
    config = get_config()
    enabled: list[str] = config.get("ENABLED_RULES", [])
    return enabled


def get_severity_overrides() -> dict[str, Severity]:
    """Get severity overrides for rules.

    Returns:
        A dictionary mapping rule IDs to Severity levels.
    """
    config = get_config()
    raw_overrides = config.get("RULE_SEVERITY", {})

    overrides: dict[str, Severity] = {}
    for rule_id, value in raw_overrides.items():
        severity = _parse_severity(value)
        if severity is not None:
            overrides[rule_id] = severity
    return overrides


def _parse_severity(value: object) -> Optional[Severity]:
    """Read a RULE_SEVERITY value: a Severity, or its name in any case.

    Args:
        value: The configured value.

    Returns:
        The Severity, or None for anything else (which is then ignored).
    """
    if isinstance(value, Severity):
        return value
    if isinstance(value, str):
        try:
            return Severity(value.lower())
        except ValueError:
            return None
    return None


def get_excluded_apps() -> list[str]:
    """Get list of app labels to exclude from checking.

    Returns:
        A list of app labels to exclude.
    """
    config = get_config()
    excluded: list[str] = config.get("EXCLUDED_APPS", DEFAULTS["EXCLUDED_APPS"])
    return excluded


def get_django_app_labels() -> set[str]:
    """Get the labels of the installed Django apps (``django.contrib.*``).

    Returns:
        A set of app labels, e.g. ``{"auth", "contenttypes", "sites"}``.
    """
    from django.apps import apps

    return {
        app_config.label
        for app_config in apps.get_app_configs()
        if app_config.name.startswith("django.contrib.")
    }


def get_default_excluded_apps() -> set[str]:
    """Get the apps skipped when no exclusion list is given.

    ``EXCLUDED_APPS`` plus every installed Django app (``django.contrib.*``).

    Returns:
        A set of app labels.
    """
    return set(get_excluded_apps()) | get_django_app_labels()


def get_fail_on_warning() -> bool:
    """Get whether to fail on warnings.

    Returns:
        True if warnings should cause failure, False otherwise.
    """
    config = get_config()
    fail_on_warning: bool = config.get("FAIL_ON_WARNING", False)
    return fail_on_warning


def is_rule_disabled(rule_id: str) -> bool:
    """Check if a specific rule is disabled.

    Args:
        rule_id: The rule ID to check (e.g., "SM001").

    Returns:
        True if the rule is disabled, False otherwise.
    """
    return rule_id in get_disabled_rules()


def get_rule_severity(rule_id: str, default: Severity) -> Severity:
    """Get the severity for a rule, considering overrides.

    Args:
        rule_id: The rule ID to check.
        default: The default severity if no override exists.

    Returns:
        The configured severity for the rule.
    """
    overrides = get_severity_overrides()
    return overrides.get(rule_id, default)


def get_disabled_categories() -> list[str]:
    """Get list of disabled category names.

    Returns:
        A list of category names to disable.
    """
    config = get_config()
    disabled: list[str] = config.get("DISABLED_CATEGORIES", [])
    return disabled


def get_enabled_categories() -> list[str]:
    """Get list of enabled category names (whitelist mode).

    If empty, all categories are enabled (except those in DISABLED_CATEGORIES).

    Returns:
        A list of category names to enable (empty = all enabled).
    """
    config = get_config()
    enabled: list[str] = config.get("ENABLED_CATEGORIES", [])
    return enabled


def get_rules_in_category(category: str) -> list[str]:
    """Get all rule IDs in a category.

    Args:
        category: The category name.

    Returns:
        A list of rule IDs in that category.
    """
    return RULE_CATEGORIES.get(category, [])


@deprecated("django_safe_migrations.conf.get_all_categories", "list(RULE_CATEGORIES)")
def get_all_categories() -> list[str]:
    """Get all available category names.

    Returns:
        A list of all category names.
    """
    return list(RULE_CATEGORIES.keys())


def get_rules_from_categories(categories: list[str]) -> set[str]:
    """Get all rule IDs from multiple categories.

    Args:
        categories: List of category names.

    Returns:
        A set of all rule IDs in those categories.
    """
    rules: set[str] = set()
    for category in categories:
        rules.update(get_rules_in_category(category))
    return rules


def is_rule_disabled_by_category(rule_id: str) -> bool:
    """Check if a rule is disabled via category configuration.

    Logic:
    - If ENABLED_CATEGORIES is set, only rules in those categories are enabled
    - Rules in DISABLED_CATEGORIES are always disabled
    - Individual DISABLED_RULES takes precedence

    Args:
        rule_id: The rule ID to check.

    Returns:
        True if the rule should be disabled, False otherwise.
    """
    enabled_categories = get_enabled_categories()
    disabled_categories = get_disabled_categories()

    # If whitelist mode (ENABLED_CATEGORIES is set)
    if enabled_categories:
        enabled_rules = get_rules_from_categories(enabled_categories)
        if rule_id not in enabled_rules:
            logger.debug(
                "Rule %s disabled: not in enabled categories %s",
                rule_id,
                enabled_categories,
            )
            return True

    # Check if rule is in a disabled category
    if disabled_categories:
        disabled_by_category = get_rules_from_categories(disabled_categories)
        if rule_id in disabled_by_category:
            logger.debug(
                "Rule %s disabled: in disabled categories %s",
                rule_id,
                disabled_categories,
            )
            return True

    return False


def is_rule_enabled(rule_id: str) -> bool:
    """Check if a rule is enabled (considering all disable mechanisms).

    This checks:
    1. ENABLED_RULES (allowlist; empty means every rule)
    2. Individual DISABLED_RULES
    3. DISABLED_CATEGORIES
    4. ENABLED_CATEGORIES (whitelist mode)

    Args:
        rule_id: The rule ID to check.

    Returns:
        True if the rule should run, False otherwise.
    """
    # A non-empty ENABLED_RULES switches off every rule it does not list.
    if (enabled_rules := get_enabled_rules()) and rule_id not in enabled_rules:
        return False

    # Check individual disable first
    if is_rule_disabled(rule_id):
        return False

    # Check category-based disable
    if is_rule_disabled_by_category(rule_id):
        return False

    return True


def get_category_for_rule(rule_id: str) -> list[str]:
    """Get all categories that a rule belongs to.

    Args:
        rule_id: The rule ID to check.

    Returns:
        A list of category names the rule belongs to.
    """
    categories = []
    for category, rules in RULE_CATEGORIES.items():
        if rule_id in rules:
            categories.append(category)
    return categories


# -----------------------------------------------------------------------------
# Per-App Configuration
# -----------------------------------------------------------------------------


def get_app_rules_config() -> dict[str, dict[str, Any]]:
    """Get the per-app rules configuration.

    Returns:
        A dictionary mapping app labels to their rule configurations.
    """
    config = get_config()
    app_rules: dict[str, dict[str, Any]] = config.get("APP_RULES", {})
    return app_rules


def get_app_config(app_label: str) -> dict[str, Any]:
    """Get the rule configuration for a specific app.

    Args:
        app_label: The app label (e.g., 'myapp').

    Returns:
        The app-specific configuration, or empty dict if not configured.
    """
    app_rules = get_app_rules_config()
    return app_rules.get(app_label, {})


def is_rule_enabled_for_app(rule_id: str, app_label: str | None = None) -> bool:
    """Check if a rule is enabled for a specific app.

    The rule must pass the app's DISABLED_RULES, DISABLED_CATEGORIES and
    ENABLED_CATEGORIES, then the global settings (:func:`is_rule_enabled`).
    App settings can only switch more rules off; they cannot re-enable a rule
    the global settings switch off.

    Args:
        rule_id: The rule ID to check.
        app_label: The app label. If None, uses global configuration only.

    Returns:
        True if the rule should run for this app, False otherwise.
    """
    # If no app specified, use global configuration
    if app_label is None:
        return is_rule_enabled(rule_id)

    # Get app-specific configuration
    app_config = get_app_config(app_label)

    # If no app-specific config, fall back to global
    if not app_config:
        return is_rule_enabled(rule_id)

    # Check app-specific DISABLED_RULES first
    app_disabled_rules = app_config.get("DISABLED_RULES", [])
    if rule_id in app_disabled_rules:
        logger.debug(
            "Rule %s disabled for app %s: in app DISABLED_RULES",
            rule_id,
            app_label,
        )
        return False

    # Check app-specific category configuration
    app_enabled_categories = app_config.get("ENABLED_CATEGORIES", [])
    app_disabled_categories = app_config.get("DISABLED_CATEGORIES", [])

    # App-level whitelist mode
    if app_enabled_categories:
        enabled_rules = get_rules_from_categories(app_enabled_categories)
        if rule_id not in enabled_rules:
            logger.debug(
                "Rule %s disabled for app %s: not in app ENABLED_CATEGORIES %s",
                rule_id,
                app_label,
                app_enabled_categories,
            )
            return False

    # App-level disabled categories
    if app_disabled_categories:
        disabled_by_category = get_rules_from_categories(app_disabled_categories)
        if rule_id in disabled_by_category:
            logger.debug(
                "Rule %s disabled for app %s: in app DISABLED_CATEGORIES %s",
                rule_id,
                app_label,
                app_disabled_categories,
            )
            return False

    # If app has any configuration but didn't disable this rule,
    # still check global configuration
    return is_rule_enabled(rule_id)


def get_rule_severity_for_app(
    rule_id: str, default: Severity, app_label: str | None = None
) -> Severity:
    """Get the severity for a rule, considering app-specific overrides.

    Args:
        rule_id: The rule ID to check.
        default: The default severity if no override exists.
        app_label: The app label. If None, uses global configuration only.

    Returns:
        The configured severity for the rule.
    """
    # Check app-specific severity first
    if app_label:
        app_config = get_app_config(app_label)
        app_severity = app_config.get("RULE_SEVERITY", {})
        if rule_id in app_severity:
            severity = _parse_severity(app_severity[rule_id])
            if severity is not None:
                return severity

    # Fall back to global severity
    return get_rule_severity(rule_id, default)


# -----------------------------------------------------------------------------
# Configuration Validation
# -----------------------------------------------------------------------------


@deprecated("django_safe_migrations.conf._string_similarity")
def _string_similarity(s1: str, s2: str) -> float:
    """Calculate simple string similarity ratio.

    Uses a basic algorithm comparing character overlap.
    Returns a value between 0 (no similarity) and 1 (identical).
    """
    if not s1 or not s2:
        return 0.0
    s1_lower = s1.lower()
    s2_lower = s2.lower()
    if s1_lower == s2_lower:
        return 1.0

    # Check for prefix match
    min_len = min(len(s1_lower), len(s2_lower))
    prefix_match = 0
    for i in range(min_len):
        if s1_lower[i] == s2_lower[i]:
            prefix_match += 1
        else:
            break

    # Simple character overlap ratio
    set1 = set(s1_lower)
    set2 = set(s2_lower)
    intersection = len(set1 & set2)
    union = len(set1 | set2)

    overlap_ratio = intersection / union if union else 0
    prefix_ratio = prefix_match / max(len(s1_lower), len(s2_lower))

    return (overlap_ratio + prefix_ratio) / 2


def _find_similar(
    name: str, valid_names: set[str], threshold: float = 0.6
) -> str | None:
    """Find the closest valid name, for a "Did you mean" hint.

    Args:
        name: The potentially invalid name.
        valid_names: Set of valid names to compare against.
        threshold: Minimum :class:`difflib.SequenceMatcher` ratio (0-1).

    Returns:
        The most similar valid name, or None if none reaches the threshold.
    """
    matches = difflib.get_close_matches(
        name, sorted(valid_names), n=1, cutoff=threshold
    )
    return matches[0] if matches else None


_LIST_KEYS = (
    "DISABLED_RULES",
    "DISABLED_CATEGORIES",
    "ENABLED_CATEGORIES",
    "ENABLED_RULES",
    "EXCLUDED_APPS",
    "EXTRA_RULES",
    "WARNINGS_AS_ERRORS",
)
_DICT_KEYS = ("RULE_SEVERITY", "APP_RULES")
_APP_KEYS = (
    "DISABLED_RULES",
    "DISABLED_CATEGORIES",
    "ENABLED_CATEGORIES",
    "RULE_SEVERITY",
)


def _unknown(values: Any, valid: set[str], label: str) -> list[str]:
    """Return one warning per value in ``values`` that is not in ``valid``.

    Args:
        values: The configured values.
        valid: The accepted values.
        label: The setting's name in the message (e.g. "rule ID in DISABLED_RULES").
    """
    warnings = []
    for value in values:
        if value not in valid:
            msg = f"Unknown {label}: '{value}'"
            suggestion = _find_similar(str(value), valid)
            if suggestion:
                msg += f". Did you mean '{suggestion}'?"
            warnings.append(msg)
    return warnings


def _wrong_type(config: Any, key: str, label: str) -> Optional[str]:
    """Return a warning if ``config[key]`` has the wrong container type."""
    if key not in config:
        return None
    value = config[key]
    if key in _DICT_KEYS and not isinstance(value, Mapping):
        return f"{label} should be a dict, got {type(value).__name__}"
    if key in _LIST_KEYS and (
        isinstance(value, (str, bytes)) or not isinstance(value, Iterable)
    ):
        return (
            f"{label} should be a list, got {type(value).__name__} ({value!r}); "
            'for example ["SM001", "SM002"]'
        )
    return None


def _severity_warnings(severities: Any, label: str, valid_ids: set[str]) -> list[str]:
    """Check a RULE_SEVERITY mapping: rule IDs and severity values."""
    from django_safe_migrations.reverse import REVERSE_RULE_IDS

    warnings = []
    for rule_id, value in severities.items():
        if rule_id in REVERSE_RULE_IDS:
            warnings.append(
                f"{label} cannot change reverse-safety rules yet: '{rule_id}' is "
                "ignored (DISABLED_RULES can turn it off)"
            )
            continue
        warnings.extend(_unknown([rule_id], valid_ids, f"rule ID in {label}"))
        if _parse_severity(value) is None:
            warnings.append(
                f"Invalid severity in {label} for '{rule_id}': {value!r}. "
                "Use ERROR, WARNING or INFO; it is ignored"
            )
    return warnings


def validate_config() -> list[str]:
    """Validate the SAFE_MIGRATIONS configuration.

    Checks for:
    - Unknown settings (e.g. ``DISABLE_RULES``), at the top level and in
      APP_RULES entries
    - Settings of the wrong type (a string where a list is expected, ...)
    - Invalid rule IDs in DISABLED_RULES, ENABLED_RULES, RULE_SEVERITY and
      WARNINGS_AS_ERRORS
    - Invalid severity values in RULE_SEVERITY
    - Invalid category names in DISABLED_CATEGORIES and ENABLED_CATEGORIES
    - Invalid app configurations in APP_RULES

    Reverse-safety rule IDs (``RV001``...) are valid in DISABLED_RULES and
    WARNINGS_AS_ERRORS.

    Returns:
        A list of warning messages for any invalid configuration values.
        Empty list if configuration is valid.
    """
    # Import here to avoid circular import
    from django_safe_migrations.reverse import REVERSE_RULE_IDS
    from django_safe_migrations.rules import get_all_rule_ids

    warnings: list[str] = []
    raw = getattr(settings, "SAFE_MIGRATIONS", None)
    if raw is not None and not isinstance(raw, Mapping):
        warnings.append(f"SAFE_MIGRATIONS should be a dict, got {type(raw).__name__}")
    config = get_config()

    rule_ids = get_all_rule_ids()
    any_rule_ids = rule_ids | set(REVERSE_RULE_IDS)
    categories = set(RULE_CATEGORIES.keys())

    warnings.extend(
        _unknown([k for k in config if k not in DEFAULTS], set(DEFAULTS), "setting")
    )

    broken = set()
    for key in _LIST_KEYS + _DICT_KEYS:
        problem = _wrong_type(config, key, key)
        if problem:
            warnings.append(problem)
            broken.add(key)

    def values(key: str, default: Any) -> Any:
        return default if key in broken else config.get(key) or default

    warnings.extend(
        _unknown(values("ENABLED_RULES", []), any_rule_ids, "rule ID in ENABLED_RULES")
    )

    warnings.extend(
        _unknown(
            values("DISABLED_RULES", []), any_rule_ids, "rule ID in DISABLED_RULES"
        )
    )
    for key in ("DISABLED_CATEGORIES", "ENABLED_CATEGORIES"):
        warnings.extend(_unknown(values(key, []), categories, f"category in {key}"))
    warnings.extend(
        _severity_warnings(values("RULE_SEVERITY", {}), "RULE_SEVERITY", rule_ids)
    )
    warnings.extend(
        _unknown(
            values("WARNINGS_AS_ERRORS", []),
            any_rule_ids,
            "rule ID in WARNINGS_AS_ERRORS",
        )
    )

    for app_label, app_config in values("APP_RULES", {}).items():
        if not isinstance(app_config, Mapping):
            warnings.append(
                f"APP_RULES['{app_label}'] should be a dictionary, "
                f"got {type(app_config).__name__}"
            )
            continue
        where = f"APP_RULES['{app_label}']"
        warnings.extend(
            _unknown(
                [k for k in app_config if k not in _APP_KEYS],
                set(_APP_KEYS),
                f"setting in {where}",
            )
        )
        app_broken = set()
        for key in _APP_KEYS:
            problem = _wrong_type(app_config, key, f"{where}['{key}']")
            if problem:
                warnings.append(problem)
                app_broken.add(key)

        def app_values(key: str, default: Any) -> Any:
            if key in app_broken:
                return default
            return app_config.get(key) or default

        warnings.extend(
            _unknown(
                app_values("DISABLED_RULES", []),
                any_rule_ids,
                f"rule ID in {where}['DISABLED_RULES']",
            )
        )
        for key in ("DISABLED_CATEGORIES", "ENABLED_CATEGORIES"):
            warnings.extend(
                _unknown(
                    app_values(key, []), categories, f"category in {where}['{key}']"
                )
            )
        warnings.extend(
            _severity_warnings(
                app_values("RULE_SEVERITY", {}), f"{where}['RULE_SEVERITY']", rule_ids
            )
        )

    return warnings


def log_config_warnings() -> None:
    """Validate configuration and log any warnings.

    This function should be called during startup to alert users
    of configuration issues.
    """
    warnings = validate_config()
    for warning in warnings:
        logger.warning("Configuration warning: %s", warning)


# -----------------------------------------------------------------------------
# Custom Rule Plugin System
# -----------------------------------------------------------------------------


def get_extra_rules() -> list[str]:
    """Get extra rule class paths from configuration.

    Returns:
        A list of dotted paths to custom rule classes.
        Example: ["myproject.rules.CustomRule", "another.module.MyRule"]
    """
    config = get_config()
    extra_rules: list[str] = config.get("EXTRA_RULES", [])
    return extra_rules
