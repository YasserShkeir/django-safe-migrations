"""Tests for the configuration module."""

from __future__ import annotations

import logging
from unittest.mock import patch

import pytest
from django.test import override_settings

from django_safe_migrations import conf
from django_safe_migrations.conf import (
    DEFAULTS,
    RULE_CATEGORIES,
    get_app_config,
    get_app_rules_config,
    get_config,
    get_database_vendor,
    get_disabled_categories,
    get_disabled_rules,
    get_enabled_categories,
    get_enabled_rules,
    get_excluded_apps,
    get_extra_rules,
    get_fail_on_warning,
    get_rule_severity,
    get_rule_severity_for_app,
    get_rules_from_categories,
    get_severity_overrides,
    get_warnings_as_errors,
    is_rule_disabled,
    is_rule_disabled_by_category,
    is_rule_enabled,
    is_rule_enabled_for_app,
    log_config_warnings,
    validate_config,
)
from django_safe_migrations.rules.base import Severity


def test_get_config_defaults_when_setting_missing():
    with patch("django_safe_migrations.conf.settings") as mock_settings:
        del mock_settings.SAFE_MIGRATIONS

        config = get_config()

    assert config["DISABLED_RULES"] == []
    assert config["RULE_SEVERITY"] == {}
    assert "admin" in config["EXCLUDED_APPS"]
    assert config["FAIL_ON_WARNING"] is False


@override_settings(
    SAFE_MIGRATIONS={"DISABLED_RULES": ["SM006"], "FAIL_ON_WARNING": True}
)
def test_get_config_merges_user_settings_with_defaults():
    config = get_config()
    assert config["DISABLED_RULES"] == ["SM006"]
    assert config["FAIL_ON_WARNING"] is True
    assert config["RULE_SEVERITY"] == {}


DJANGO_APPS = object()  # EXCLUDED_APPS defaults to Django's own apps

# (getter, setting key, a configured value, the default when unset)
GETTERS = [
    (get_disabled_rules, "DISABLED_RULES", ["SM006", "SM008"], []),
    (get_excluded_apps, "EXCLUDED_APPS", ["myapp", "otherapp"], DJANGO_APPS),
    (get_fail_on_warning, "FAIL_ON_WARNING", True, False),
    (get_disabled_categories, "DISABLED_CATEGORIES", ["reversibility"], []),
    (get_enabled_categories, "ENABLED_CATEGORIES", ["high-risk", "destructive"], []),
    (get_app_rules_config, "APP_RULES", {"myapp": {"DISABLED_RULES": ["SM1"]}}, {}),
    (get_extra_rules, "EXTRA_RULES", ["myproject.rules.CustomRule"], []),
    (get_database_vendor, "DATABASE_VENDOR", "mysql", None),
    (get_warnings_as_errors, "WARNINGS_AS_ERRORS", ["SM002"], []),
]


@pytest.mark.parametrize(
    "getter,key,value,default", GETTERS, ids=[g[0].__name__ for g in GETTERS]
)
def test_getter(getter, key, value, default):
    with override_settings(SAFE_MIGRATIONS={key: value}):
        assert getter() == value
    with override_settings(SAFE_MIGRATIONS={}):
        if default is DJANGO_APPS:
            assert {"admin", "auth", "contenttypes"} <= set(getter())
        else:
            assert getter() == default


@override_settings(
    SAFE_MIGRATIONS={
        "APP_RULES": {
            "myapp": {"DISABLED_RULES": ["SM001"], "RULE_SEVERITY": {"SM003": "INFO"}},
            "empty": {},
        }
    }
)
def test_get_app_config():
    assert get_app_config("myapp") == {
        "DISABLED_RULES": ["SM001"],
        "RULE_SEVERITY": {"SM003": "INFO"},
    }
    assert get_app_config("empty") == {}
    assert get_app_config("unconfigured_app") == {}


