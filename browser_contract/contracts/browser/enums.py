from __future__ import annotations

from enum import Enum
from typing import Any


CANONICAL_VISIBLE_BROWSER_SLOT_TYPE = "chromium_browser"
VISIBLE_BROWSER_SLOT_TYPE_ALIASES = frozenset({
    CANONICAL_VISIBLE_BROWSER_SLOT_TYPE,
    "electron_browser",
    "electron-browser",
})


def canonicalize_visible_browser_slot_type(slot_type: str | None) -> str | None:
    if slot_type is None:
        return None
    normalized = str(slot_type).strip()
    if not normalized:
        return None
    if normalized in VISIBLE_BROWSER_SLOT_TYPE_ALIASES:
        return CANONICAL_VISIBLE_BROWSER_SLOT_TYPE
    return normalized


def visible_browser_slot_type_matches(requested_slot_type: str | None, actual_slot_type: str | None) -> bool:
    return canonicalize_visible_browser_slot_type(requested_slot_type) == canonicalize_visible_browser_slot_type(actual_slot_type)


class SurfaceKind(str, Enum):
    """Top-level controllable surface kinds."""

    BROWSER = "browser"


class SurfaceSessionStatus(str, Enum):
    """Canonical control-plane status for surface/browser sessions."""

    PENDING = "pending"
    RUNNING = "running"
    PAUSED = "paused"
    STOPPED = "stopped"
    ERROR = "error"


class BrowserRuntimeMode(str, Enum):
    """Concrete browser runtime modes."""

    CHROMIUM_ATTACHED = "chromium_attached"
    EXISTING_SESSION = "existing_session"
    MANAGED_PERSISTENT = "managed_persistent"
    EPHEMERAL = "ephemeral"
    REMOTE_PROXY = "remote_proxy"
    REMOTE_CDP = "remote_cdp"


class BrowserTransport(str, Enum):
    """Transport/backend kinds used by browser runtimes."""

    ELECTRON_WEBSOCKET = "electron_ws"
    CHROME_MCP = "chrome_mcp"
    CDP = "cdp"
    PROXY_RPC = "proxy_rpc"
    PLAYWRIGHT_MANAGED = "playwright_managed"


class SurfaceAttachmentMode(str, Enum):
    """Whether the surface is visibly attached to a viewport."""

    VISIBLE = "visible"
    DETACHED = "detached"


class BrowserProfileStrategy(str, Enum):
    """Persistence/login strategies for browser profiles."""

    USER_REUSE = "user_reuse"
    MANAGED_PERSISTENT = "managed_persistent"
    EPHEMERAL = "ephemeral"


class BrowserSnapshotFormat(str, Enum):
    """Supported snapshot formats for future browser runtimes."""

    AI = "ai"
    ARIA = "aria"


class BrowserRefsMode(str, Enum):
    """Reference generation modes for browser snapshots."""

    ROLE = "role"
    SEMANTIC = "semantic"
    ARIA = "aria"


class BrowserExtractKind(str, Enum):
    """Structured browser extraction kinds for AI-friendly result recovery."""

    VISIBLE_MEDIA = "visible_media"
    CARDS = "cards"
    TEXT_EXCERPT = "text_excerpt"
    TEXT = "text"
    VISIBLE_TEXT = "visible_text"
    MARKDOWN = "markdown"
    CONTENT = "content"
    LATEST_TEXT_RESULT = "latest_text_result"
    LATEST_RESULT = "latest_result"
    LATEST_GENERATED_ASSETS = "latest_generated_assets"


class BrowserActionKind(str, Enum):
    """Browser manipulation actions supported by the browser tooling."""

    NAVIGATE = "navigate"
    CLICK = "click"
    DOUBLE_CLICK = "double_click"
    FIND = "find"
    CONSOLE = "console"
    EMULATE = "emulate"
    HOVER = "hover"
    CHECK = "check"
    UNCHECK = "uncheck"
    TYPE = "type"
    KEY = "key"
    PRESS = "press"
    SELECT = "select"
    WAIT = "wait"
    SCROLL_INTO_VIEW = "scrollIntoView"
    SCROLL = "scroll"
    MOUSE_MOVE = "mousemove"
    MOUSE_DOWN = "mousedown"
    MOUSE_UP = "mouseup"
    MOUSE_WHEEL = "mousewheel"
    KEY_DOWN = "keydown"
    KEY_UP = "keyup"
    DRAG_AND_DROP = "drag_and_drop"
    FILL = "fill"
    UPLOAD = "upload"
    DIALOG_ACCEPT = "dialog_accept"
    DIALOG_DISMISS = "dialog_dismiss"
    TAB_NEW = "tab_new"
    TAB_CLOSE = "tab_close"
    TAB_SELECT = "tab_select"
    RESIZE = "resize"
    SCREENSHOT = "screenshot"
    OVERVIEW = "overview"
    GET_STATE = "get_state"
    GO_BACK = "go_back"
    GO_FORWARD = "go_forward"
    RELOAD = "reload"
    EXECUTE = "execute"
    EVALUATE = "evaluate"


def normalize_browser_runtime_mode(value: Any) -> str | None:
    if value is None:
        return None
    normalized = str(value).strip()
    if not normalized:
        return None
    return normalized
