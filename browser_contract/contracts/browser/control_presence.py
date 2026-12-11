from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime
from typing import Literal

from browser_contract._compat import UTC
from browser_contract.contracts.browser.enums import BrowserActionKind

BrowserOperatorKind = Literal["ai", "human", "system"]
BrowserControlPresenceState = Literal[
    "idle",
    "observing",
    "planning",
    "controlling",
    "waiting_for_page",
    "blocked",
    "failed",
    "released",
]
BrowserPointerPhase = Literal[
    "move",
    "hover",
    "down",
    "up",
    "click",
    "drag",
    "scroll",
    "settled",
    "failed",
]
BrowserLifecyclePhase = Literal["started", "committed", "waiting", "settled", "failed"]


def _normalize_optional_text(value: object) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def _timestamp(value: datetime | str | None) -> str:
    if isinstance(value, datetime):
        current = value
    elif isinstance(value, str) and value.strip():
        return value.strip()
    else:
        current = datetime.now(UTC)
    if current.tzinfo is None:
        current = current.replace(tzinfo=UTC)
    return current.isoformat()


def _event_id(value: str | None = None) -> str:
    return _normalize_optional_text(value) or f"browser-control:{uuid.uuid4()}"


def _sequence(value: int | None) -> int | None:
    if value is None:
        return None
    return max(0, int(value))


def _base_payload(
    *,
    event_type: str,
    event_id: str,
    browser_session_id: str,
    viewport_id: str | None,
    sequence: int | None,
    action_id: str | None,
    operator_kind: BrowserOperatorKind,
    operator_ai_id: str | None,
    operator_label: str | None,
    timestamp: str,
) -> dict[str, object]:
    payload: dict[str, object] = {
        "type": event_type,
        "event_id": event_id,
        "browser_session_id": browser_session_id,
        "operator_kind": operator_kind,
        "timestamp": timestamp,
    }
    optional = {
        "viewport_id": viewport_id,
        "sequence": sequence,
        "action_id": action_id,
        "operator_ai_id": operator_ai_id,
        "operator_label": operator_label,
    }
    payload.update({key: value for key, value in optional.items() if value is not None})
    return payload


def _normalize_action_target(event: object) -> None:
    target_id = _normalize_optional_text(getattr(event, "target_id"))
    object.__setattr__(event, "target_id", target_id)
    # A background tab is always a named tab.
    object.__setattr__(event, "background_target", bool(target_id and getattr(event, "background_target") is True))


def _action_target_payload(event: object) -> dict[str, object]:
    target_id = getattr(event, "target_id")
    if target_id is None:
        return {}
    payload: dict[str, object] = {"target_id": target_id}
    if getattr(event, "background_target"):
        payload["background_target"] = True
    return payload


@dataclass(frozen=True, slots=True, kw_only=True)
class BrowserControlEventCommon:
    event_id: str
    browser_session_id: str
    viewport_id: str | None = None
    sequence: int | None = None
    action_id: str | None = None
    operator_kind: BrowserOperatorKind = "system"
    operator_ai_id: str | None = None
    operator_label: str | None = None
    timestamp: str = ""

    def __post_init__(self) -> None:
        object.__setattr__(self, "event_id", _event_id(self.event_id))
        browser_session_id = _normalize_optional_text(self.browser_session_id)
        if browser_session_id is None:
            raise ValueError("browser_session_id is required for browser control presence events")
        object.__setattr__(self, "browser_session_id", browser_session_id)
        object.__setattr__(self, "viewport_id", _normalize_optional_text(self.viewport_id))
        object.__setattr__(self, "action_id", _normalize_optional_text(self.action_id))
        object.__setattr__(self, "operator_ai_id", _normalize_optional_text(self.operator_ai_id))
        object.__setattr__(self, "operator_label", _normalize_optional_text(self.operator_label))
        object.__setattr__(self, "sequence", _sequence(self.sequence))
        operator_kind = str(self.operator_kind or "system").strip().lower()
        if operator_kind not in {"ai", "human", "system"}:
            operator_kind = "system"
        object.__setattr__(self, "operator_kind", operator_kind)
        if operator_kind != "ai":
            object.__setattr__(self, "operator_ai_id", None)
        object.__setattr__(self, "timestamp", _timestamp(self.timestamp))

    def to_dict(self) -> dict[str, object]:
        return _base_payload(
            event_type="browser_control_event",
            event_id=self.event_id,
            browser_session_id=self.browser_session_id,
            viewport_id=self.viewport_id,
            sequence=self.sequence,
            action_id=self.action_id,
            operator_kind=self.operator_kind,
            operator_ai_id=self.operator_ai_id,
            operator_label=self.operator_label,
            timestamp=self.timestamp,
        )