@pytest.mark.parametrize(
    "config,rule_id,disabled",
    [
        ({"DISABLED_RULES": ["SM006"]}, "SM001", False),
        ({"DISABLED_RULES": ["SM006", "SM008"]}, "SM006", True),
        ({"DISABLED_RULES": ["SM006", "SM008"]}, "SM008", True),
        # Rule IDs are case-sensitive.
        ({"DISABLED_RULES": ["sm001"]}, "SM001", False),
    ],
)
def test_is_rule_disabled(config, rule_id, disabled):
    with override_settings(SAFE_MIGRATIONS=config):
        assert is_rule_disabled(rule_id) is disabled


@pytest.mark.parametrize(
    "raw,expected",
    [
        ({}, {}),
        (
            {"SM002": "info", "SM006": "WARNING", "SM003": "Error"},
            {
                "SM002": Severity.INFO,
                "SM006": Severity.WARNING,
                "SM003": Severity.ERROR,
            },
        ),
        ({"SM001": Severity.INFO}, {"SM001": Severity.INFO}),
        # An unknown string is ignored, so the rule keeps its default.
        ({"SM001": "low"}, {}),
    ],
)
def test_get_severity_overrides(raw, expected):
    with override_settings(SAFE_MIGRATIONS={"RULE_SEVERITY": raw}):
        assert get_severity_overrides() == expected


@pytest.mark.parametrize(
    "raw,rule_id,default,expected",
    [
        ({}, "SM001", Severity.ERROR, Severity.ERROR),
        ({"SM002": "info"}, "SM002", Severity.WARNING, Severity.INFO),
        ({"SM001": "low"}, "SM001", Severity.ERROR, Severity.ERROR),
    ],
)
def test_get_rule_severity(raw, rule_id, default, expected):
    with override_settings(SAFE_MIGRATIONS={"RULE_SEVERITY": raw}):
        assert get_rule_severity(rule_id, default) == expected


@pytest.mark.parametrize(
    "categories",
    [[], ["indexes"], ["indexes", "destructive"], ["postgresql", "indexes"]],
)
def test_get_rules_from_categories_is_the_union(categories):
    expected = {rule for c in categories for rule in RULE_CATEGORIES[c]}
    assert get_rules_from_categories(categories) == expected


# (SAFE_MIGRATIONS, app label or None, rule, enabled?). SM010 is in
# "indexes"; SM001 is not.
WHITELIST = {"ENABLED_CATEGORIES": ["indexes"]}
NO_INDEXES = {"DISABLED_CATEGORIES": ["indexes"]}
LEGACY = {"APP_RULES": {"legacy": {"DISABLED_RULES": ["SM001", "SM002"]}}}
STRICT = {"APP_RULES": {"strict": WHITELIST}}
RELAXED = {"APP_RULES": {"relaxed": NO_INDEXES}}
BOTH = {
    "DISABLED_RULES": ["SM005"],
    "APP_RULES": {"myapp": {"DISABLED_RULES": ["SM001"]}},
}
ENABLEMENT = [
    ({}, None, "SM001", True),
    ({"DISABLED_RULES": ["SM001"]}, None, "SM001", False),
    (NO_INDEXES, None, "SM010", False),
    (NO_INDEXES, None, "SM001", True),
    (WHITELIST, None, "SM001", False),
    (WHITELIST, None, "SM010", True),
    # An individual disable beats an enabled category.
    ({"DISABLED_RULES": ["SM010"], **WHITELIST}, None, "SM010", False),
    # Unconfigured or empty app config: the global settings apply.
    ({"DISABLED_RULES": ["SM001"], "APP_RULES": {}}, "other", "SM001", False),
    ({"APP_RULES": {"myapp": {}}}, "myapp", "SM001", True),
    (LEGACY, "legacy", "SM001", False),
    (LEGACY, "legacy", "SM003", True),
    (STRICT, "strict", "SM010", True),
    (STRICT, "strict", "SM001", False),
    (RELAXED, "relaxed", "SM010", False),
    (RELAXED, "relaxed", "SM001", True),
    # Global disables still apply next to the app's own.
    (BOTH, "myapp", "SM005", False),
    (BOTH, "myapp", "SM001", False),
    (BOTH, "myapp", "SM002", True),
]


