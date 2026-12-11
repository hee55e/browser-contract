from __future__ import annotations

from browser_contract.services.browser.interaction import (
    build_display_snapshot,
    project_snapshot_nodes_to_input_space,
    project_target_payload_to_input_space,
    target_coordinates_are_suspect,
)


def test_snapshot_nodes_remain_dom_client_for_ref_semantic_dispatch() -> None:
    nodes = [
        {
            "depth": 0,
            "role": "button",
            "name": "Center",
            "x": 182,
            "y": 283,
            "left": 132,
            "top": 233,
            "right": 232,
            "bottom": 333,
            "width": 100,
            "height": 100,
        }
    ]
    probe = {
        "source_viewport_width": 774,
        "source_viewport_height": 763,
        "input_viewport_width": 1280,
        "input_viewport_height": 720,
    }

    projected = project_snapshot_nodes_to_input_space(nodes, probe)

    assert projected == nodes


def test_target_payload_remains_dom_client_for_ref_semantic_dispatch() -> None:
    payload = {"role": "button", "name": "Center", "x": 182, "y": 283, "width": 100, "height": 100}
    probe = {
        "source_viewport_width": 774,
        "source_viewport_height": 763,
        "input_viewport_width": 1280,
        "input_viewport_height": 720,
    }

    assert project_target_payload_to_input_space(payload, probe) == payload


def test_unverified_dom_viewport_never_becomes_a_clamp_ceiling() -> None:
    """The outer window size is not the DOM viewport, so it cannot cap coordinates.

    Live 2026-12-11: an Electron window reported 827x704 while the page's own
    innerHeight was 761. The window size was substituted for the DOM viewport, a
    valid point at y=770 was clamped to 703, the press landed on nothing, and the
    miss was reported as a stale snapshot.
    """

    probe = {
        "source_viewport_width": 0,
        "source_viewport_height": 0,
        "dom_viewport_verified": False,
        "viewport_width": 827,
        "viewport_height": 704,
        "input_viewport_width": 827,
        "input_viewport_height": 704,
    }

    assert build_display_snapshot(probe) is None


def test_verified_dom_viewport_still_builds_the_snapshot() -> None:
    probe = {
        "source_viewport_width": 950,
        "source_viewport_height": 761,
        "dom_viewport_verified": True,
        "input_viewport_width": 950,
        "input_viewport_height": 762,
    }

    snapshot = build_display_snapshot(probe)

    assert snapshot is not None
    assert (snapshot.viewport_width, snapshot.viewport_height) == (950, 761)


def test_point_outside_verified_viewport_is_suspect_not_silently_clamped() -> None:
    """A point the pointer cannot reach must reach the semantic lane, not a press."""

    snapshot = build_display_snapshot({"source_viewport_width": 950, "source_viewport_height": 761})
    target = {"x": 640, "y": 770, "left": 600, "top": 748, "right": 680, "bottom": 792, "width": 80, "height": 44}

    assert target_coordinates_are_suspect(target, snapshot) is True


def test_point_inside_verified_viewport_is_not_suspect() -> None:
    snapshot = build_display_snapshot({"source_viewport_width": 950, "source_viewport_height": 761})
    target = {"x": 640, "y": 300, "left": 600, "top": 278, "right": 680, "bottom": 322, "width": 80, "height": 44}

    assert target_coordinates_are_suspect(target, snapshot) is False
