from __future__ import annotations

import pytest
from browser_contract.contracts.browser import (
    BROWSER_MUTATION_ACTION_KINDS,
    BROWSER_READ_ACTION_KINDS,
    BrowserActionKind,
    is_browser_modal_response_action,
    is_browser_mutation_action,
)


def test_every_browser_action_kind_is_exactly_one_of_mutation_or_read() -> None:
    all_values = {kind.value for kind in BrowserActionKind}

    assert BROWSER_MUTATION_ACTION_KINDS | BROWSER_READ_ACTION_KINDS == all_values
    assert BROWSER_MUTATION_ACTION_KINDS & BROWSER_READ_ACTION_KINDS == set()


@pytest.mark.parametrize(
    "kind",
    [
        BrowserActionKind.MOUSE_MOVE,
        BrowserActionKind.MOUSE_DOWN,
        BrowserActionKind.MOUSE_UP,
        BrowserActionKind.KEY_DOWN,
        BrowserActionKind.KEY_UP,
        BrowserActionKind.HOVER,
        BrowserActionKind.SCROLL_INTO_VIEW,
        BrowserActionKind.GO_BACK,
        BrowserActionKind.GO_FORWARD,
        BrowserActionKind.RELOAD,
        BrowserActionKind.DIALOG_ACCEPT,
        BrowserActionKind.DIALOG_DISMISS,
    ],
)
def test_side_effecting_actions_are_mutations_by_enum_and_by_wire_value(kind: BrowserActionKind) -> None:
    assert is_browser_mutation_action(kind) is True
    assert is_browser_mutation_action(kind.value) is True


def test_unknown_or_foreign_action_names_are_not_mutations() -> None:
    for name in ("mouse_move", "key_down", "snapshot", "", None):
        assert is_browser_mutation_action(name) is False


def test_only_dialog_responses_are_modal_responses() -> None:
    modal = {kind for kind in BrowserActionKind if is_browser_modal_response_action(kind)}

    assert modal == {BrowserActionKind.DIALOG_ACCEPT, BrowserActionKind.DIALOG_DISMISS}
    assert all(is_browser_mutation_action(kind) for kind in modal)
