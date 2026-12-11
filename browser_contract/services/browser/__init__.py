"""Pure browser service modules.

Everything in this package is a function of its arguments: policy evaluation,
navigation admission, coordinate resolution, snapshot construction, frame
geometry, evaluate-source compilation, typing route selection. None of it holds
a browser handle, a session, a store, or a socket, which is what makes the rules
testable without launching anything.

The runtime that actually drives a browser consumes these modules. It is not
part of this package, and that boundary is the point: a contract layer that
shipped its own transport would be asserting the transport instead of the rules
the transport has to obey.
"""

from __future__ import annotations

from .policy import BrowserPolicyEvaluator

__all__ = ["BrowserPolicyEvaluator"]
