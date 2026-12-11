from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any, Literal

from browser_contract._compat import UTC

BrowserActorKind = Literal["ai", "human", "system", "unknown"]
BrowserOccupancyState = Literal["available", "occupied", "stale", "unknown"]
BrowserLeaseOutcome = Literal["succeeded", "failed", "released", "unknown"]

DEFAULT_BROWSER_SESSION_LEASE_TTL_SECONDS = 30


def _normalize_optional_text(value: object) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def _coerce_datetime(value: datetime | str | None, *, default: datetime | None = None) -> datetime:
    if isinstance(value, datetime):
        current = value
    elif isinstance(value, str) and value.strip():
        raw = value.strip()
        try:
            current = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        except ValueError:
            current = default or datetime.now(UTC)
    else:
        current = default or datetime.now(UTC)
    if current.tzinfo is None:
        current = current.replace(tzinfo=UTC)
    return current


def _timestamp(value: datetime | str | None, *, default: datetime | None = None) -> str:
    return _coerce_datetime(value, default=default).isoformat()


@dataclass(frozen=True, slots=True, kw_only=True)
class BrowserSessionActor:
    """Compact, non-secret browser session actor identity."""

    kind: BrowserActorKind = "unknown"
    actor_id: str | None = None
    source: str | None = None

    def __post_init__(self) -> None:
        kind = str(self.kind or "unknown").strip().lower()
        if kind not in {"ai", "human", "system", "unknown"}:
            kind = "unknown"
        object.__setattr__(self, "kind", kind)
        object.__setattr__(self, "actor_id", _normalize_optional_text(self.actor_id))
        object.__setattr__(self, "source", _normalize_optional_text(self.source))

    @classmethod
    def from_payload(cls, payload: Any) -> BrowserSessionActor | None:
        if isinstance(payload, BrowserSessionActor):
            return payload
        if not isinstance(payload, dict):
            return None
        return cls(
            kind=str(payload.get("kind") or "unknown"),  # type: ignore[arg-type]
            actor_id=_normalize_optional_text(payload.get("actor_id") or payload.get("id")),
            source=_normalize_optional_text(payload.get("source")),
        )

    def same_identity(self, other: BrowserSessionActor | None) -> bool:
        if other is None:
            return False
        if self.actor_id and other.actor_id:
            return self.kind == other.kind and self.actor_id == other.actor_id
        return self.kind == other.kind and self.source == other.source and self.kind != "unknown"

    def to_dict(self) -> dict[str, object]:
        payload: dict[str, object] = {"kind": self.kind}
        if self.actor_id is not None:
            payload["actor_id"] = self.actor_id
        if self.source is not None:
            payload["source"] = self.source
        return payload


@dataclass(frozen=True, slots=True, kw_only=True)
class BrowserSessionLease:
    lease_id: str
    holder: BrowserSessionActor
    action_kind: str | None = None
    acquired_at: datetime = field(default_factory=lambda: datetime.now(UTC))
    expires_at: datetime = field(
        default_factory=lambda: datetime.now(UTC) + timedelta(seconds=DEFAULT_BROWSER_SESSION_LEASE_TTL_SECONDS)
    )

    def __post_init__(self) -> None:
        lease_id = _normalize_optional_text(self.lease_id)
        if lease_id is None:
            raise ValueError("lease_id is required for browser session leases")
        object.__setattr__(self, "lease_id", lease_id)
        object.__setattr__(self, "holder", self.holder if isinstance(self.holder, BrowserSessionActor) else BrowserSessionActor())
        object.__setattr__(self, "action_kind", _normalize_optional_text(self.action_kind))
        acquired_at = _coerce_datetime(self.acquired_at)
        expires_at = _coerce_datetime(self.expires_at, default=acquired_at)
        if expires_at < acquired_at:
            expires_at = acquired_at
        object.__setattr__(self, "acquired_at", acquired_at)
        object.__setattr__(self, "expires_at", expires_at)

    @classmethod
    def from_payload(cls, payload: Any) -> BrowserSessionLease | None:
        if isinstance(payload, BrowserSessionLease):
            return payload
        if not isinstance(payload, dict):
            return None
        lease_id = _normalize_optional_text(payload.get("lease_id"))
        holder = BrowserSessionActor.from_payload(payload.get("holder"))
        if lease_id is None or holder is None:
            return None
        return cls(
            lease_id=lease_id,
            holder=holder,
            action_kind=_normalize_optional_text(payload.get("action_kind")),
            acquired_at=_coerce_datetime(payload.get("acquired_at") if isinstance(payload.get("acquired_at"), str) else None),
            expires_at=_coerce_datetime(payload.get("expires_at") if isinstance(payload.get("expires_at"), str) else None),
        )

    def is_expired(self, *, now: datetime | None = None) -> bool:
        current = _coerce_datetime(now)
        return self.expires_at <= current

    def to_dict(self, *, now: datetime | None = None) -> dict[str, object]:
        payload: dict[str, object] = {
            "lease_id": self.lease_id,
            "holder": self.holder.to_dict(),
            "acquired_at": self.acquired_at.isoformat(),
            "expires_at": self.expires_at.isoformat(),
            "expired": self.is_expired(now=now),
        }
        if self.action_kind is not None:
            payload["action_kind"] = self.action_kind
        return payload


