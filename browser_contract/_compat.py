"""The one place the package touches a Python version boundary.

``datetime.UTC`` was added in Python 3.11. This package declares 3.10 as its
floor, so importing it directly makes the whole package unimportable on 3.10 --
not a deprecation warning but ``ImportError: cannot import name 'UTC'``, which
takes down every module that transitively imports one of the six that used it.

``timezone.utc`` is the same object under a name that has existed since 3.2, so
the behaviour is identical on every supported version and the floor is real
rather than aspirational.

Nothing else belongs here. A second entry means the floor moved, and that is a
decision to make in ``pyproject.toml`` first.
"""

from __future__ import annotations

from datetime import timezone

UTC = timezone.utc

__all__ = ["UTC"]
