"""Say so when a screenshot returned the exact pixels the previous one did.

``basis_frame_id`` ends with a digest of the captured bytes, so an identical digest
means identical pixels. Measured 2026-12-07: three captures two minutes apart returned
the same digest while the DOM already showed a finished image, and the unchanged pixels
were read as "still generating". The repaint itself belongs to the browser, but
presenting a repeated frame as the current state is the tool's own error, so it is
reported instead of being passed off as a fresh look.

This lives here rather than in one runtime adapter because the fact is a property of
the browser session, not of the adapter that happened to serve the capture. Measured
2026-12-07: repeat detection added only to ``ChromiumAttachedBrowserRuntimeAdapter``
never fired in production, because live sessions are ``RemoteViewportSession`` and the
registry resolves the first supporting adapter, ``RemoteChromiumRuntimeAdapter``. The
local adapter is not instantiated on that path at all, so a fix placed there is dead
code that still passes its own unit test.
"""

from __future__ import annotations

from typing import Any

LAST_SCREENSHOT_FRAME_KEY = "last_screenshot_basis_frame_id"

REPEATED_FRAME_NOTE = (
    "These pixels are byte-identical to the previous screenshot of this session, so "
    "they may be a stale repaint rather than the current page. Confirm page state "
    "with browser.snapshot or browser.extract before concluding that work is still "
    "in progress."
)


def browser_session_scope_id(browser_session_id: str) -> str:
    """One scope for the whole browser session.

    Pixel freshness is a session-level fact: the same session captured twice is a
    repeat regardless of which AI or owner profile issued the call. Measured
    2026-12-07: a scope that also mixed in ``bound_ai_id`` missed the previous digest
    whenever that id differed between calls, so the repeat was never reported.
    """
    raw = (browser_session_id or "").strip()
    if not raw:
        return ""
    return raw if raw.startswith("browser:") else f"browser:{raw}"


def _frame_digest(payload: dict[str, Any]) -> str | None:
    frame_id = payload.get("basis_frame_id") or payload.get("frame_id")
    if not isinstance(frame_id, str) or not frame_id.strip():
        return None
    # Compare the pixel digest, not the whole id: the id also carries an artifact path
    # stem, which is a fresh timestamp on every capture, so whole-id equality would
    # never hold even for identical pixels.
    digest = frame_id.rsplit(":", 1)[-1].strip()
    return digest or None


def annotate_repeated_screenshot_frame(
    payload: dict[str, Any],
    *,
    runtime_state: Any,
    browser_session_id: str,
) -> dict[str, Any]:
    """Return ``payload`` marked as a repeat when it repeats the previous capture."""
    if not isinstance(payload, dict):
        return payload
    digest = _frame_digest(payload)
    scope_id = browser_session_scope_id(browser_session_id)
    if digest is None or not scope_id:
        return payload
    previous = runtime_state.get_table(
        scope_id, scope_id, LAST_SCREENSHOT_FRAME_KEY, None
    )
    runtime_state.set_table(scope_id, scope_id, LAST_SCREENSHOT_FRAME_KEY, digest)
    if previous != digest:
        return payload
    annotated = dict(payload)
    annotated["repeated_frame"] = True
    annotated["repeated_frame_of"] = payload.get("basis_frame_id") or payload.get("frame_id")
    annotated["frame_freshness"] = "repeated"
    annotated["frame_freshness_note"] = REPEATED_FRAME_NOTE
    return annotated


__all__ = [
    "LAST_SCREENSHOT_FRAME_KEY",
    "REPEATED_FRAME_NOTE",
    "annotate_repeated_screenshot_frame",
    "browser_session_scope_id",
]
