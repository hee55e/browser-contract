from __future__ import annotations

from browser_contract.contracts.browser import BrowserRefsMode
from browser_contract.services.browser.snapshot import build_ai_snapshot_from_dom_nodes


def test_build_ai_snapshot_from_dom_nodes_generates_refs_and_stats() -> None:
    snapshot = build_ai_snapshot_from_dom_nodes(
        browser_session_id="browser:test-1",
        nodes=[
            {"depth": 0, "role": "main", "name": "Example App", "x": 160, "y": 90, "width": 320, "height": 180},
            {"depth": 1, "role": "button", "name": "Login", "element_token": "bc-el-1", "x": 24, "y": 18, "width": 48, "height": 24},
            {"depth": 1, "role": "button", "name": "Login", "x": 24, "y": 54, "width": 48, "height": 24},
            {
                "depth": 1,
                "role": "textbox",
                "name": "Email",
                "value": "user@example.com",
                "selector": "#emailInput",
                "x": 80,
                "y": 96,
                "width": 120,
                "height": 28,
            },
        ],
        current_url="https://example.com",
        current_title="Example",
        max_chars=4000,
    )

    payload = snapshot.to_dict()
    assert payload["format"] == "ai"
    assert payload["refs_mode"] == "role"
    assert '- main "Example App" [ref=e1] [x=160, y=90, width=320, height=180]' in payload["snapshot"]
    assert '- button "Login" [ref=e2] [x=24, y=18, width=48, height=24]' in payload["snapshot"]
    assert '- button "Login" [ref=e3] [x=24, y=54, width=48, height=24]' in payload["snapshot"]
    assert '- textbox "Email" [ref=e4] [x=80, y=96, width=120, height=28] value="user@example.com"' in payload["snapshot"]
    assert payload["refs"]["e2"]["role"] == "button"
    assert "nth" not in payload["refs"]["e2"]
    assert payload["refs"]["e2"]["x"] == 24
    assert payload["refs"]["e2"]["width"] == 48
    assert payload["refs"]["e2"]["element_token"] == "bc-el-1"
    assert payload["refs"]["e4"]["selector_hint"] == "#emailInput"
    assert payload["refs"]["e3"]["nth"] == 1
    assert payload["stats"]["refs"] == 4
    assert payload["stats"]["interactive"] == 3


def test_subtree_snapshot_labels_only_known_tokens_with_their_full_snapshot_ref_ids() -> None:
    snapshot = build_ai_snapshot_from_dom_nodes(
        browser_session_id="browser:test-subtree",
        nodes=[
            {"depth": 0, "role": "region", "name": "Filters", "element_token": "tok-2"},
            {"depth": 1, "role": "button", "name": "Apply", "element_token": "tok-3"},
            {"depth": 1, "role": "button", "name": "Apply", "element_token": "tok-new"},
            {"depth": 1, "role": "button", "name": "No token"},
        ],
        known_ref_ids_by_token={"tok-2": "e2", "tok-3": "e7", "tok-elsewhere": "e9"},
        root_ref="e2",
        refs_mode=BrowserRefsMode.SEMANTIC,
    )

    payload = snapshot.to_dict()
    assert payload["partial"] is True and payload["root_ref"] == "e2"
    assert set(payload["refs"]) == {"e2", "e7"}
    assert "nth" not in payload["refs"]["e7"]
    lines = payload["snapshot"].splitlines()
    assert lines[0].startswith('- region "Filters" [ref=e2]')
    assert lines[1].startswith('  - button "Apply" [ref=e7]')
    assert lines[2] == '  - button "Apply"'
    assert lines[3] == '  - button "No token"'
    assert payload["stats"]["refs"] == 2

    full = build_ai_snapshot_from_dom_nodes(browser_session_id="browser:test-subtree", nodes=[{"depth": 0, "role": "button", "name": "Go"}])
    assert "partial" not in full.to_dict() and "root_ref" not in full.to_dict()


def test_build_ai_snapshot_from_dom_nodes_omits_absent_optional_null_fields() -> None:
    snapshot = build_ai_snapshot_from_dom_nodes(
        browser_session_id="browser:test-null-free",
        nodes=[{"depth": 0, "role": "main", "name": "Example App"}],
        max_chars=4000,
    )

    payload = snapshot.to_dict()

    assert "current_url" not in payload
    assert "current_title" not in payload


