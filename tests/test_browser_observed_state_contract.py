from __future__ import annotations

import pytest

from browser_contract.services.browser.observed_state import (
    append_browser_observed_event,
    compact_browser_observed_state,
    empty_browser_observed_state,
)


def test_browser_observed_state_keeps_bounded_compact_summary() -> None:
    state = empty_browser_observed_state()
    for index in range(505):
        state = append_browser_observed_event(
            state,
            kind="console",
            event={"level": "warning", "message": f"console-{index}"},
        )
    for index in range(205):
        state = append_browser_observed_event(
            state,
            kind="page_error",
            event={"message": f"error-{index}"},
        )
    for index in range(503):
        state = append_browser_observed_event(
            state,
            kind="network",
            event={"url": f"https://example.test/{index}", "failed": index % 2 == 0},
        )
    state = append_browser_observed_event(
        state,
        kind="dialog",
        event={"dialog_id": "dlg-1", "type": "alert", "message": "Confirm?"},
    )

    assert len(state["console"]) == 500
    assert state["console"][0]["message"] == "console-5"
    assert len(state["page_errors"]) == 200
    assert state["page_errors"][0]["message"] == "error-5"
    assert len(state["network"]) == 500
    assert state["dialogs"]["pending"]["dialog_id"] == "dlg-1"

    summary = compact_browser_observed_state(state)

    assert summary == {
        "console": {"recent_count": 500, "latest_message": "console-504", "latest_level": "warning"},
        "errors": {"recent_count": 200, "latest_message": "error-204"},
        "network": {
            "recent_count": 500,
            "failed_recent_count": 250,
            "latest_failure": "https://example.test/502",
        },
        "dialogs": {
            "pending": 1,
            "recent_count": 0,
            "pending_dialog": {"type": "alert", "message": "Confirm?"},
        },
    }


def test_browser_observed_state_resolves_pending_dialog_when_recorded_recent() -> None:
    state = append_browser_observed_event(
        empty_browser_observed_state(),
        kind="dialog",
        event={"dialog_id": "dlg-1", "type": "confirm", "message": "Continue?"},
    )
    state = append_browser_observed_event(
        state,
        kind="dialog",
        event={"dialog_id": "dlg-1", "type": "confirm", "message": "Continue?", "status": "accepted"},
    )

    summary = compact_browser_observed_state(state)

    assert state["dialogs"]["pending"] is None
    assert summary["dialogs"]["pending"] == 0
    assert summary["dialogs"]["recent_count"] == 1


def test_browser_observed_state_rejects_unknown_event_kind() -> None:
    with pytest.raises(ValueError, match="Unsupported browser observed-state event kind"):
        append_browser_observed_event(empty_browser_observed_state(), kind="download", event={})