@pytest.mark.parametrize("config,app_label,rule_id,enabled", ENABLEMENT)
def test_rule_enablement(config, app_label, rule_id, enabled):
    with override_settings(SAFE_MIGRATIONS=config):
        assert is_rule_enabled_for_app(rule_id, app_label) is enabled
        if app_label is None:
            assert is_rule_enabled(rule_id) is enabled


@pytest.mark.parametrize(
    "config,rule_id,disabled",
    [
        ({}, "SM001", False),
        ({"DISABLED_CATEGORIES": ["indexes"]}, "SM010", True),
        ({"DISABLED_CATEGORIES": ["indexes"]}, "SM001", False),
        ({"ENABLED_CATEGORIES": ["indexes"]}, "SM001", True),
        ({"ENABLED_CATEGORIES": ["indexes"]}, "SM010", False),
    ],
)
def test_is_rule_disabled_by_category(config, rule_id, disabled):
    with override_settings(SAFE_MIGRATIONS=config):
        assert is_rule_disabled_by_category(rule_id) is disabled


@pytest.mark.parametrize(
    "config,app_label,expected",
    [
        ({}, "myapp", Severity.ERROR),
        ({"RULE_SEVERITY": {"SM001": "INFO"}}, "myapp", Severity.INFO),
        ({"RULE_SEVERITY": {"SM001": "INFO"}}, None, Severity.INFO),
        (
            {"APP_RULES": {"myapp": {"RULE_SEVERITY": {"SM001": "WARNING"}}}},
            "myapp",
            Severity.WARNING,
        ),
        # The app override beats the global one; other apps keep the global.
        (
            {
                "RULE_SEVERITY": {"SM001": "WARNING"},
                "APP_RULES": {"legacy": {"RULE_SEVERITY": {"SM001": "INFO"}}},
            },
            "legacy",
            Severity.INFO,
        ),
        (
            {
                "RULE_SEVERITY": {"SM001": "WARNING"},
                "APP_RULES": {"legacy": {"RULE_SEVERITY": {"SM001": "INFO"}}},
            },
            "other",
            Severity.WARNING,
        ),
    ],
)
def test_get_rule_severity_for_app(config, app_label, expected):
    with override_settings(SAFE_MIGRATIONS=config):
        assert get_rule_severity_for_app("SM001", Severity.ERROR, app_label) == expected


