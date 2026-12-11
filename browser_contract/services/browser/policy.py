from __future__ import annotations

from browser_contract.contracts.browser import (
    BrowserActionKind,
    BrowserActionRequest,
    BrowserPolicyContract,
    BrowserSessionContract,
    SurfaceAttachmentMode,
)
from browser_contract.services.browser.navigation_guard import assert_browser_navigation_allowed

_POINTER_ACTION_KINDS = frozenset({
    BrowserActionKind.CLICK,
    BrowserActionKind.DOUBLE_CLICK,
    BrowserActionKind.HOVER,
    BrowserActionKind.CHECK,
    BrowserActionKind.UNCHECK,
    BrowserActionKind.MOUSE_MOVE,
    BrowserActionKind.MOUSE_DOWN,
    BrowserActionKind.MOUSE_UP,
    BrowserActionKind.MOUSE_WHEEL,
    BrowserActionKind.DRAG_AND_DROP,
})
_TEXT_INPUT_ACTION_KINDS = frozenset({
    BrowserActionKind.TYPE,
    BrowserActionKind.FILL,
    BrowserActionKind.SELECT,
    BrowserActionKind.UPLOAD,
})
_KEY_INPUT_ACTION_KINDS = frozenset({
    BrowserActionKind.KEY,
    BrowserActionKind.PRESS,
    BrowserActionKind.KEY_DOWN,
    BrowserActionKind.KEY_UP,
    BrowserActionKind.DIALOG_ACCEPT,
    BrowserActionKind.DIALOG_DISMISS,
})
_SCROLL_ACTION_KINDS = frozenset({BrowserActionKind.SCROLL, BrowserActionKind.SCROLL_INTO_VIEW, BrowserActionKind.MOUSE_WHEEL})
_HISTORY_ACTION_KINDS = frozenset({
    BrowserActionKind.GO_BACK,
    BrowserActionKind.GO_FORWARD,
    BrowserActionKind.RELOAD,
    BrowserActionKind.TAB_NEW,
    BrowserActionKind.TAB_CLOSE,
    BrowserActionKind.TAB_SELECT,
    BrowserActionKind.RESIZE,
    BrowserActionKind.EMULATE,
})
_STATE_QUERY_ACTION_KINDS = frozenset({BrowserActionKind.GET_STATE, BrowserActionKind.WAIT, BrowserActionKind.FIND, BrowserActionKind.CONSOLE})
_SCRIPT_ACTION_KINDS = frozenset({BrowserActionKind.EXECUTE, BrowserActionKind.EVALUATE})

_POINTER_COMMANDS = frozenset({"click", "dblclick", "rightclick", "hover", "mousemove", "mousedown", "mouseup", "mousewheel", "drag_and_drop", "check", "uncheck"})
_TEXT_INPUT_COMMANDS = frozenset({"type", "input", "select", "upload"})
_HISTORY_COMMANDS = frozenset({"back", "switch", "close-tab", "new-tab", "resize"})
_STATE_QUERY_COMMANDS = frozenset({"state", "get", "extract", "wait", "cookies", "storage", "network", "record"})


class BrowserPolicyEvaluator:
    """Small, explicit policy gate for first-pass browser authority actions."""

    @staticmethod
    def assert_visible_attachment_requirement(
        policy: BrowserPolicyContract,
        browser_session: BrowserSessionContract,
    ) -> None:
        if policy.requires_visible_attachment and browser_session.attachment is not SurfaceAttachmentMode.VISIBLE:
            raise PermissionError("Browser policy requires a visible attachment")

    @staticmethod
    def assert_action_allowed(
        policy: BrowserPolicyContract,
        request: BrowserActionRequest,
        browser_session: BrowserSessionContract,
    ) -> None:
        BrowserPolicyEvaluator.assert_visible_attachment_requirement(policy, browser_session)

        if request.kind is BrowserActionKind.NAVIGATE:
            assert_browser_navigation_allowed(request.url, policy)
        if request.kind is BrowserActionKind.TAB_NEW:
            assert_browser_navigation_allowed(request.url or request.params.get("url") or "about:blank", policy)

        if request.kind in _POINTER_ACTION_KINDS and not policy.allows_pointer_actions:
            raise PermissionError("Pointer actions are disabled by policy")

        if request.kind in _TEXT_INPUT_ACTION_KINDS and not policy.allows_text_input:
            raise PermissionError("Text input is disabled by policy")

        if request.kind in _KEY_INPUT_ACTION_KINDS and not policy.allows_key_input:
            raise PermissionError("Key input is disabled by policy")

        if request.kind in _SCROLL_ACTION_KINDS and not policy.allows_scroll:
            raise PermissionError("Scroll actions are disabled by policy")

        if request.kind in _HISTORY_ACTION_KINDS and not policy.allows_history_navigation:
            raise PermissionError("History navigation is disabled by policy")

        if request.kind in {BrowserActionKind.SCREENSHOT, BrowserActionKind.OVERVIEW} and not policy.allows_screenshot:
            raise PermissionError("Screenshots are disabled by policy")

        if request.include_screenshot and request.kind is not BrowserActionKind.SCREENSHOT and not policy.allows_screenshot:
            raise PermissionError("Attached screenshots are disabled by policy")

        if request.kind in _STATE_QUERY_ACTION_KINDS and not policy.allows_state_query:
            raise PermissionError("Browser state queries are disabled by policy")

        if request.kind in _SCRIPT_ACTION_KINDS and not policy.allows_script_execution:
            raise PermissionError("Browser script execution is disabled by policy")

    @staticmethod
    def assert_native_command_allowed(
        command: str,
        params: dict[str, object] | None,
        policy: BrowserPolicyContract,
        browser_session: BrowserSessionContract,
    ) -> None:
        BrowserPolicyEvaluator.assert_visible_attachment_requirement(policy, browser_session)

        normalized_command = str(command or "").strip().lower()
        if normalized_command == "upload":
            raise PermissionError("Upload requires the typed browser upload action with file admission and exact target binding")
        normalized_params = dict(params or {})

        if normalized_command == "open":
            assert_browser_navigation_allowed(normalized_params.get("url"), policy)

        if normalized_command in _POINTER_COMMANDS and not policy.allows_pointer_actions:
            raise PermissionError("Pointer actions are disabled by policy")

        if normalized_command in _TEXT_INPUT_COMMANDS and not policy.allows_text_input:
            raise PermissionError("Text input is disabled by policy")

        if normalized_command in {"keys", "keydown", "keyup"} and not policy.allows_key_input:
            raise PermissionError("Key input is disabled by policy")

        if normalized_command in {"scroll", "mousewheel"} and not policy.allows_scroll:
            raise PermissionError("Scroll actions are disabled by policy")

        if normalized_command in _HISTORY_COMMANDS and not policy.allows_history_navigation:
            raise PermissionError("History navigation is disabled by policy")

        if normalized_command == "screenshot" and not policy.allows_screenshot:
            raise PermissionError("Screenshots are disabled by policy")

        if normalized_command in {"eval", "storage", "network", "record"} and not policy.allows_script_execution:
            raise PermissionError("Browser script execution is disabled by policy")

        if normalized_command == "cookies" and normalized_params.get("cookies_command") not in {"get", "export"} and not policy.allows_script_execution:
            raise PermissionError("Browser script execution is disabled by policy")

        if normalized_command in _STATE_QUERY_COMMANDS and not policy.allows_state_query:
            raise PermissionError("Browser state queries are disabled by policy")
