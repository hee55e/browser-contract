from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from browser_contract._compat import UTC

from .enums import (
    BrowserRuntimeMode,
    BrowserTransport,
    SurfaceAttachmentMode,
    SurfaceKind,
    SurfaceSessionStatus,
)


@dataclass(frozen=True, slots=True)
class SurfaceSessionContract:
    """Canonical control-plane session identity for a controllable surface."""

    surface_session_id: str
    surface_kind: SurfaceKind
    runtime_mode: BrowserRuntimeMode
    transport: BrowserTransport
    attachment: SurfaceAttachmentMode
    status: SurfaceSessionStatus = SurfaceSessionStatus.PENDING
    browser_session_id: str | None = None
    viewport_id: str | None = None
    user_id: str | None = None
    owner_profile_id: str | None = None
    bound_ai_id: str | None = None
    browser_workspace_id: str | None = None
    spatial_mode: str | None = None
    authority_profile: str | None = None
    authority_owner_kind: str | None = None
    semantic_owner_id: str | None = None
    operator_ai_id: str | None = None
    handoff_policy: str | None = None
    interrupt_policy: str | None = None
    occupancy: dict[str, Any] | None = None
    created_at: datetime = field(default_factory=lambda: datetime.now(UTC))
    updated_at: datetime = field(default_factory=lambda: datetime.now(UTC))

    def to_dict(self) -> dict[str, Any]:
        payload = {
            "surface_session_id": self.surface_session_id,
            "surface_kind": self.surface_kind.value,
            "runtime_mode": self.runtime_mode.value,
            "transport": self.transport.value,
            "attachment": self.attachment.value,
            "status": self.status.value,
            "browser_session_id": self.browser_session_id,
            "viewport_id": self.viewport_id,
            "user_id": self.user_id,
            "owner_profile_id": self.owner_profile_id,
            "bound_ai_id": self.bound_ai_id,
            "browser_workspace_id": self.browser_workspace_id,
            "spatial_mode": self.spatial_mode,
            "authority_profile": self.authority_profile,
            "authority_owner_kind": self.authority_owner_kind,
            "semantic_owner_id": self.semantic_owner_id,
            "operator_ai_id": self.operator_ai_id,
            "handoff_policy": self.handoff_policy,
            "interrupt_policy": self.interrupt_policy,
            "occupancy": dict(self.occupancy) if isinstance(self.occupancy, dict) else None,
            "created_at": self.created_at.isoformat(),
            "updated_at": self.updated_at.isoformat(),
        }
        return {key: value for key, value in payload.items() if value is not None}
