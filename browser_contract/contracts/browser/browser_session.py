from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from browser_contract._compat import UTC

from .enums import (
    BrowserProfileStrategy,
    BrowserRuntimeMode,
    BrowserTransport,
    SurfaceAttachmentMode,
    SurfaceSessionStatus,
)


@dataclass(frozen=True, slots=True)
class BrowserSessionCapabilities:
    """Feature flags for a concrete browser runtime adapter."""

    supports_navigation: bool = False
    supports_screenshot: bool = False
    supports_coordinate_actions: bool = False
    supports_text_input: bool = False
    supports_key_input: bool = False
    supports_scroll: bool = False
    supports_history_navigation: bool = False
    supports_script_execution: bool = False
    supports_state_query: bool = False
    supports_snapshot: bool = False
    supports_ref_actions: bool = False
    supports_raw_mouse: bool = False
    supports_raw_keyboard: bool = False
    supports_drag_and_drop: bool = False
    supports_network_interception: bool = False
    supports_storage_management: bool = False
    supports_recording: bool = False

    def to_dict(self) -> dict[str, bool]:
        return {
            "supports_navigation": self.supports_navigation,
            "supports_screenshot": self.supports_screenshot,
            "supports_coordinate_actions": self.supports_coordinate_actions,
            "supports_text_input": self.supports_text_input,
            "supports_key_input": self.supports_key_input,
            "supports_scroll": self.supports_scroll,
            "supports_history_navigation": self.supports_history_navigation,
            "supports_script_execution": self.supports_script_execution,
            "supports_state_query": self.supports_state_query,
            "supports_snapshot": self.supports_snapshot,
            "supports_ref_actions": self.supports_ref_actions,
            "supports_raw_mouse": self.supports_raw_mouse,
            "supports_raw_keyboard": self.supports_raw_keyboard,
            "supports_drag_and_drop": self.supports_drag_and_drop,
            "supports_network_interception": self.supports_network_interception,
            "supports_storage_management": self.supports_storage_management,
            "supports_recording": self.supports_recording,
        }


@dataclass(frozen=True, slots=True)
class BrowserSessionContract:
    """Canonical browser-domain session state independent of viewport identity."""

    browser_session_id: str
    surface_session_id: str
    runtime_mode: BrowserRuntimeMode
    transport: BrowserTransport
    attachment: SurfaceAttachmentMode
    status: SurfaceSessionStatus = SurfaceSessionStatus.PENDING
    viewport_id: str | None = None
    profile_strategy: BrowserProfileStrategy | None = None
    current_target_id: str | None = None
    current_url: str | None = None
    current_title: str | None = None
    is_connected: bool = False
    spatial_mode: str | None = None
    authority_profile: str | None = None
    authority_owner_kind: str | None = None
    semantic_owner_id: str | None = None
    operator_ai_id: str | None = None
    handoff_policy: str | None = None
    interrupt_policy: str | None = None
    browser_workspace_id: str | None = None
    occupancy: dict[str, Any] | None = None
    target_control: dict[str, Any] | None = None
    capabilities: BrowserSessionCapabilities = field(default_factory=BrowserSessionCapabilities)
    created_at: datetime = field(default_factory=lambda: datetime.now(UTC))
    updated_at: datetime = field(default_factory=lambda: datetime.now(UTC))

    def to_dict(self) -> dict[str, Any]:
        payload = {
            "browser_session_id": self.browser_session_id,
            "surface_session_id": self.surface_session_id,
            "runtime_mode": self.runtime_mode.value,
            "transport": self.transport.value,
            "attachment": self.attachment.value,
            "status": self.status.value,
            "viewport_id": self.viewport_id,
            "profile_strategy": self.profile_strategy.value if self.profile_strategy else None,
            "current_target_id": self.current_target_id,
            "current_url": self.current_url,
            "current_title": self.current_title,
            "is_connected": self.is_connected,
            "spatial_mode": self.spatial_mode,
            "authority_profile": self.authority_profile,
            "authority_owner_kind": self.authority_owner_kind,
            "semantic_owner_id": self.semantic_owner_id,
            "operator_ai_id": self.operator_ai_id,
            "handoff_policy": self.handoff_policy,
            "interrupt_policy": self.interrupt_policy,
            "browser_workspace_id": self.browser_workspace_id,
            "occupancy": dict(self.occupancy) if isinstance(self.occupancy, dict) else None,
            "target_control": dict(self.target_control) if isinstance(self.target_control, dict) else None,
            "capabilities": self.capabilities.to_dict(),
            "created_at": self.created_at.isoformat(),
            "updated_at": self.updated_at.isoformat(),
        }
        return {key: value for key, value in payload.items() if value is not None}
