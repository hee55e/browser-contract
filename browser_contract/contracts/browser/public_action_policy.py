"""Public browser action -> connector policy family SSOT.

The public ``browser`` UTCP schema owns the action vocabulary the model can call.
``BROWSER_CONFIG.dangerous_actions`` owns the policy vocabulary users configure.
Every public action resolves here to one or more policy families, so the Tool
Gate never treats a schema-exposed action as unknown, and a saved deny/ask on an
existing family keeps covering the actions that belong to it. When an action
belongs to several families the most restrictive saved policy wins.
"""

from __future__ import annotations

from collections.abc import Mapping
from types import MappingProxyType

_PAGE_INPUT_ACTIONS = (
    "click",
    "double_click",
    "hover",
    "check",
    "uncheck",
    "type",
    "fill",
    "press",
    "key",
    "keydown",
    "keyup",
    "evaluate",
    "wait",
    "scrollIntoView",
    "scroll",
    "mousewheel",
    "mousemove",
    "mousedown",
    "mouseup",
    "upload",
    "select",
    "dialog_accept",
    "dialog_dismiss",
    "drag_and_drop",
    "resize",
    "emulate",
)

BROWSER_PUBLIC_ACTION_POLICY_FAMILIES: Mapping[str, tuple[str, ...]] = MappingProxyType(
    {
        "discover": ("discover",),
        "open": ("open",),
        "close": ("stop",),
        "navigate": ("navigate",),
        "go_back": ("navigate",),
        "go_forward": ("navigate",),
        "reload": ("navigate",),
        "snapshot": ("snapshot",),
        "find": ("snapshot",),
        "extract": ("extract",),
        "screenshot": ("screenshot",),
        "overview": ("overview",),
        "get_state": ("get_state",),
        "console": ("get_state",),
        "download": ("asset_capture",),
        "tabs": ("tabs",),
        # A new tab loads a caller-chosen URL, so a navigate deny/ask also applies.
        "tab_new": ("tabs", "navigate"),
        "tab_select": ("tabs",),
        "tab_close": ("tabs",),
        "network": ("network",),
        "record": ("record",),
        "sequence": ("sequence",),
        **{action: ("act",) for action in _PAGE_INPUT_ACTIONS},
    }
)

# Model-shaped step aliases accepted by ``action=sequence``.
BROWSER_SEQUENCE_STEP_KIND_ALIASES: Mapping[str, str] = MappingProxyType({"enter": "press"})


def resolve_browser_sequence_step_kind(payload: Mapping[str, object]) -> str | None:
    """Single step-kind owner for the Tool Gate and the dispatcher.

    A public ``action`` names the step; ``kind`` is then that step's own
    sub-kind (for example the extract kind). Legacy steps without a public
    action (``{"kind": "click"}`` or ``{"action": "act", "kind": "click"}``)
    keep ``kind`` as the step name. Returned names keep their public casing
    (``scrollIntoView``).
    """
    raw_action = str(payload.get("action") or "").strip()
    raw_kind = str(payload.get("kind") or "").strip()
    step = raw_action if raw_action and raw_action.lower() not in {"act", "sequence"} else raw_kind
    if not step:
        return None
    return BROWSER_SEQUENCE_STEP_KIND_ALIASES.get(step.lower(), step)

# Compatibility-shell action names that name a policy family directly.
_INTERNAL_POLICY_FAMILY_ALIASES: Mapping[str, tuple[str, ...]] = MappingProxyType(
    {
        "act": ("act",),
        "status": ("status",),
        "stop": ("stop",),
        "asset_capture": ("asset_capture",),
    }
)

_NORMALIZED_FAMILIES: Mapping[str, tuple[str, ...]] = MappingProxyType(
    {
        **{action.lower(): families for action, families in BROWSER_PUBLIC_ACTION_POLICY_FAMILIES.items()},
        **_INTERNAL_POLICY_FAMILY_ALIASES,
    }
)


def normalize_browser_action_name(action: object) -> str:
    return str(action or "").strip().lower().replace("-", "_")


def resolve_browser_action_policy_families(action: object) -> tuple[str, ...]:
    """Return the policy families for a public or compatibility action name.

    Unknown names return an empty tuple; callers must fail closed.
    """
    return _NORMALIZED_FAMILIES.get(normalize_browser_action_name(action), ())


__all__ = [
    "BROWSER_PUBLIC_ACTION_POLICY_FAMILIES",
    "BROWSER_SEQUENCE_STEP_KIND_ALIASES",
    "normalize_browser_action_name",
    "resolve_browser_action_policy_families",
    "resolve_browser_sequence_step_kind",
]