@dataclass(frozen=True, slots=True, kw_only=True)
class BrowserControlPresenceUpdate(BrowserControlEventCommon):
    viewport_id: str
    owner_profile_id: str
    state: BrowserControlPresenceState = "idle"
    surface_session_id: str | None = None
    semantic_owner_id: str | None = None
    authority_owner_kind: Literal["human_owned", "ai_owned"] | None = None
    bound_ai_id: str | None = None
    action_kind: str | None = None
    label: str | None = None
    lease_id: str | None = None
    # The tab the action runs on. ``background_target`` marks a tab that stays behind
    # the visible one, so surfaces badge that tab instead of the viewport in front.
    target_id: str | None = None
    background_target: bool = False

    def __post_init__(self) -> None:
        BrowserControlEventCommon.__post_init__(self)
        viewport_id = _normalize_optional_text(self.viewport_id)
        if viewport_id is None:
            raise ValueError("viewport_id is required for browser control presence updates")
        owner_profile_id = _normalize_optional_text(self.owner_profile_id)
        if owner_profile_id is None:
            raise ValueError("owner_profile_id is required for browser control presence updates")
        object.__setattr__(self, "viewport_id", viewport_id)
        object.__setattr__(self, "owner_profile_id", owner_profile_id)
        object.__setattr__(self, "surface_session_id", _normalize_optional_text(self.surface_session_id))
        object.__setattr__(self, "semantic_owner_id", _normalize_optional_text(self.semantic_owner_id))
        authority_owner_kind = _normalize_optional_text(self.authority_owner_kind)
        if authority_owner_kind not in {"human_owned", "ai_owned", None}:
            authority_owner_kind = None
        object.__setattr__(self, "authority_owner_kind", authority_owner_kind)
        object.__setattr__(self, "bound_ai_id", _normalize_optional_text(self.bound_ai_id))
        object.__setattr__(self, "action_kind", _normalize_optional_text(self.action_kind))
        object.__setattr__(self, "label", _normalize_optional_text(self.label))
        object.__setattr__(self, "lease_id", _normalize_optional_text(self.lease_id))
        _normalize_action_target(self)

    def to_dict(self) -> dict[str, object]:
        payload = _base_payload(
            event_type="browser_control_presence_update",
            event_id=self.event_id,
            browser_session_id=self.browser_session_id,
            viewport_id=self.viewport_id,
            sequence=self.sequence,
            action_id=self.action_id,
            operator_kind=self.operator_kind,
            operator_ai_id=self.operator_ai_id,
            operator_label=self.operator_label,
            timestamp=self.timestamp,
        )
        payload.update(
            {
                "viewport_id": self.viewport_id,
                "owner_profile_id": self.owner_profile_id,
                "state": self.state,
            }
        )
        optional = {
            "surface_session_id": self.surface_session_id,
            "semantic_owner_id": self.semantic_owner_id,
            "authority_owner_kind": self.authority_owner_kind,
            "bound_ai_id": self.bound_ai_id,
            "action_kind": self.action_kind,
            "label": self.label,
            "lease_id": self.lease_id,
        }
        payload.update({key: value for key, value in optional.items() if value is not None})
        payload.update(_action_target_payload(self))
        return payload


BrowserControlSubscriptionState = Literal["open", "closed"]


