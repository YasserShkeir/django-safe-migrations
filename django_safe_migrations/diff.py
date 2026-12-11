"""Diff mode for checking only changed migration files.

Uses ``git diff`` to detect migration files that have changed since
a given base branch, then only analyses those migrations.

Usage::

    python manage.py check_migrations --diff
    python manage.py check_migrations --diff main
"""

from __future__ import annotations

import logging
import os
import subprocess  # nosec B404
from pathlib import Path

from django.apps import apps as django_apps

logger = logging.getLogger("django_safe_migrations")

# ``git diff`` arguments that list added, copied, modified and renamed files.
_DIFF_NAMES = ["diff", "--name-only", "--diff-filter=ACMR"]

# Directories of installed packages. A virtualenv inside the repository is often
# untracked without being ignored, and its apps' migrations are not the project's.
_INSTALLED_PACKAGE_DIRS = frozenset({"site-packages", "dist-packages"})


class DiffError(Exception):
    """Raised when git diff fails (e.g. invalid branch/ref)."""

    pass


def _git_migration_files(git_args: list[str], git_root: str) -> list[str]:
    """Run a ``git`` command that lists paths and return the migration files.

    Keeps Python files under any ``migrations/`` directory that exist on disk.

    Args:
        git_args: The ``git`` subcommand and its arguments.
        git_root: The repository root; the command runs there, and the paths it
            prints are relative to it.

    Returns:
        List of absolute paths to migration files.

    Raises:
        DiffError: If git fails or is absent.
    """
    try:
        result = subprocess.run(  # nosec B603 B607
            ["git", *git_args],
            capture_output=True,
            text=True,
            check=True,
            cwd=git_root,
        )
    except subprocess.CalledProcessError as e:
        msg = f"Could not run git {' '.join(git_args)}: {e}"
        if e.stderr:
            msg += f"\ngit stderr: {e.stderr.strip()}"
        logger.error(msg)
        raise DiffError(msg) from e
    except FileNotFoundError as e:
        msg = f"git is not installed or not found: {e}"
        logger.error(msg)
        raise DiffError(msg) from e

    changed: list[str] = []
    for line in result.stdout.strip().splitlines():
        line = line.strip()
        if not line:
            continue
        # Only migration Python files
        if "/migrations/" in line and line.endswith(".py"):
            abs_path = os.path.join(git_root, line)
            if os.path.exists(abs_path):
                changed.append(abs_path)

    return changed


def _reject_option_ref(ref: str) -> None:
    """Raise DiffError if git would read *ref* as an option.

    Guards against argument injection, e.g. ``--output=<file>`` which would
    make git write to an arbitrary path. A leading dash is never valid in a
    branch, tag or commit.

    Raises:
        DiffError: If the ref starts with ``-``.
    """
    if ref.startswith("-"):
        raise DiffError(f"Invalid git ref '{ref}': refs may not start with '-'.")


def get_changed_migration_files(base_ref: str = "main") -> list[str]:
    """Get migration files changed since *base_ref* (vs the working tree).

    Uses ``git diff --name-only`` to find Python files under any
    ``migrations/`` directory that have been added or modified relative to
    *base_ref*, including uncommitted working-tree changes, plus the untracked
    ones (``git diff`` lists tracked files only, and a migration that
    ``makemigrations`` just wrote is untracked until it is added). Untracked
    files under a ``site-packages`` or ``dist-packages`` directory are skipped.

    Args:
        base_ref: Git ref to diff against (branch, tag, or commit).

    Returns:
        List of absolute paths to changed migration files.

    Raises:
        DiffError: If the git ref does not exist or git command fails.
    """
    _reject_option_ref(base_ref)
    git_root = _find_git_root()
    changed = _git_migration_files([*_DIFF_NAMES, base_ref], git_root)
    untracked = _git_migration_files(
        ["ls-files", "--others", "--exclude-standard", "--", "*/migrations/*.py"],
        git_root,
    )
    changed += [
        path
        for path in untracked
        if _INSTALLED_PACKAGE_DIRS.isdisjoint(Path(path).relative_to(git_root).parts)
    ]
    logger.debug("Found %d changed migration file(s) since %s", len(changed), base_ref)
    return changed


