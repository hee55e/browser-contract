"""Bounded browser observed-state helpers.

This module is the browser-domain owner for compact observability state.  It does
not install runtime event hooks by itself; adapters/bridges record events here
and public tool payloads consume only the compact summary.
"""

from __future__ import annotations

from collections.abc import Mapping
from datetime import datetime
from typing import Any

from browser_contract._compat import UTC

OBSERVED_STATE_TABLE_KEY = "observed_state"

_BROWSER_OBSERVED_CAPS = {
    "console": 500,
    "page_errors": 200,
    "network": 500,
    "dialogs_recent": 20,
    "file_choosers": 20,
}
_BROWSER_OBSERVED_KINDS = frozenset({"console", "page_error", "network", "dialog", "file_chooser"})


def _utc_now_iso() -> str:
    return datetime.now(UTC).isoformat()


def empty_browser_observed_state() -> dict[str, Any]:
    return {
        "console": [],
        "page_errors": [],
        "network": [],
        "dialogs": {
            "pending": None,
            "recent": [],
        },
        # Choosers the runtime intercepted instead of letting the OS dialog open. They are
        # the only record that a click asked for a file, so they are carried, not
        # summarised away.
        "file_choosers": [],
    }


def _as_mapping(value: Any) -> dict[str, Any]:
    return dict(value) if isinstance(value, Mapping) else {}


def normalize_browser_observed_state(value: Any) -> dict[str, Any]:
    state = empty_browser_observed_state()
    source = _as_mapping(value)
    for key in ("console", "page_errors", "network", "file_choosers"):
        items = source.get(key)
        if isinstance(items, list):
            cap = _BROWSER_OBSERVED_CAPS[key]
            state[key] = [_as_mapping(item) for item in items[-cap:]]
    dialogs = _as_mapping(source.get("dialogs"))
    pending = dialogs.get("pending")
    state["dialogs"]["pending"] = _as_mapping(pending) if isinstance(pending, Mapping) else None
    recent = dialogs.get("recent")
    if isinstance(recent, list):
        cap = _BROWSER_OBSERVED_CAPS["dialogs_recent"]
        state["dialogs"]["recent"] = [_as_mapping(item) for item in recent[-cap:]]
    return state


def _base_event(kind: str, event: Mapping[str, Any] | None) -> dict[str, Any]:
    payload = dict(event or {})
    payload["kind"] = kind
    payload.setdefault("observed_at", _utc_now_iso())
    return payload


def _compact_message(event: Mapping[str, Any] | None) -> str | None:
    payload = _as_mapping(event)
    for key in ("message", "text", "url", "type"):
        value = payload.get(key)
        if value not in (None, ""):
            text = str(value)
            return text if len(text) <= 240 else text[:237] + "..."
    return None


def append_browser_observed_event(
    state: Any,
    *,
    kind: str,
    event: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    if kind not in _BROWSER_OBSERVED_KINDS:
        raise ValueError(f"Unsupported browser observed-state event kind: {kind}")
    normalized = normalize_browser_observed_state(state)
    payload = _base_event(kind, event)
    if kind == "console":
        normalized["console"].append(payload)
        normalized["console"] = normalized["console"][-_BROWSER_OBSERVED_CAPS["console"] :]
    elif kind == "page_error":
        normalized["page_errors"].append(payload)
        normalized["page_errors"] = normalized["page_errors"][-_BROWSER_OBSERVED_CAPS["page_errors"] :]
    elif kind == "network":
        normalized["network"].append(payload)
        normalized["network"] = normalized["network"][-_BROWSER_OBSERVED_CAPS["network"] :]
    elif kind == "file_chooser":
        normalized["file_choosers"].append(payload)
        normalized["file_choosers"] = normalized["file_choosers"][-_BROWSER_OBSERVED_CAPS["file_choosers"] :]
    elif kind == "dialog":
        status = str(payload.get("status") or "pending")
        if status == "pending":
            normalized["dialogs"]["pending"] = payload
        else:
            normalized["dialogs"]["recent"].append(payload)
            normalized["dialogs"]["recent"] = normalized["dialogs"]["recent"][-_BROWSER_OBSERVED_CAPS["dialogs_recent"] :]
            if normalized["dialogs"].get("pending"):
                pending_id = normalized["dialogs"]["pending"].get("dialog_id")
                if pending_id is None or pending_id == payload.get("dialog_id"):
                    normalized["dialogs"]["pending"] = None
    return normalized


def compact_browser_observed_state(value: Any) -> dict[str, Any] | None:
    state = normalize_browser_observed_state(value)
    console = state["console"]
    page_errors = state["page_errors"]
    network = state["network"]
    dialogs = state["dialogs"]
    file_choosers = state["file_choosers"]
    pending_dialog = dialogs.get("pending")
    recent_dialogs = dialogs.get("recent") or []
    summary: dict[str, Any] = {
        "console": {"recent_count": len(console)},
        "errors": {"recent_count": len(page_errors)},
        "network": {"recent_count": len(network)},
        "dialogs": {
            "pending": 1 if pending_dialog else 0,
            "recent_count": len(recent_dialogs),
        },
    }
    if file_choosers:
        latest = file_choosers[-1]
        summary["file_choosers"] = {
            "recent_count": len(file_choosers),
            **{key: latest[key] for key in ("mode", "kind", "frame_id") if latest.get(key) not in (None, "")},
        }
    if console:
        summary["console"]["latest_message"] = _compact_message(console[-1])
        if console[-1].get("level"):
            summary["console"]["latest_level"] = str(console[-1].get("level"))
    if page_errors:
        summary["errors"]["latest_message"] = _compact_message(page_errors[-1])
    failed_network = [item for item in network if item.get("failed") or item.get("error") or item.get("status") in (0, "0", "failed")]
    if failed_network:
        summary["network"]["failed_recent_count"] = len(failed_network)
        summary["network"]["latest_failure"] = _compact_message(failed_network[-1])
    if pending_dialog:
        pending_summary = {
            "type": pending_dialog.get("type"),
            "message": _compact_message(pending_dialog),
        }
        summary["dialogs"]["pending_dialog"] = {
            key: value for key, value in pending_summary.items() if value not in (None, "")
        }
    if not any(
        (
            summary["console"]["recent_count"],
            summary["errors"]["recent_count"],
            summary["network"]["recent_count"],
            summary["dialogs"]["pending"],
            summary["dialogs"]["recent_count"],
            len(file_choosers),
        )
    ):
        return None
    return summary
