"""Structural contracts for Browser-Use patch shims.

Owner boundary: the *upstream* surface a shim installed into Browser-Use is
allowed to assume. A shim is bound onto a Browser-Use class at runtime, so its
``self`` is never a local type and cannot be imported from Browser-Use without
pinning to its private module layout. These protocols name exactly the
attributes and calls the shims touch, so the shim signatures stay checkable
instead of falling back to ``Any``.

Nothing here is instantiated or isinstance-checked: they are annotation-only
contracts, and drift is caught by the version stamps in ``browser_use_source``.
"""
from __future__ import annotations

from typing import Protocol


class PatchLoggerLike(Protocol):
    """The only logging call a dialog-hold shim makes."""

    def debug(self, message: str, *args: object) -> None: ...


class CdpPageDomainLike(Protocol):
    """``Page`` CDP domain, as the dialog-hold shim uses it."""

    async def enable(self, session_id: str | None = None) -> object: ...


class CdpSendLike(Protocol):
    Page: CdpPageDomainLike


class CdpClientLike(Protocol):
    send: CdpSendLike


class CdpSessionLike(Protocol):
    session_id: str
    cdp_client: CdpClientLike


class DialogHoldSessionLike(Protocol):
    """Browser-Use session surface the dialog-hold shims read.

    The hold flag itself is deliberately absent: it is read through
    ``getattr(..., BROWSER_USE_HOLDS_JS_DIALOGS_ATTRIBUTE, False)`` because an
    ordinary upstream session does not carry it.
    """

    _cdp_client_root: CdpClientLike | None

    async def get_or_create_cdp_session(self, target_id: str | None, focus: bool = False) -> CdpSessionLike: ...


class TabCreatedEventLike(Protocol):
    """Browser-Use ``TabCreatedEvent`` field the shim reads."""

    target_id: str | None


class DialogHoldPopupsWatchdogLike(Protocol):
    """``PopupsWatchdog`` surface the ``on_TabCreatedEvent`` shim binds to."""

    browser_session: DialogHoldSessionLike
    logger: PatchLoggerLike
    _dialog_listeners_registered: set[str | None]


class DialogHoldSessionManagerLike(Protocol):
    """``SessionManager`` surface the ``start_monitoring`` shim binds to."""

    browser_session: DialogHoldSessionLike


__all__ = [
    "CdpClientLike",
    "CdpPageDomainLike",
    "CdpSendLike",
    "CdpSessionLike",
    "DialogHoldPopupsWatchdogLike",
    "DialogHoldSessionLike",
    "DialogHoldSessionManagerLike",
    "PatchLoggerLike",
    "TabCreatedEventLike",
]