def build_browser_last_actor(
    *,
    actor: BrowserSessionActor,
    action_kind: str | None,
    at: datetime | str | None = None,
    outcome: BrowserLeaseOutcome | str = "unknown",
) -> dict[str, object]:
    payload = actor.to_dict()
    normalized_action_kind = _normalize_optional_text(action_kind)
    if normalized_action_kind is not None:
        payload["action_kind"] = normalized_action_kind
    outcome_text = str(outcome or "unknown").strip().lower()
    if outcome_text not in {"succeeded", "failed", "released", "unknown"}:
        outcome_text = "unknown"
    payload["outcome"] = outcome_text
    payload["at"] = _timestamp(at)
    return payload


@dataclass(frozen=True, slots=True, kw_only=True)
class BrowserSessionOccupancy:
    state: BrowserOccupancyState = "available"
    last_actor: dict[str, object] | None = None
    active_lease: BrowserSessionLease | None = None
    takeover: dict[str, object] = field(default_factory=dict)
    recommended_action: str = "reuse_session"
    updated_at: datetime = field(default_factory=lambda: datetime.now(UTC))

    def __post_init__(self) -> None:
        state = str(self.state or "available").strip().lower()
        if state not in {"available", "occupied", "stale", "unknown"}:
            state = "unknown"
        object.__setattr__(self, "state", state)
        last_actor = dict(self.last_actor) if isinstance(self.last_actor, dict) else None
        object.__setattr__(self, "last_actor", last_actor)
        object.__setattr__(self, "takeover", dict(self.takeover or {}))
        object.__setattr__(self, "recommended_action", _normalize_optional_text(self.recommended_action) or "reuse_session")
        object.__setattr__(self, "updated_at", _coerce_datetime(self.updated_at))

    @classmethod
    def from_payload(cls, payload: Any) -> BrowserSessionOccupancy:
        if isinstance(payload, BrowserSessionOccupancy):
            return payload
        if not isinstance(payload, dict):
            return cls()
        return cls(
            state=str(payload.get("state") or "available"),  # type: ignore[arg-type]
            last_actor=dict(payload.get("last_actor")) if isinstance(payload.get("last_actor"), dict) else None,
            active_lease=BrowserSessionLease.from_payload(payload.get("active_lease")),
            takeover=dict(payload.get("takeover")) if isinstance(payload.get("takeover"), dict) else {},
            recommended_action=_normalize_optional_text(payload.get("recommended_action")) or "reuse_session",
            updated_at=_coerce_datetime(payload.get("updated_at") if isinstance(payload.get("updated_at"), str) else None),
        )

    def for_requester(
        self,
        requester: BrowserSessionActor | None = None,
        *,
        now: datetime | None = None,
    ) -> BrowserSessionOccupancy:
        current = _coerce_datetime(now)
        lease = self.active_lease
        if lease is None:
            takeover = {"allowed": True, "reason": "no_active_lease"}
            return BrowserSessionOccupancy(
                state="available",
                last_actor=self.last_actor,
                active_lease=None,
                takeover=takeover,
                recommended_action="reuse_session",
                updated_at=current,
            )

        if lease.is_expired(now=current):
            takeover = {"allowed": True, "reason": "lease_expired"}
            return BrowserSessionOccupancy(
                state="stale",
                last_actor=self.last_actor,
                active_lease=lease,
                takeover=takeover,
                recommended_action="take_over_or_release_stale_lease",
                updated_at=current,
            )

        if requester is not None and lease.holder.same_identity(requester):
            takeover = {"allowed": True, "reason": "same_actor"}
            return BrowserSessionOccupancy(
                state="occupied",
                last_actor=self.last_actor,
                active_lease=lease,
                takeover=takeover,
                recommended_action="continue_session",
                updated_at=current,
            )

        takeover = {
            "allowed": False,
            "reason": "active_lease_held_by_other_actor" if requester is not None else "active_lease_present",
        }
        return BrowserSessionOccupancy(
            state="occupied",
            last_actor=self.last_actor,
            active_lease=lease,
            takeover=takeover,
            recommended_action="wait_for_active_lease",
            updated_at=current,
        )

    def to_dict(self, *, now: datetime | None = None) -> dict[str, object]:
        current = _coerce_datetime(now)
        resolved = self.for_requester(now=current) if not self.takeover else self
        active_lease_payload = (
            resolved.active_lease.to_dict(now=current) if resolved.active_lease is not None else None
        )
        lease_summary: dict[str, object] = {"active": False}
        if active_lease_payload is not None:
            expired = bool(active_lease_payload.get("expired"))
            lease_summary = {"active": not expired, "expired": expired}
        payload: dict[str, object] = {
            "state": resolved.state,
            "lease": lease_summary,
            "takeover": dict(resolved.takeover),
            "recommended_action": resolved.recommended_action,
        }
        if resolved.last_actor is not None:
            payload["last_actor"] = dict(resolved.last_actor)
        if active_lease_payload is not None:
            payload["active_lease"] = active_lease_payload
        return payload
