"""Browser contracts: the rules a browser automation layer has to obey.

This package is a contract layer, not a browser driver. It owns the decisions that
have to be made *before* or *independently of* touching a page:

- what an action request and a snapshot are, as typed shapes;
- whether a navigation target is admissible, decided without opening a socket;
- how a frame-local coordinate composes into the top viewport;
- when a coordinate clamp is correct and when it is a lie;
- what a snapshot, an evaluate result and a find result are allowed to contain.

It deliberately does **not** own the transport. No module here holds a browser
handle, opens a connection, or reads a session store. That boundary is what makes
the rules testable without launching anything, and it is why the package has no
third-party dependencies.
"""

from __future__ import annotations

#: Single source of truth is ``pyproject.toml``. A hardcoded literal here drifts
#: from the packaging metadata the moment a release bumps one and not the other,
#: and then ``browser_contract.__version__`` reports a version that was never
#: published. Resolve it from the installed distribution and fall back to the
#: literal only when running from a source tree that was never installed.
try:  # pragma: no cover - depends on how the package was obtained
    from importlib.metadata import version as _dist_version

    __version__ = _dist_version("browser-contract")
except Exception:  # PackageNotFoundError, or a source tree that was never installed
    __version__ = "1.0.5"

__all__ = ["__version__"]