def get_committed_migration_files(since_commit: str) -> list[str]:
    """Get migration files committed since *since_commit* (excludes working tree).

    Unlike :func:`get_changed_migration_files`, this diffs the committed range
    ``<since_commit>..HEAD`` so that uncommitted edits are ignored. This suits
    incremental CI ("lint only what was committed since the last green build").

    Args:
        since_commit: Git commit/ref marking the lower bound (exclusive).

    Returns:
        List of absolute paths to migration files changed in the range.

    Raises:
        DiffError: If *since_commit* is empty/invalid or git command fails.
    """
    if not since_commit or not since_commit.strip():
        raise DiffError("--since-commit requires a non-empty commit/ref.")
    _reject_option_ref(since_commit)
    changed = _git_migration_files(
        [*_DIFF_NAMES, f"{since_commit}..HEAD"], _find_git_root()
    )
    logger.debug(
        "Found %d migration file(s) committed since %s", len(changed), since_commit
    )
    return changed


def _files_to_app_migrations(files: list[str]) -> list[tuple[str, str]]:
    """Map changed migration file paths to (app_label, migration_name) pairs.

    The app label is resolved via Django's app registry so that apps whose
    ``AppConfig.label`` differs from their package directory name are handled
    correctly.

    Args:
        files: Absolute paths to changed migration files.

    Returns:
        List of (app_label, migration_name) tuples (``__init__`` skipped).
    """
    result: list[tuple[str, str]] = []

    # Map resolved app package paths to their registered labels once. Using the
    # registry label (rather than assuming directory name == label) handles
    # custom ``AppConfig.label`` values; resolving paths makes the lookup robust
    # to symlinks / non-normalized roots, and building the dict once keeps this
    # O(files) instead of O(files x app_configs).
    path_to_label = {
        Path(app_config.path).resolve(): app_config.label
        for app_config in django_apps.get_app_configs()
    }

    for filepath in files:
        path = Path(filepath)
        # Expected: .../app_name/migrations/0001_initial.py
        migration_name = path.stem  # e.g. "0001_initial"
        if migration_name == "__init__":
            continue

        migrations_dir = path.parent  # .../app_name/migrations/
        app_dir = migrations_dir.parent  # .../app_name/

        app_label = path_to_label.get(app_dir.resolve(), app_dir.name)

        result.append((app_label, migration_name))

    logger.debug("Changed migrations: %s", result)
    return result


def get_changed_apps_and_migrations(
    base_ref: str = "main",
) -> list[tuple[str, str]]:
    """Get (app_label, migration_name) pairs for migrations changed vs *base_ref*.

    Includes uncommitted working-tree changes (mirrors ``--diff``).

    Args:
        base_ref: Git ref to diff against.

    Returns:
        List of (app_label, migration_name) tuples.
    """
    return _files_to_app_migrations(get_changed_migration_files(base_ref))


def get_committed_apps_and_migrations(
    since_commit: str,
) -> list[tuple[str, str]]:
    """Get (app_label, migration_name) pairs for migrations committed since a ref.

    Diffs the committed range ``<since_commit>..HEAD``; uncommitted edits are
    ignored (mirrors ``--since-commit``).

    Args:
        since_commit: Git commit/ref marking the lower bound (exclusive).

    Returns:
        List of (app_label, migration_name) tuples.
    """
    return _files_to_app_migrations(get_committed_migration_files(since_commit))


def _find_git_root() -> str:
    """Find the git repository root directory.

    Returns:
        Absolute path to the git root, or cwd if not in a git repo.
    """
    try:
        result = subprocess.run(  # nosec B603 B607
            ["git", "rev-parse", "--show-toplevel"],
            capture_output=True,
            text=True,
            check=True,
        )
        return result.stdout.strip()
    except (subprocess.CalledProcessError, FileNotFoundError):
        return os.getcwd()
