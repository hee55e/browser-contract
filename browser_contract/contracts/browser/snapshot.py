from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from .enums import BrowserRefsMode, BrowserSnapshotFormat
from .subscription import BrowserTargetIdentity


@dataclass(frozen=True, slots=True)
class BrowserSnapshotStats:
    """Basic browser snapshot metrics."""

    lines: int = 0
    chars: int = 0
    refs: int = 0
    interactive: int = 0

    def to_dict(self) -> dict[str, int]:
        return {
            "lines": self.lines,
            "chars": self.chars,
            "refs": self.refs,
            "interactive": self.interactive,
        }


@dataclass(frozen=True, slots=True)
class BrowserSnapshotOptions:
    """Minimal browser snapshot options."""

    interactive: bool = False
    compact: bool = True
    depth: int = 6
    max_chars: int | None = 12000
    refs_mode: BrowserRefsMode = BrowserRefsMode.ROLE
    # Read-only subtree view: traversal starts at this exact live element and
    # only elements already present in the latest full snapshot keep their ref
    # ids ((element_token, ref_id) pairs). The ref cache is never replaced.
    root_element_token: str | None = None
    known_ref_ids: tuple[tuple[str, str], ...] = ()
    # Owner element tokens of the frame document holding root_element_token; empty for the top document.
    root_frame_path: tuple[str, ...] = ()
    # Session ref ledger for a full snapshot, filled by the ref owner (authority):
    # an element keeps its ref id across snapshots ((element_token, ref_id) pairs)
    # and an id already shown is never given to another element. Owner-local, so
    # it is not part of to_dict/from_payload.
    stable_ref_ids: tuple[tuple[str, str], ...] = ()
    issued_ref_ids: frozenset[str] = frozenset()

    def to_dict(self) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "interactive": self.interactive,
            "compact": self.compact,
            "depth": self.depth,
            "max_chars": self.max_chars,
            "refs_mode": self.refs_mode.value,
        }
        if self.root_element_token is not None:
            payload["root_element_token"] = self.root_element_token
            payload["known_ref_ids"] = [list(pair) for pair in self.known_ref_ids]
            if self.root_frame_path:
                payload["root_frame_path"] = list(self.root_frame_path)
        return payload

    @classmethod
    def from_payload(cls, payload: Any) -> "BrowserSnapshotOptions":
        values = dict(payload) if isinstance(payload, dict) else {}
        refs_mode = values.get("refs_mode", BrowserRefsMode.ROLE)
        if not isinstance(refs_mode, BrowserRefsMode):
            refs_mode = BrowserRefsMode(str(refs_mode or BrowserRefsMode.ROLE.value).strip().lower())

        def _boolean(name: str, default: bool) -> bool:
            raw_value = values.get(name, default)
            if isinstance(raw_value, bool):
                return raw_value
            if isinstance(raw_value, int) and raw_value in {0, 1}:
                return bool(raw_value)
            raise ValueError(f"Browser snapshot option '{name}' must be a boolean")

        root_element_token = values.get("root_element_token")
        if root_element_token is not None and (not isinstance(root_element_token, str) or not root_element_token.strip()):
            raise ValueError("Browser snapshot option 'root_element_token' must be a non-empty string")
        known_ref_ids: list[tuple[str, str]] = []
        for pair in values.get("known_ref_ids") or ():
            if (
                not isinstance(pair, (list, tuple))
                or len(pair) != 2
                or not all(isinstance(item, str) and item for item in pair)
            ):
                raise ValueError("Browser snapshot option 'known_ref_ids' must contain [element_token, ref] string pairs")
            known_ref_ids.append((pair[0], pair[1]))
        if known_ref_ids and root_element_token is None:
            raise ValueError("Browser snapshot option 'known_ref_ids' requires root_element_token")
        raw_frame_path = values.get("root_frame_path") or ()
        if not isinstance(raw_frame_path, (list, tuple)) or not all(isinstance(item, str) and item.strip() for item in raw_frame_path):
            raise ValueError("Browser snapshot option 'root_frame_path' must be a list of element tokens")
        if raw_frame_path and root_element_token is None:
            raise ValueError("Browser snapshot option 'root_frame_path' requires root_element_token")

        return cls(
            interactive=_boolean("interactive", False),
            compact=_boolean("compact", True),
            depth=max(0, int(values.get("depth", 6))),
            max_chars=None if values.get("max_chars") is None else max(0, int(values.get("max_chars"))),
            refs_mode=refs_mode,
            root_element_token=root_element_token,
            known_ref_ids=tuple(known_ref_ids),
            root_frame_path=tuple(item.strip() for item in raw_frame_path),
        )