def test_build_ai_snapshot_from_dom_nodes_truncation_keeps_refs_and_stats_consistent() -> None:
    first_line = '- main "Example App" [ref=e1] [x=160, y=90, width=320, height=180]'
    snapshot = build_ai_snapshot_from_dom_nodes(
        browser_session_id="browser:test-1",
        nodes=[
            {"depth": 0, "role": "main", "name": "Example App", "x": 160, "y": 90, "width": 320, "height": 180},
            {"depth": 1, "role": "button", "name": "Login"},
            {"depth": 1, "role": "textbox", "name": "Email", "value": "user@example.com"},
        ],
        max_chars=110,
    )

    payload = snapshot.to_dict()
    assert payload["truncated"] is True
    assert first_line in payload["snapshot"]
    assert "chars omitted" in payload["snapshot"]
    assert "[truncated" not in payload["snapshot"].lower()
    assert "TRUNCATED - page too large" not in payload["snapshot"]
    assert len(payload["snapshot"]) <= 110
    assert "e2" not in payload["refs"]
    assert "e3" not in payload["refs"]
    assert payload["stats"]["lines"] == 1
    assert payload["stats"]["refs"] == 1
    assert payload["stats"]["interactive"] == 0


def test_build_ai_snapshot_from_dom_nodes_compact_prunes_generic_duplicate_layers() -> None:
    snapshot = build_ai_snapshot_from_dom_nodes(
        browser_session_id="browser:test-compact",
        nodes=[
            {"depth": 0, "role": "generic", "name": "Workspace"},
            {"depth": 1, "role": "main", "name": "Workspace"},
            {"depth": 2, "role": "button", "name": "Open"},
        ],
        compact=True,
        max_chars=4000,
    )

    payload = snapshot.to_dict()
    assert '- generic "Workspace"' not in payload["snapshot"]
    assert '- main "Workspace" [ref=e1]' in payload["snapshot"]
    assert '- button "Open" [ref=e2]' in payload["snapshot"]
    assert payload["stats"]["refs"] == 2


def test_build_ai_snapshot_from_dom_nodes_compact_keeps_subtree_boundaries_intact() -> None:
    snapshot = build_ai_snapshot_from_dom_nodes(
        browser_session_id="browser:test-subtree-boundary",
        nodes=[
            {"depth": 0, "role": "generic", "name": "Workspace"},
            {"depth": 1, "role": "generic", "name": "Sidebar"},
            {"depth": 0, "role": "main", "name": "Workspace"},
        ],
        compact=True,
        max_chars=4000,
    )

    payload = snapshot.to_dict()
    assert '- generic "Workspace"' in payload["snapshot"]
    assert '- generic "Sidebar"' in payload["snapshot"]
    assert '- main "Workspace" [ref=e3]' in payload["snapshot"]
    assert payload["stats"]["refs"] == 1


def test_build_ai_snapshot_from_dom_nodes_separates_click_point_from_visual_bounds() -> None:
    snapshot = build_ai_snapshot_from_dom_nodes(
        browser_session_id="browser:test-click-point-bounds",
        nodes=[
            {
                "depth": 0,
                "role": "button",
                "name": "Partially Visible",
                "x": 14,
                "y": 52,
                "left": -29,
                "top": 34,
                "right": 58,
                "bottom": 70,
                "width": 87,
                "height": 36,
            }
        ],
        refs_mode=BrowserRefsMode.SEMANTIC,
        max_chars=4000,
    )

    payload = snapshot.to_dict()
    ref = payload["refs"]["button_partially_visible"]
    assert ref["x"] == 14
    assert ref["y"] == 52
    assert ref["left"] == -29
    assert ref["top"] == 34
    assert ref["right"] == 58
    assert ref["bottom"] == 70
    assert ref["visual_anchor"] == "box:-29,34,87,36"
    assert '[anchor=box:-29,34,87,36]' in payload["snapshot"]
    assert '[x=14, y=52, width=87, height=36]' in payload["snapshot"]


def test_build_ai_snapshot_from_dom_nodes_omits_refs_for_negative_y_entries() -> None:
    snapshot = build_ai_snapshot_from_dom_nodes(
        browser_session_id="browser:test-negative-y",
        nodes=[
            {"depth": 0, "role": "main", "name": "Conversation", "x": 160, "y": 90, "width": 320, "height": 180},
            {"depth": 1, "role": "article", "name": "Older message", "x": 100, "y": -24, "width": 200, "height": 60},
            {"depth": 1, "role": "article", "name": "Visible message", "x": 100, "y": 140, "width": 200, "height": 60},
        ],
        max_chars=4000,
    )

    payload = snapshot.to_dict()
    assert '- article "Older message"' in payload["snapshot"]
    assert '[ref=e2]' not in payload["snapshot"]
    assert '[ref=e3]' in payload["snapshot"]
    assert "e2" not in payload["refs"]