@dataclass(frozen=True, slots=True, kw_only=True)
class BrowserControlSubscriptionUpdate(BrowserControlEventCommon):
    """Session-level browser control subscription lifecycle event.

    Distinct from per-action :class:`BrowserControlPresenceUpdate`: this
    announces that an AI has *acquired* (``open``) or *released*/idle-expired
    (``closed``) control of a browser session as a tool. Surfaces (e.g. the
    viewport tab) key off this so they can show a stable "AI is controlling this
    browser" affordance for the whole subscription instead of flickering per
    action. Backend-authoritative; carries the lease identity + deadline so
    consumers never infer the lifecycle themselves.
    """

    viewport_id: str
    owner_profile_id: str
    state: BrowserControlSubscriptionState = "open"
    surface_session_id: str | None = None
    semantic_owner_id: str | None = None
    authority_owner_kind: Literal["human_owned", "ai_owned"] | None = None
    bound_ai_id: str | None = None
    lease_id: str | None = None
    expires_at: str | None = None
    reason: str | None = None

    def __post_init__(self) -> None:
        BrowserControlEventCommon.__post_init__(self)
        viewport_id = _normalize_optional_text(self.viewport_id)
        if viewport_id is None:
            raise ValueError("viewport_id is required for browser control subscription updates")
        owner_profile_id = _normalize_optional_text(self.owner_profile_id)
        if owner_profile_id is None:
            raise ValueError("owner_profile_id is required for browser control subscription updates")
        state = str(self.state or "").strip().lower()
        if state not in {"open", "closed"}:
            raise ValueError("browser control subscription state must be 'open' or 'closed'")
        object.__setattr__(self, "viewport_id", viewport_id)
        object.__setattr__(self, "owner_profile_id", owner_profile_id)
        object.__setattr__(self, "state", state)
        object.__setattr__(self, "surface_session_id", _normalize_optional_text(self.surface_session_id))
        object.__setattr__(self, "semantic_owner_id", _normalize_optional_text(self.semantic_owner_id))
        authority_owner_kind = _normalize_optional_text(self.authority_owner_kind)
        if authority_owner_kind not in {"human_owned", "ai_owned", None}:
            authority_owner_kind = None
        object.__setattr__(self, "authority_owner_kind", authority_owner_kind)
        object.__setattr__(self, "bound_ai_id", _normalize_optional_text(self.bound_ai_id))
        object.__setattr__(self, "lease_id", _normalize_optional_text(self.lease_id))
        object.__setattr__(self, "expires_at", _normalize_optional_text(self.expires_at))
        object.__setattr__(self, "reason", _normalize_optional_text(self.reason))

    def to_dict(self) -> dict[str, object]:
        payload = _base_payload(
            event_type="browser_control_subscription_update",
            event_id=self.event_id,
            browser_session_id=self.browser_session_id,
            viewport_id=self.viewport_id,
            sequence=self.sequence,
            action_id=self.action_id,
            operator_kind=self.operator_kind,
            operator_ai_id=self.operator_ai_id,
            operator_label=self.operator_label,
            timestamp=self.timestamp,
        )
        payload.update(
            {
                "viewport_id": self.viewport_id,
                "owner_profile_id": self.owner_profile_id,
                "state": self.state,
            }
        )
        optional = {
            "surface_session_id": self.surface_session_id,
            "semantic_owner_id": self.semantic_owner_id,
            "authority_owner_kind": self.authority_owner_kind,
            "bound_ai_id": self.bound_ai_id,
            "lease_id": self.lease_id,
            "expires_at": self.expires_at,
            "reason": self.reason,
        }
        payload.update({key: value for key, value in optional.items() if value is not None})
        return payload


@dataclass(frozen=True, slots=True, kw_only=True)
class BrowserControlPointerUpdate(BrowserControlEventCommon):
    viewport_id: str
    coordinate_space: Literal["viewport_css"] = "viewport_css"
    basis_frame_id: str | None = None
    x: float = 0
    y: float = 0
    phase: BrowserPointerPhase = "move"
    viewport_frame: dict[str, object] | None = None
    action_kind: Literal["click", "mousemove", "drag", "scroll", "type"] | None = None

    def __post_init__(self) -> None:
        BrowserControlEventCommon.__post_init__(self)
        viewport_id = _normalize_optional_text(self.viewport_id)
        if viewport_id is None:
            raise ValueError("viewport_id is required for browser control pointer updates")
        object.__setattr__(self, "viewport_id", viewport_id)
        object.__setattr__(self, "basis_frame_id", _normalize_optional_text(self.basis_frame_id))
        object.__setattr__(self, "x", float(self.x))
        object.__setattr__(self, "y", float(self.y))
        if self.basis_frame_id is None:
            raise ValueError("canonical browser control pointer updates require basis_frame_id")

    def to_dict(self) -> dict[str, object]:
        payload = _base_payload(
            event_type="browser_control_pointer_update",
            event_id=self.event_id,
            browser_session_id=self.browser_session_id,
            viewport_id=self.viewport_id,
            sequence=self.sequence,
            action_id=self.action_id,
            operator_kind=self.operator_kind,
            operator_ai_id=self.operator_ai_id,
            operator_label=self.operator_label,
            timestamp=self.timestamp,
        )
        payload.update(
            {
                "viewport_id": self.viewport_id,
                "coordinate_space": self.coordinate_space,
                "basis_frame_id": self.basis_frame_id,
                "x": self.x,
                "y": self.y,
                "phase": self.phase,
            }
        )
        if self.viewport_frame is not None:
            payload["viewport_frame"] = dict(self.viewport_frame)
        if self.action_kind is not None:
            payload["action_kind"] = self.action_kind
        return payload