# (SAFE_MIGRATIONS, one tuple of required substrings per expected warning)
VALIDATION = [
    pytest.param(
        {"DISABLED_RULES": ["SM001", "SM002"], "DISABLED_CATEGORIES": ["indexes"]},
        [],
        id="valid",
    ),
    pytest.param(
        {"ENABLED_RULES": ["SM001", "SM002"]},
        [],
        id="valid_enabled_rules",
    ),
    pytest.param(
        {
            "DISABLED_RULES": ["SM001", "SM002"],
            "DISABLED_CATEGORIES": ["indexes", "postgresql"],
            "ENABLED_CATEGORIES": [],
            "RULE_SEVERITY": {"SM003": "INFO", "SM004": "WARNING"},
            "APP_RULES": {
                "myapp": {
                    "DISABLED_RULES": ["SM005"],
                    "RULE_SEVERITY": {"SM006": "INFO"},
                }
            },
            "EXCLUDED_APPS": ["admin", "auth"],
            "FAIL_ON_WARNING": True,
            "EXTRA_RULES": [],
            "DATABASE_VENDOR": "postgresql",
            "WARNINGS_AS_ERRORS": ["SM002", "RV001"],
            "BLOCK_UNSAFE": True,
            "BASELINE": ".migration-baseline.json",
            "LINT_ON_MAKEMIGRATIONS": False,
        },
        [],
        id="valid_every_key",
    ),
    pytest.param({"DISABLED_RULES": ["RV001"]}, [], id="reverse_rule_disabled"),
    pytest.param(
        {"DISABLE_RULES": ["SM001"]},
        [("setting", "DISABLE_RULES", "did you mean 'DISABLED_RULES'")],
        id="unknown_setting",
    ),
    pytest.param(
        {"ENABLE_RULES": ["SM001"]},
        [("setting", "ENABLE_RULES", "did you mean 'ENABLED_RULES'")],
        id="unknown_enabled_setting",
    ),
    pytest.param(
        {"DISABLED_RULES": "SM0010"},
        [("DISABLED_RULES", "should be a list", "'SM0010'")],
        id="string_instead_of_list",
    ),
    pytest.param(
        {"RULE_SEVERITY": ["SM001"]},
        [("RULE_SEVERITY", "should be a dict")],
        id="list_instead_of_dict",
    ),
    pytest.param(
        {"RULE_SEVERITY": {"SM001": "low"}},
        [("invalid severity", "SM001", "'low'")],
        id="invalid_severity",
    ),
    pytest.param(
        {"RULE_SEVERITY": {"RV001": "INFO"}},
        [("RV001", "reverse-safety", "ignored")],
        id="reverse_rule_severity",
    ),
    pytest.param(
        {"WARNINGS_AS_ERRORS": ["SM999"]},
        [("SM999", "WARNINGS_AS_ERRORS")],
        id="unknown_rule_in_warnings_as_errors",
    ),
    pytest.param(
        {"APP_RULES": {"myapp": {"DISABLE_RULES": ["SM001"]}}},
        [("DISABLE_RULES", "myapp", "did you mean 'DISABLED_RULES'")],
        id="app_unknown_setting",
    ),
    pytest.param(
        {"APP_RULES": {"myapp": {"RULE_SEVERITY": {"SM001": "fatal"}}}},
        [("invalid severity", "myapp", "'fatal'")],
        id="app_invalid_severity",
    ),
    pytest.param(
        {"APP_RULES": {"myapp": {"DISABLED_RULES": "SM001"}}},
        [("myapp", "DISABLED_RULES", "should be a list")],
        id="app_string_instead_of_list",
    ),
    pytest.param(
        {"DISABLED_RULES": ["SM999"]}, [("SM999", "DISABLED_RULES")], id="unknown_rule"
    ),
    pytest.param({"DISABLED_RULES": ["SM00"]}, [("Did you mean",)], id="typo"),
    pytest.param(
        {"DISABLED_CATEGORIES": ["nonexistent_category"]},
        [("nonexistent_category", "DISABLED_CATEGORIES")],
        id="unknown_disabled_category",
    ),
    pytest.param(
        {"ENABLED_CATEGORIES": ["bad_category"]},
        [("bad_category", "ENABLED_CATEGORIES")],
        id="unknown_enabled_category",
    ),
    pytest.param(
        {"RULE_SEVERITY": {"SM999": "INFO"}},
        [("SM999", "RULE_SEVERITY")],
        id="unknown_rule_in_severity",
    ),
    pytest.param(
        {"APP_RULES": {"myapp": {"DISABLED_RULES": ["SM999"]}}},
        [("SM999", "myapp")],
        id="app_unknown_rule",
    ),
    pytest.param(
        {"APP_RULES": {"myapp": {"DISABLED_CATEGORIES": ["bad_category"]}}},
        [("bad_category", "myapp")],
        id="app_unknown_category",
    ),
    pytest.param(
        {"APP_RULES": {"myapp": ["SM001"]}},
        [("myapp", "dictionary")],
        id="app_config_not_a_dict",
    ),
    pytest.param(
        {
            "ENABLED_RULES": ["SM000", "SM898"],
            "DISABLED_RULES": ["SM999", "SM888"],
            "DISABLED_CATEGORIES": ["bad1", "bad2"],
        },
        [
            ("SM000",),
            ("SM898",),
            ("SM999",),
            ("SM888",),
            ("bad1",),
            ("bad2",),
        ],
        id="several_errors",
    ),
    pytest.param(
        {"DISABLED_RULES": ["SM001", "", "SM002"]}, [("''",)], id="empty_rule_id"
    ),
    pytest.param(
        {"ENABLED_RULES": ["SM001", "", "SM002"]},
        [("''",)],
        id="empty_rule_id_in_enabled_rules",
    ),
    pytest.param(
        {"APP_RULES": {"myapp": {"ENABLED_RULES": ["SM001"]}}},
        [("ENABLED_RULES", "myapp")],
        id="enabled_rules_is_global_only",
    ),
]


