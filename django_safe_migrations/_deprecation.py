"""Helpers for retiring public names without breaking importers."""

from __future__ import annotations

import functools
import warnings
from typing import Any, Callable, Optional, TypeVar, cast

#: The release in which deprecated names are removed.
REMOVAL_VERSION = "1.0"

F = TypeVar("F", bound=Callable[..., Any])


def deprecated(qualname: str, alternative: Optional[str] = None) -> Callable[[F], F]:
    """Mark a function as deprecated: it keeps working and warns when called.

    Args:
        qualname: The dotted name users import, for the message.
        alternative: What to use instead, if anything.

    Returns:
        A decorator returning a warning wrapper around the function.
    """
    message = (
        f"{qualname}() is deprecated and will be removed in "
        f"django-safe-migrations {REMOVAL_VERSION}."
    )
    if alternative:
        message += f" Use {alternative} instead."

    def decorator(func: F) -> F:
        @functools.wraps(func)
        def wrapper(*args: Any, **kwargs: Any) -> Any:
            warnings.warn(message, DeprecationWarning, stacklevel=2)
            return func(*args, **kwargs)

        return cast(F, wrapper)

    return decorator
