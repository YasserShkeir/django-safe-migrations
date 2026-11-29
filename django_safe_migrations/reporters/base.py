"""Base reporter class."""

from __future__ import annotations

import os
from abc import ABC, abstractmethod
from typing import TYPE_CHECKING, Optional, TextIO

if TYPE_CHECKING:
    from django_safe_migrations.rules.base import Issue


class BaseReporter(ABC):
    """Base class for all reporters.

    Reporters are responsible for formatting and outputting issues
    found during migration analysis.
    """

    def __init__(self, stream: TextIO | None = None):
        """Initialize the reporter.

        Args:
            stream: The output stream. Defaults to stdout.
        """
        self.stream = stream
        self._base_dir: Optional[str] = None

    def _relative_path(self, file_path: str) -> str:
        """Return *file_path* relative to the repository root, with ``/``.

        CI annotations (GitHub workflow commands, GitLab Code Quality, SARIF)
        locate files by repository-relative path. The root is the git root,
        falling back to the current directory, and is resolved once per
        reporter.

        Args:
            file_path: An absolute (or already relative) path.

        Returns:
            The forward-slashed relative path.
        """
        if self._base_dir is None:
            from django_safe_migrations.diff import _find_git_root

            self._base_dir = _find_git_root()
        try:
            rel = os.path.relpath(file_path, self._base_dir)
        except ValueError:
            # On Windows, relpath fails across drives: keep the original.
            rel = file_path
        return rel.replace(os.sep, "/")

    @abstractmethod
    def report(self, issues: list[Issue]) -> str:
        """Generate a report for the given issues.

        Args:
            issues: List of issues to report.

        Returns:
            The formatted report as a string.
        """
        raise NotImplementedError

    def write(self, content: str) -> None:
        """Write content to the output stream.

        Args:
            content: The content to write.
        """
        if self.stream:
            self.stream.write(content)
            self.stream.write("\n")
