from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True, slots=True)
class BrowserTargetIdentity:
    """Internal identity for the browser target/page a snapshot ref belongs to.

    This is not a public tool knob. It separates the transport/session handle
    from the page/target state that ref-based actions are allowed to mutate.
    """

    target_id: str | None = None
    url: str | None = None
    title: str | None = None
    epoch: int = 0

    def to_dict(self) -> dict[str, Any]:
        payload = {
            "target_id": self.target_id,
            "url": self.url,
            "title": self.title,
            "epoch": self.epoch,
        }
        return {key: value for key, value in payload.items() if value is not None}


class BrowserSubscriptionStaleError(LookupError):
    """A ref/snapshot belongs to a different browser target epoch than current runtime state."""

    error_code = "browser_subscription_stale"

    def __init__(
        self,
        *,
        browser_session_id: str,
        expected: BrowserTargetIdentity,
        current: BrowserTargetIdentity,
        reason: str,
    ) -> None:
        self.browser_session_id = browser_session_id
        self.expected = expected
        self.current = current
        self.reason = reason
        super().__init__(
            "Browser snapshot refs are stale for this session. Run browser.snapshot again before retrying the ref-based action."
        )

    def to_browser_error_payload(self, *, action: str) -> dict[str, Any]:
        return {
            "ok": False,
            "action": action,
            "error": {
                "code": self.error_code,
                "message": str(self),
                "hint": "Run browser.snapshot again, then retry with refs from the fresh snapshot.",
                "type": "stale_browser_target",
                "retryable": True,
                "details": {
                    "browser_session_id": self.browser_session_id,
                    "reason": self.reason,
                    "expected": self.expected.to_dict(),
                    "current": self.current.to_dict(),
                },
            },
            "recovery": {
                "safe_retry": True,
                "next_action": "snapshot",
                "alternatives": ["open(runtime='isolated') for non-interfering work", "discover then retarget explicit session_id"],
            },
        }
