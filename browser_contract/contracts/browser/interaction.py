from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass(frozen=True, slots=True)
class BrowserDisplaySnapshotContract:
    """Typed browser render-surface snapshot used for coordinate stability."""

    viewport_width: int
    viewport_height: int
    page_width: int | None = None
    page_height: int | None = None
    scroll_x: int = 0
    scroll_y: int = 0
    origin_x: int = 0
    origin_y: int = 0
    device_scale_factor: float | None = None
    target_id: str | None = None
    current_url: str | None = None
    current_title: str | None = None

    def to_dict(self) -> dict[str, Any]:
        payload = {
            "viewport_width": self.viewport_width,
            "viewport_height": self.viewport_height,
            "page_width": self.page_width,
            "page_height": self.page_height,
            "scroll_x": self.scroll_x,
            "scroll_y": self.scroll_y,
            "origin_x": self.origin_x,
            "origin_y": self.origin_y,
            "device_scale_factor": self.device_scale_factor,
            "target_id": self.target_id,
            "current_url": self.current_url,
            "current_title": self.current_title,
        }
        return {key: value for key, value in payload.items() if value is not None}


@dataclass(frozen=True, slots=True)
class BrowserCoordinateTransformContract:
    """Resolved coordinate transform against the live browser display snapshot."""

    requested_x: int
    requested_y: int
    resolved_x: int
    resolved_y: int
    clamped: bool
    display_snapshot: BrowserDisplaySnapshotContract

    def to_dict(self) -> dict[str, Any]:
        return {
            "requested_x": self.requested_x,
            "requested_y": self.requested_y,
            "resolved_x": self.resolved_x,
            "resolved_y": self.resolved_y,
            "clamped": self.clamped,
            "display_snapshot": self.display_snapshot.to_dict(),
        }


@dataclass(frozen=True, slots=True)
class BrowserResolvedTargetContract:
    """Live resolved browser target payload used by semantic/ref actions."""

    source: str
    x: int
    y: int
    left: int
    top: int
    right: int
    bottom: int
    width: int
    height: int
    role: str | None = None
    name: str | None = None
    text: str | None = None
    description: str | None = None
    context_text: str | None = None
    tag: str | None = None
    href: str | None = None
    src: str | None = None
    display_snapshot: BrowserDisplaySnapshotContract | None = None

    def to_dict(self) -> dict[str, Any]:
        payload = {
            "source": self.source,
            "x": self.x,
            "y": self.y,
            "left": self.left,
            "top": self.top,
            "right": self.right,
            "bottom": self.bottom,
            "width": self.width,
            "height": self.height,
            "role": self.role,
            "name": self.name,
            "text": self.text,
            "description": self.description,
            "context_text": self.context_text,
            "tag": self.tag,
            "href": self.href,
            "src": self.src,
            "display_snapshot": self.display_snapshot.to_dict() if self.display_snapshot is not None else None,
        }
        return {key: value for key, value in payload.items() if value is not None}


@dataclass(frozen=True, slots=True)
class BrowserActionVerificationContract:
    """Structured post-action verification summary."""

    changed: bool
    settled: bool
    before: dict[str, Any] = field(default_factory=dict)
    after: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "changed": self.changed,
            "settled": self.settled,
            "before": dict(self.before),
            "after": dict(self.after),
        }
