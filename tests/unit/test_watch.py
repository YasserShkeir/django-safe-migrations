"""Tests for watch mode."""

from __future__ import annotations

from unittest.mock import MagicMock, patch

import pytest

from django_safe_migrations.watch import MigrationFileHandler


@pytest.mark.parametrize(
    "hook,path,is_directory,called",
    [
        ("on_modified", "/project/myapp/migrations/0002_add_field.py", False, True),
        ("on_modified", "/project/myapp/migrations/", True, False),
        ("on_modified", "/project/myapp/migrations/README.md", False, False),
        ("on_modified", "/project/myapp/models.py", False, False),
        ("on_created", "/project/myapp/migrations/0003_new.py", False, True),
        ("on_created", "/project/myapp/views.py", False, False),
        (
            "on_modified",
            "/deep/nested/path/app/migrations/0001_initial.py",
            False,
            True,
        ),
        ("on_modified", "/project/myapp/migrations/__init__.py", False, True),
    ],
    ids=[
        "migration_modified",
        "directory",
        "non_python_file",
        "python_file_outside_migrations",
        "migration_created",
        "non_migration_created",
        "nested_migration_path",
        "migrations_init",
    ],
)
def test_handler_calls_back_for_migration_files(hook, path, is_directory, called):
    callback = MagicMock()
    event = MagicMock(is_directory=is_directory, src_path=path)

    getattr(MigrationFileHandler(callback=callback), hook)(event)

    assert callback.called is called
    if called:
        callback.assert_called_once()


class TestWatchMigrations:
    """Tests for watch_migrations function."""

    def test_raises_import_error_without_watchdog(self):
        """Test that watch_migrations raises ImportError when watchdog is missing."""
        from django_safe_migrations.watch import watch_migrations

        with patch("django_safe_migrations.watch._HAS_WATCHDOG", False):
            with pytest.raises(ImportError, match="watchdog is required"):
                watch_migrations()


def _watch(*args, runs=2, **options):
    """Run check_migrations --watch with a fake watcher that fires ``runs`` times."""
    from io import StringIO

    from django.core.management import call_command

    def fake_watch(paths=None, callback=None):
        for _ in range(runs):
            callback()

    out, err = StringIO(), StringIO()
    with patch("django_safe_migrations.watch.watch_migrations", fake_watch):
        call_command(
            "check_migrations", *args, watch=True, stdout=out, stderr=err, **options
        )
    return out.getvalue(), err.getvalue()


def test_watch_mode_applies_the_other_options():
    """Regression: --watch ignored every other option (app labels, --format...)."""
    import json

    out, _ = _watch("testapp", format="json", check_reverse=True)

    decoder = json.JSONDecoder()
    text, runs = out.strip(), []
    while text:
        doc, end = decoder.raw_decode(text)
        runs.append(doc)
        text = text[end:].strip()
    # Two runs: the first one's exit 1 (testapp has ERRORs) did not stop it.
    assert len(runs) == 2
    for run in runs:
        assert {i["app_label"] for i in run["issues"]} == {"testapp"}
        assert any(i["rule_id"].startswith("RV") for i in run["issues"])


def test_watch_mode_keeps_going_after_an_error():
    with patch(
        "django_safe_migrations.analyzer.MigrationAnalyzer.analyze_app",
        side_effect=RuntimeError("broken migration"),
    ):
        _, err = _watch("testapp")
    assert err.count("Error during analysis: broken migration") == 2