@dataclass(frozen=True, slots=True)
class BrowserSnapshotRef:
    """Reference entry extracted from a browser snapshot."""

    role: str
    name: str | None = None
    nth: int | None = None
    x: int | None = None
    y: int | None = None
    left: int | None = None
    top: int | None = None
    right: int | None = None
    bottom: int | None = None
    width: int | None = None
    height: int | None = None
    semantic_ref: str | None = None
    visual_anchor: str | None = None
    selector_hint: str | None = None
    element_token: str | None = None
    # Owner element tokens from the top document down to the frame holding this element.
    frame_path: tuple[str, ...] | None = None

    def __post_init__(self) -> None:
        if self.frame_path is not None:
            tokens = tuple(self.frame_path)
            if not tokens or not all(isinstance(token, str) and token.strip() for token in tokens):
                raise ValueError("BrowserSnapshotRef frame_path must be a nonempty chain of element tokens")
            object.__setattr__(self, "frame_path", tuple(token.strip() for token in tokens))

    def to_dict(self) -> dict[str, Any]:
        payload = {
            "role": self.role,
            "name": self.name,
            "nth": self.nth,
            "x": self.x,
            "y": self.y,
            "left": self.left,
            "top": self.top,
            "right": self.right,
            "bottom": self.bottom,
            "width": self.width,
            "height": self.height,
            "semantic_ref": self.semantic_ref,
            "visual_anchor": self.visual_anchor,
            "selector_hint": self.selector_hint,
            "element_token": self.element_token,
            "frame_path": list(self.frame_path) if self.frame_path else None,
        }
        return {key: value for key, value in payload.items() if value is not None}


    @classmethod
    def from_payload(cls, payload: Any) -> "BrowserSnapshotRef | None":
        if not isinstance(payload, dict):
            return None
        role = str(payload.get("role") or "").strip()
        if not role:
            return None
        return cls(
            role=role,
            name=payload.get("name"),
            nth=payload.get("nth"),
            x=payload.get("x"),
            y=payload.get("y"),
            left=payload.get("left"),
            top=payload.get("top"),
            right=payload.get("right"),
            bottom=payload.get("bottom"),
            width=payload.get("width"),
            height=payload.get("height"),
            semantic_ref=payload.get("semantic_ref"),
            visual_anchor=payload.get("visual_anchor"),
            selector_hint=payload.get("selector_hint", payload.get("selector")),
            element_token=payload.get("element_token"),
            frame_path=tuple(payload["frame_path"]) if isinstance(payload.get("frame_path"), (list, tuple)) and payload.get("frame_path") else None,
        )


@dataclass(frozen=True, slots=True)
class BrowserSnapshotContract:
    """Future-facing browser snapshot contract."""

    browser_session_id: str
    format: BrowserSnapshotFormat
    snapshot: str
    refs_mode: BrowserRefsMode | None = None
    refs: dict[str, BrowserSnapshotRef] = field(default_factory=dict)
    truncated: bool = False
    stats: BrowserSnapshotStats = field(default_factory=BrowserSnapshotStats)
    current_url: str | None = None
    current_title: str | None = None
    target_identity: BrowserTargetIdentity | None = None
    # Set only for a read-only subtree view; such a snapshot never replaces the ref cache.
    root_ref: str | None = None

    def to_dict(self) -> dict[str, Any]:
        payload = {
            "browser_session_id": self.browser_session_id,
            "format": self.format.value,
            "snapshot": self.snapshot,
            "refs_mode": self.refs_mode.value if self.refs_mode else None,
            "refs": {key: value.to_dict() for key, value in self.refs.items()},
            "truncated": self.truncated,
            "stats": self.stats.to_dict(),
            "current_url": self.current_url,
            "current_title": self.current_title,
            "root_ref": self.root_ref,
            "partial": True if self.root_ref is not None else None,
        }
        return {key: value for key, value in payload.items() if value is not None}


    def to_runtime_payload(self) -> dict[str, Any]:
        payload = self.to_dict()
        if self.target_identity is not None:
            payload["target_identity"] = self.target_identity.to_dict()
        return payload

    @classmethod
    def from_runtime_payload(cls, payload: Any) -> "BrowserSnapshotContract":
        if not isinstance(payload, dict):
            raise ValueError("Browser snapshot runtime payload must be an object")
        raw_refs = payload.get("refs") if isinstance(payload.get("refs"), dict) else {}
        refs = {
            str(key): ref
            for key, value in raw_refs.items()
            if (ref := BrowserSnapshotRef.from_payload(value)) is not None
        }
        raw_stats = payload.get("stats") if isinstance(payload.get("stats"), dict) else {}
        raw_identity = payload.get("target_identity") if isinstance(payload.get("target_identity"), dict) else {}
        refs_mode = payload.get("refs_mode")
        return cls(
            browser_session_id=str(payload.get("browser_session_id") or ""),
            format=BrowserSnapshotFormat(str(payload.get("format") or BrowserSnapshotFormat.AI.value)),
            snapshot=str(payload.get("snapshot") or ""),
            refs_mode=BrowserRefsMode(str(refs_mode)) if refs_mode else None,
            refs=refs,
            truncated=bool(payload.get("truncated", False)),
            stats=BrowserSnapshotStats(
                lines=int(raw_stats.get("lines") or 0),
                chars=int(raw_stats.get("chars") or 0),
                refs=int(raw_stats.get("refs") or 0),
                interactive=int(raw_stats.get("interactive") or 0),
            ),
            current_url=payload.get("current_url"),
            current_title=payload.get("current_title"),
            target_identity=BrowserTargetIdentity(
                target_id=raw_identity.get("target_id"),
                url=raw_identity.get("url"),
                title=raw_identity.get("title"),
                epoch=int(raw_identity.get("epoch") or 0),
            ) if raw_identity else None,
            root_ref=payload.get("root_ref") if isinstance(payload.get("root_ref"), str) else None,
        )