@pytest.mark.parametrize("config,expected", VALIDATION)
def test_validate_config(config, expected):
    with override_settings(SAFE_MIGRATIONS=config):
        warnings = validate_config()
    assert len(warnings) == len(expected), warnings
    remaining = [w.lower() for w in warnings]
    for parts in expected:
        match = next(w for w in remaining if all(p.lower() in w for p in parts))
        remaining.remove(match)


@pytest.mark.parametrize("value", [None, {}])
def test_safe_migrations_none_means_no_configuration(value):
    """Regression: ``SAFE_MIGRATIONS = None`` raised TypeError."""
    with override_settings(SAFE_MIGRATIONS=value):
        assert get_config() == DEFAULTS
        assert validate_config() == []


def test_safe_migrations_not_a_dict_warns():
    with override_settings(SAFE_MIGRATIONS=[("DISABLED_RULES", ["SM001"])]):
        assert any("should be a dict" in w for w in validate_config())


@override_settings(SAFE_MIGRATIONS={"DISABLED_RULES": ["SM999"]})
def test_log_config_warnings(caplog):
    with caplog.at_level(logging.WARNING, logger="django_safe_migrations.conf"):
        log_config_warnings()
    assert any("SM999" in r.getMessage() for r in caplog.records)


def test_read_pyproject_section(tmp_path):
    """A [tool.django_safe_migrations] section is parsed and upper-cased."""
    f = tmp_path / "pyproject.toml"
    f.write_text(
        "[tool.django_safe_migrations]\n"
        'disabled_rules = ["SM006"]\n'
        'database_vendor = "postgresql"\n'
    )
    assert conf._read_pyproject_section(str(f)) == {
        "DISABLED_RULES": ["SM006"],
        "DATABASE_VENDOR": "postgresql",
    }


def test_read_pyproject_missing():
    assert conf._read_pyproject_section("/no/such/pyproject.toml") == {}


def test_settings_win_over_pyproject(monkeypatch):
    monkeypatch.setattr(
        conf,
        "load_pyproject_config",
        lambda: {"DISABLED_RULES": ["SM006"], "DATABASE_VENDOR": "mysql"},
    )
    with override_settings(SAFE_MIGRATIONS={"DATABASE_VENDOR": "postgresql"}):
        cfg = conf.get_config()
    assert cfg["DATABASE_VENDOR"] == "postgresql"  # settings win
    assert cfg["DISABLED_RULES"] == ["SM006"]  # pyproject-only key kept


def test_get_enabled_returns_empty_by_default():
    """Test returns none when setting not specified."""
    with patch("django_safe_migrations.conf.settings") as mock_settings:
        mock_settings.SAFE_MIGRATIONS = {}

        result = get_enabled_rules()

        assert result == []


def test_get_enabled_returns_enabled_rules_from_settings():
    """Test returns enabled rules from settings."""
    with patch("django_safe_migrations.conf.settings") as mock_settings:
        mock_settings.SAFE_MIGRATIONS = {
            "ENABLED_RULES": ["SM006", "SM008"],
        }

        result = get_enabled_rules()

        assert result == ["SM006", "SM008"]
