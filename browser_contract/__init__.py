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

__version__ = "1.0.0"

__all__ = ["__version__"]
