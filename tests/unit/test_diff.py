"""Tests for diff mode.

Most tests run real ``git`` in a throwaway repository, so the ``--diff`` and
``--since-commit`` semantics (working tree vs committed range, ACMR filter,
migration-path filter) are exercised end to end.
"""

from __future__ import annotations

import os
import subprocess
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from django_safe_migrations.diff import (
    DiffError,
    _find_git_root,
    get_changed_apps_and_migrations,
    get_changed_migration_files,
    get_committed_apps_and_migrations,
    get_committed_migration_files,
)


def _git(cwd: Path, *args: str) -> str:
    return subprocess.run(
        ["git", *args], cwd=cwd, check=True, capture_output=True, text=True
    ).stdout.strip()


def _write(root: Path, rel: str, text: str = "# migration\n") -> None:
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)


def _commit(root: Path, message: str) -> str:
    _git(root, "add", "-A")
    _git(root, "commit", "-q", "-m", message)
    return _git(root, "rev-parse", "HEAD")


@pytest.fixture
def repo(tmp_path, monkeypatch):
    """Create a git repository on ``main`` with one app and one migration."""
    root = tmp_path.resolve() / "project"
    root.mkdir()
    _git(root, "init", "-q", "-b", "main")
    _git(root, "config", "user.email", "test@example.com")
    _git(root, "config", "user.name", "Test")
    _git(root, "config", "commit.gpgsign", "false")
    _write(root, "myapp/migrations/__init__.py", "")
    _write(root, "myapp/migrations/0001_initial.py")
    _write(root, "myapp/models.py", "# models\n")
    _commit(root, "initial")
    monkeypatch.chdir(root)
    return root


def test_diff_lists_changed_migration_files_only(repo):
    """Added and modified migrations count; other files and non-.py do not."""
    _write(repo, "myapp/migrations/0001_initial.py", "# edited\n")
    _write(repo, "myapp/migrations/0002_add_field.py")
    _write(repo, "myapp/migrations/README.md", "docs\n")
    _write(repo, "myapp/models.py", "# edited\n")
    _write(repo, "myapp/views.py", "# new\n")
    _git(repo, "add", "-A")

    files = get_changed_migration_files("main")

    assert sorted(files) == [
        str(repo / "myapp/migrations/0001_initial.py"),
        str(repo / "myapp/migrations/0002_add_field.py"),
    ]
    assert sorted(get_changed_apps_and_migrations("main")) == [
        ("myapp", "0001_initial"),
        ("myapp", "0002_add_field"),
    ]


def test_diff_with_nothing_changed(repo):
    assert get_changed_migration_files("main") == []


def test_diff_includes_untracked_migrations(repo):
    """--diff includes untracked migrations (regression).

    A migration makemigrations just wrote is untracked until it is added, and
    git diff does not list it, so --diff skipped it.
    """
    _write(repo, "myapp/migrations/0001_initial.py", "# edited\n")
    _write(repo, "myapp/migrations/0002_new.py")
    _write(repo, "myapp/notes.py")
    _write(repo, ".gitignore", "*_ignored.py\n")
    _write(repo, "myapp/migrations/0003_ignored.py")

    assert sorted(get_changed_migration_files("main")) == [
        str(repo / "myapp/migrations/0001_initial.py"),
        str(repo / "myapp/migrations/0002_new.py"),
    ]


def test_diff_against_a_custom_ref(repo):
    _write(repo, "myapp/migrations/0002_add_field.py")
    _commit(repo, "0002")
    _git(repo, "branch", "develop")
    _write(repo, "myapp/migrations/0003_more.py")
    _git(repo, "add", "-A")

    assert get_changed_migration_files("develop") == [
        str(repo / "myapp/migrations/0003_more.py")
    ]


@pytest.mark.parametrize("packages", ["site-packages", "dist-packages"])
def test_diff_skips_untracked_installed_packages(repo, packages):
    """An untracked virtualenv in the repository is not the project (regression).

    git ls-files --others listed its apps' migrations, and --diff analysed them.
    """
    _write(repo, f"venv/lib/python3.12/{packages}/thirdapp/migrations/0002_x.py")
    _write(repo, f"{packages}/otherapp/migrations/0001_initial.py")
    _write(repo, "myapp/migrations/0002_new.py")

    assert get_changed_migration_files("main") == [
        str(repo / "myapp/migrations/0002_new.py")
    ]


def test_since_commit_ignores_the_working_tree(repo):
    base = _git(repo, "rev-parse", "HEAD")
    _write(repo, "myapp/migrations/0002_add_field.py")
    _commit(repo, "0002")
    _write(repo, "myapp/migrations/0003_uncommitted.py")
    _git(repo, "add", "-A")
    _write(repo, "myapp/migrations/0004_untracked.py")

    assert get_committed_migration_files(base) == [
        str(repo / "myapp/migrations/0002_add_field.py")
    ]
    assert get_committed_apps_and_migrations(base) == [("myapp", "0002_add_field")]


