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