@dataclass(frozen=True, slots=True, kw_only=True)
class BrowserActionLifecycleUpdate(BrowserControlEventCommon):
    action_id: str
    action_kind: str
    phase: BrowserLifecyclePhase
    label: str | None = None
    error: str | None = None
    target_id: str | None = None
    background_target: bool = False

    def __post_init__(self) -> None:
        BrowserControlEventCommon.__post_init__(self)
        action_id = _normalize_optional_text(self.action_id)
        if action_id is None:
            raise ValueError("action_id is required for browser action lifecycle updates")
        action_kind = _normalize_optional_text(self.action_kind)
        if action_kind is None:
            raise ValueError("action_kind is required for browser action lifecycle updates")
        object.__setattr__(self, "action_id", action_id)
        object.__setattr__(self, "action_kind", action_kind)
        object.__setattr__(self, "label", _normalize_optional_text(self.label))
        object.__setattr__(self, "error", _normalize_optional_text(self.error))
        _normalize_action_target(self)

    def to_dict(self) -> dict[str, object]:
        payload = _base_payload(
            event_type="browser_action_lifecycle_update",
            event_id=self.event_id,
            browser_session_id=self.browser_session_id,
            viewport_id=self.viewport_id,
            sequence=self.sequence,
            action_id=self.action_id,
            operator_kind=self.operator_kind,
            operator_ai_id=self.operator_ai_id,
            operator_label=self.operator_label,
            timestamp=self.timestamp,
        )
        payload.update(
            {
                "action_id": self.action_id,
                "action_kind": self.action_kind,
                "phase": self.phase,
            }
        )
        if self.label is not None:
            payload["label"] = self.label
        if self.error is not None:
            payload["error"] = self.error
        payload.update(_action_target_payload(self))
        return payload


# Every BrowserActionKind is exactly one of mutation or read (enforced by
# test_browser_action_classification_contract). Mutations get unsafe timeout
# recovery, the runtime mutation lane, current-target binding and presence.
_MUTATION_KINDS = frozenset(
    {
        BrowserActionKind.NAVIGATE,
        BrowserActionKind.GO_BACK,
        BrowserActionKind.GO_FORWARD,
        BrowserActionKind.RELOAD,
        BrowserActionKind.CLICK,
        BrowserActionKind.DOUBLE_CLICK,
        BrowserActionKind.HOVER,
        BrowserActionKind.CHECK,
        BrowserActionKind.UNCHECK,
        BrowserActionKind.TYPE,
        BrowserActionKind.FILL,
        BrowserActionKind.SELECT,
        BrowserActionKind.UPLOAD,
        BrowserActionKind.KEY,
        BrowserActionKind.PRESS,
        BrowserActionKind.KEY_DOWN,
        BrowserActionKind.KEY_UP,
        BrowserActionKind.SCROLL,
        BrowserActionKind.SCROLL_INTO_VIEW,
        BrowserActionKind.MOUSE_MOVE,
        BrowserActionKind.MOUSE_DOWN,
        BrowserActionKind.MOUSE_UP,
        BrowserActionKind.MOUSE_WHEEL,
        BrowserActionKind.DRAG_AND_DROP,
        BrowserActionKind.DIALOG_ACCEPT,
        BrowserActionKind.DIALOG_DISMISS,
        BrowserActionKind.TAB_NEW,
        BrowserActionKind.TAB_SELECT,
        BrowserActionKind.TAB_CLOSE,
        BrowserActionKind.RESIZE,
        BrowserActionKind.EMULATE,
        BrowserActionKind.EXECUTE,
        BrowserActionKind.EVALUATE,
    }
)
_READ_KINDS = frozenset(
    {
        BrowserActionKind.GET_STATE,
        BrowserActionKind.SCREENSHOT,
        BrowserActionKind.OVERVIEW,
        BrowserActionKind.FIND,
        BrowserActionKind.CONSOLE,
        BrowserActionKind.WAIT,
    }
)
# Answering a JS dialog unblocks the page an earlier, still-pending mutation may be
# stuck on. It is a mutation for result semantics, but it must never queue behind
# that mutation in a FIFO lane or bind a target through that blocked page.
_MODAL_RESPONSE_KINDS = frozenset({BrowserActionKind.DIALOG_ACCEPT, BrowserActionKind.DIALOG_DISMISS})

BROWSER_MUTATION_ACTION_KINDS = frozenset(kind.value for kind in _MUTATION_KINDS)
BROWSER_READ_ACTION_KINDS = frozenset(kind.value for kind in _READ_KINDS)


def _browser_action_kind(kind: object) -> BrowserActionKind | None:
    if isinstance(kind, BrowserActionKind):
        return kind
    try:
        return BrowserActionKind(str(kind or "").strip())
    except ValueError:
        return None


def is_browser_mutation_action(kind: object) -> bool:
    return _browser_action_kind(kind) in _MUTATION_KINDS


def is_browser_modal_response_action(kind: object) -> bool:
    return _browser_action_kind(kind) in _MODAL_RESPONSE_KINDS