def test_since_commit_skips_files_missing_from_disk(repo):
    """A file in the committed range but deleted locally is skipped."""
    base = _git(repo, "rev-parse", "HEAD")
    _write(repo, "myapp/migrations/0002_add_field.py")
    _commit(repo, "0002")
    (repo / "myapp/migrations/0002_add_field.py").unlink()

    assert get_committed_migration_files(base) == []


@pytest.mark.parametrize(
    "call",
    [
        pytest.param(lambda: get_changed_migration_files("no-such-ref"), id="diff"),
        pytest.param(lambda: get_committed_migration_files("deadbeef"), id="since"),
    ],
)
def test_unknown_ref_raises_diff_error(repo, call):
    with pytest.raises(DiffError, match="Could not run git diff"):
        call()


@pytest.mark.parametrize(
    "call,message",
    [
        # A leading '-' would be read as a git option (argument injection).
        pytest.param(
            lambda: get_changed_migration_files("--output=/tmp/evil"),
            "may not start with",
            id="diff_ref_with_dash",
        ),
        pytest.param(
            lambda: get_committed_migration_files("--output=/tmp/evil"),
            "may not start with",
            id="since_ref_with_dash",
        ),
        pytest.param(
            lambda: get_committed_migration_files("   "),
            "non-empty",
            id="since_empty",
        ),
    ],
)
def test_bad_refs_are_rejected_before_running_git(call, message):
    with patch("django_safe_migrations.diff.subprocess.run") as run:
        with pytest.raises(DiffError, match=message):
            call()
    run.assert_not_called()


@pytest.mark.parametrize(
    "error,message",
    [
        (FileNotFoundError("git not found"), "git is not installed"),
        # A git failure without stderr still yields a readable error.
        (subprocess.CalledProcessError(1, "git"), "Could not run git diff"),
    ],
    ids=["no_git_binary", "git_error_without_stderr"],
)
def test_git_failure_raises_diff_error(error, message):
    def run(cmd, **kwargs):
        if "rev-parse" in cmd:
            return MagicMock(stdout="/repo\n")
        raise error

    with patch("django_safe_migrations.diff.subprocess.run", side_effect=run):
        with pytest.raises(DiffError, match=message):
            get_changed_migration_files("main")


def test_find_git_root_inside_a_repo(repo):
    (repo / "myapp").mkdir(exist_ok=True)
    os.chdir(repo / "myapp")
    assert _find_git_root() == str(repo)


@pytest.mark.parametrize(
    "error",
    [subprocess.CalledProcessError(1, "git"), FileNotFoundError("git not found")],
    ids=["not_a_repo", "no_git_binary"],
)
def test_find_git_root_falls_back_to_cwd(error):
    with patch("django_safe_migrations.diff.subprocess.run", side_effect=error):
        assert _find_git_root() == os.getcwd()


def _apps_for(files, app_configs=None):
    """Map ``files`` as if git reported them changed vs ``feature-branch``."""
    with ExitStack() as stack:
        changed = stack.enter_context(
            patch(
                "django_safe_migrations.diff.get_changed_migration_files",
                return_value=files,
            )
        )
        if app_configs is not None:
            stack.enter_context(
                patch(
                    "django_safe_migrations.diff.django_apps.get_app_configs",
                    return_value=app_configs,
                )
            )
        result = get_changed_apps_and_migrations("feature-branch")
    changed.assert_called_once_with("feature-branch")
    return result


def test_file_paths_map_to_app_and_migration():
    files = [
        "/project/myapp/migrations/0002_add_email.py",
        "/project/myapp/migrations/__init__.py",
        "/project/otherapp/migrations/0001_initial.py",
    ]
    assert _apps_for(files) == [
        ("myapp", "0002_add_email"),
        ("otherapp", "0001_initial"),
    ]
    assert _apps_for([]) == []


def test_registered_app_label_wins_over_directory_name(tmp_path):
    app_dir = tmp_path / "billing_app"
    (app_dir / "migrations").mkdir(parents=True)
    config = MagicMock(path=str(app_dir), label="billing")

    files = [str(app_dir / "migrations" / "0001_initial.py")]
    assert _apps_for(files, [config]) == [("billing", "0001_initial")]

    # An app the registry does not know falls back to its directory name.
    files = ["/project/unregistered_app/migrations/0001_initial.py"]
    assert _apps_for(files, []) == [("unregistered_app", "0001_initial")]
