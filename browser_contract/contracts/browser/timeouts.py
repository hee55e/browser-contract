from __future__ import annotations

from typing import Any

from .enums import CANONICAL_VISIBLE_BROWSER_SLOT_TYPE, canonicalize_visible_browser_slot_type

BROWSER_CONNECTION_TIMEOUT_MS = 2000
BROWSER_VISIBLE_CONNECTION_TIMEOUT_MS = 2500
BROWSER_CONNECTION_POLL_INTERVAL_MS = 25

# Runtime-control operations must never leave the browser tool without a terminal
# result. These are operation-level caps inside the browser contract; they are
# intentionally shorter than long-running download/capture budgets.
BROWSER_STATE_QUERY_TIMEOUT_MS = 10000
# Inner Desktop capture budget. Renderer/controller/authority each need room to
# return a structured terminal result after the pixel capture deadline.
BROWSER_SCREENSHOT_CAPTURE_TIMEOUT_MS = 8000
BROWSER_SCREENSHOT_TIMEOUT_MS = 15000
BROWSER_SCREENSHOT_OUTER_TIMEOUT_MARGIN_MS = 7000

# Page overview may perform bounded lazy-content stabilization before a trusted
# full-document capture. Keep it independent from ordinary viewport screenshot
# latency and expose the same caller-provided timeout semantics without adding a
# second hidden margin.
BROWSER_OVERVIEW_TIMEOUT_MS = 30000
BROWSER_NAVIGATION_TIMEOUT_MS = 15000
BROWSER_DEFAULT_ACTION_TIMEOUT_MS = 5000
# A wait sleeps for exactly the duration the caller declared, so its operation cap
# must contain that sleep plus the adapter round-trip. Without this margin the
# declared wait and its own deadline are the same number and the sleep can never
# finish inside the budget.
BROWSER_WAIT_TIMEOUT_MARGIN_MS = 3000
# evaluate runs caller-supplied script in the page, so its latency depends on the
# tab's renderer being scheduled at all. The same script in the same tab answered
# immediately once the tab was activated and timed out at the generic 5 s action
# budget while backgrounded (owner report, 2026-12-03). Give evaluate a
# navigation-sized budget so a slow-but-live renderer still returns a result; the
# honest unknown-effect reporting below still covers the timeouts that remain.
BROWSER_EVALUATE_TIMEOUT_MS = 15000

# Discovery is a metadata operation. Live controller checks are best-effort and
# run concurrently; they must not inherit the full get_state budget per session.
BROWSER_DISCOVERY_HEALTH_PROBE_TIMEOUT_MS = 1000
BROWSER_DISCOVERY_HEALTH_PROBE_LIMIT = 8


def _coerce_timeout_ms(value: Any, *, default: int) -> int:
    if value is not None:
        try:
            return max(int(value), 0)
        except (TypeError, ValueError):
            pass
    return int(default)


def resolve_browser_action_timeout_ms(
    action_kind: Any, timeout_ms: Any = None, *, wait_ms: Any = None
) -> int:
    """Resolve bounded adapter-operation timeout for browser action execution.

    A return value of 0 disables the operation-level cap. Public browser tool
    calls should prefer action-specific handler budgets over an unbounded await,
    especially for status/get_state paths where callers expect fast recovery.

    ``wait_ms`` is the wait action's own declared sleep (``time_ms``). It is a
    separate input from ``timeout_ms`` because a wait's duration *is* its work:
    resolving only ``timeout_ms`` left the declared sleep uncapped by the caller
    and capped by the generic action budget instead, so ``wait time_ms=25000``
    was killed at 5 s (measured 2026-12-07).
    """
    normalized = str(getattr(action_kind, "value", action_kind) or "").strip().lower()
    declared_wait_ms = _coerce_timeout_ms(wait_ms, default=0) if wait_ms is not None else 0
    if normalized == "wait" and declared_wait_ms > 0:
        explicit = _coerce_timeout_ms(timeout_ms, default=0) if timeout_ms is not None else 0
        return max(declared_wait_ms + BROWSER_WAIT_TIMEOUT_MARGIN_MS, explicit)
    if timeout_ms is not None:
        requested = _coerce_timeout_ms(timeout_ms, default=BROWSER_DEFAULT_ACTION_TIMEOUT_MS)
        if normalized == "screenshot" and requested > 0:
            return requested + BROWSER_SCREENSHOT_OUTER_TIMEOUT_MARGIN_MS
        return requested
    if normalized == "get_state":
        return BROWSER_STATE_QUERY_TIMEOUT_MS
    if normalized == "screenshot":
        return BROWSER_SCREENSHOT_TIMEOUT_MS
    if normalized == "overview":
        return BROWSER_OVERVIEW_TIMEOUT_MS
    if normalized == "evaluate":
        return BROWSER_EVALUATE_TIMEOUT_MS
    # tab_new performs a real navigation in a new tab, plus attach and cleanup.
    if normalized in {"navigate", "go_back", "go_forward", "reload", "tab_new"}:
        return BROWSER_NAVIGATION_TIMEOUT_MS
    return BROWSER_DEFAULT_ACTION_TIMEOUT_MS



def resolve_browser_screenshot_capture_timeout_ms(timeout_ms: Any = None) -> int:
    """Resolve the inner pixel-capture budget for one browser screenshot action.

    ``Page.captureScreenshot`` returns only once the compositor delivers a frame,
    and a tab the browser is not drawing (background tab, covered or minimized
    window) may not deliver one for tens of seconds. Measured 2026-09-23 on the
    live runtime: 15 s and 37 s with no frame. The capture therefore has to expire
    *inside* the action budget so the runtime can still answer with a structured
    terminal result - which is exactly why the action resolver above adds
    ``BROWSER_SCREENSHOT_OUTER_TIMEOUT_MARGIN_MS`` on top of this value.
    """
    if timeout_ms is not None:
        # ``0`` disables the caller's action cap, so it disables this one too:
        # a capture must never outlive the budget it was given, in either direction.
        return _coerce_timeout_ms(timeout_ms, default=BROWSER_SCREENSHOT_CAPTURE_TIMEOUT_MS)
    return BROWSER_SCREENSHOT_CAPTURE_TIMEOUT_MS


def resolve_browser_connection_timeout_ms(slot_type: str | None, timeout_ms: Any = None) -> int:
    """Resolve browser startup/connection wait timeout from the browser contract SSOT."""
    if timeout_ms is not None:
        try:
            return max(int(timeout_ms), 0)
        except (TypeError, ValueError):
            pass
    if canonicalize_visible_browser_slot_type(slot_type) == CANONICAL_VISIBLE_BROWSER_SLOT_TYPE:
        return BROWSER_VISIBLE_CONNECTION_TIMEOUT_MS
    return BROWSER_CONNECTION_TIMEOUT_MS
