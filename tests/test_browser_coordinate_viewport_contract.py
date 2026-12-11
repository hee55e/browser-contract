"""Coordinate and viewport invariants: when a clamp is correct, and when it lies.

A browser action eventually becomes a pointer event at an integer coordinate.
Two different things can happen to that coordinate on the way there, and
conflating them is how a working click becomes a mystery:

1. **Clamp after resolution (correct).** The caller asked for a point, the point
   was resolved against a *verified* viewport, and the resolved point sits
   outside it. Clamping it to the last reachable pixel is the intended
   behaviour: the request is honoured as closely as the surface allows, the
   transform records ``clamped=True`` so the caller can see what happened, and
   the action succeeds.

2. **Clamp against an unverified viewport (a lie).** The runtime could not read
   ``window.innerWidth``/``window.innerHeight`` and reported only the outer
   window size. Building a ceiling from that number clamps a *valid* point to a
   *wrong* coordinate. The press lands on nothing, and the miss is then
   attributed to the snapshot rather than to the ceiling.

The distinction is the whole point of this module. Fact 1 is pinned as an
intended contract; fact 2 is pinned as a refusal. They are tested separately and
adjacent, because the value of the library is that it encodes *which* is which
rather than a single "clamping is good" or "clamping is bad" rule.

Coordinates here are always CSS client-viewport pixels, the space
``getBoundingClientRect()`` reports and the space an input dispatcher consumes.
Nothing in this module rescales them to a display or capture surface.
"""

from __future__ import annotations

import pytest

from browser_contract.services.browser.interaction import (
    build_display_snapshot,
    build_resolved_target,
    clamp_coordinate_transform,
    element_rect_from_payload,
    project_probe_to_input_space,
    project_snapshot_nodes_to_input_space,
    project_target_payload_to_input_space,
    resolved_target_geometry_error,
    target_coordinates_are_suspect,
)


def _verified(width: int = 974, height: int = 768):
    return build_display_snapshot({"source_viewport_width": width, "source_viewport_height": height})


# --------------------------------------------------------------------------
# Fact 1: clamping after resolution against a verified viewport is intended.
# --------------------------------------------------------------------------


def test_clamp_after_resolution_is_the_intended_contract() -> None:
    """Requested 1183,785 -> resolved 973,767, clamped=True, and the action succeeds.

    This is not a defect and must not be described as one. The viewport is 974x768,
    so the last reachable pixel is 973,767. The caller asked for a point outside the
    surface; the contract honours the request as closely as the surface allows and
    records that it did so. ``clamped`` is the caller's signal, not an error.
    """

    transform = clamp_coordinate_transform(1183, 785, _verified())

    assert transform is not None
    assert (transform.requested_x, transform.requested_y) == (1183, 785)
    assert (transform.resolved_x, transform.resolved_y) == (973, 767)
    assert transform.clamped is True
    assert transform.display_snapshot.viewport_width == 974


def test_clamp_is_a_no_op_inside_the_verified_viewport() -> None:
    transform = clamp_coordinate_transform(100, 200, _verified())

    assert transform is not None
    assert (transform.resolved_x, transform.resolved_y) == (100, 200)
    assert transform.clamped is False


def test_clamp_floors_negative_coordinates_at_the_origin() -> None:
    transform = clamp_coordinate_transform(-5, -9, _verified())

    assert transform is not None
    assert (transform.resolved_x, transform.resolved_y) == (0, 0)
    assert transform.clamped is True


def test_clamp_only_moves_the_axis_that_is_out_of_range() -> None:
    """A point that overflows horizontally keeps its valid vertical coordinate."""

    transform = clamp_coordinate_transform(5000, 400, _verified())

    assert transform is not None
    assert (transform.resolved_x, transform.resolved_y) == (973, 400)
    assert transform.clamped is True


def test_the_last_reachable_pixel_is_viewport_minus_one() -> None:
    """The ceiling is ``viewport_width - 1``, not ``viewport_width``.

    A viewport of 974 columns addresses 0..973. Clamping to 974 would produce a
    coordinate one pixel outside the surface, which is the same class of miss the
    ceiling exists to prevent.
    """

    at_edge = clamp_coordinate_transform(973, 767, _verified())
    past_edge = clamp_coordinate_transform(974, 768, _verified())

    assert at_edge is not None and at_edge.clamped is False
    assert past_edge is not None
    assert (past_edge.resolved_x, past_edge.resolved_y) == (973, 767)
    assert past_edge.clamped is True


def test_no_verified_snapshot_means_no_clamp_at_all() -> None:
    """Without a ceiling the coordinate passes through untouched.

    ``None`` is not "clamp to zero" and it is not an error: it is the absence of a
    ceiling, which is the correct answer when no viewport was verified.
    """

    assert clamp_coordinate_transform(1183, 785, None) is None


# --------------------------------------------------------------------------
# Fact 2: an unverified viewport must never become a clamp ceiling.
# --------------------------------------------------------------------------


def test_unverified_dom_viewport_never_becomes_a_clamp_ceiling() -> None:
    """The outer window size is not the DOM viewport, so it cannot cap coordinates.

    Observed: an Electron window reported 827x704 while the page's own innerHeight
    was 761. Substituting the window size for the DOM viewport clamped a valid point
    at y=770 down to 703, the press landed on nothing, and the miss was reported as
    a stale snapshot. ``None`` is the fix: no ceiling is better than a wrong one.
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


def test_unverified_flag_yields_to_a_real_source_viewport() -> None:
    """The refusal is about a *missing* viewport, not about the flag being False.

    When the flag says unverified but a source viewport is nevertheless present, the
    source is a real measurement and is used. The guard exists to reject a
    substitute, not to discard a value that is already correct.
    """

    snapshot = build_display_snapshot(
        {
            "dom_viewport_verified": False,
            "source_viewport_width": 974,
            "source_viewport_height": 768,
            "viewport_width": 827,
            "viewport_height": 704,
        }
    )

    assert snapshot is not None
    assert (snapshot.viewport_width, snapshot.viewport_height) == (974, 768)


def test_an_absent_verification_flag_falls_back_to_the_reported_viewport() -> None:
    """Residual risk, pinned deliberately rather than left implicit.

    The guard tests ``dom_viewport_verified is False``, so a probe that omits the key
    entirely is treated as "not disclaimed" and the reported viewport is used. A
    runtime that never reports the flag therefore keeps the older behaviour. This
    test records that boundary so it is a known property of the contract instead of
    a surprise, and so a future change to it is a deliberate decision.
    """

    snapshot = build_display_snapshot(
        {
            "viewport_width": 827,
            "viewport_height": 704,
            "input_viewport_width": 827,
            "input_viewport_height": 704,
        }
    )

    assert snapshot is not None
    assert (snapshot.viewport_width, snapshot.viewport_height) == (827, 704)


@pytest.mark.parametrize("width,height", [(0, 0), (0, 768), (974, 0), (-1, 768), (974, -1)])
def test_a_non_positive_viewport_yields_no_snapshot(width: int, height: int) -> None:
    """A zero or negative dimension is not a surface; it cannot be a ceiling."""

    assert build_display_snapshot({"source_viewport_width": width, "source_viewport_height": height}) is None


def test_a_non_mapping_probe_yields_no_snapshot() -> None:
    assert build_display_snapshot(None) is None


def test_unverified_viewport_leaves_the_coordinate_unclamped_end_to_end() -> None:
    """The two facts composed: no ceiling, so the point survives to the dispatcher.

    This is the counterfactual for the observed defect. With the outer window size
    accepted as a ceiling, y=770 became 703. With the ceiling refused, the same
    point arrives intact and can be routed to the semantic lane instead of being
    pressed at a coordinate that cannot hit anything.
    """

    probe = {
        "dom_viewport_verified": False,
        "viewport_width": 827,
        "viewport_height": 704,
    }
    snapshot = build_display_snapshot(probe)
    target = {"x": 640, "y": 770, "left": 600, "top": 748, "right": 680, "bottom": 792, "width": 80, "height": 44}

    assert snapshot is None
    assert clamp_coordinate_transform(640, 770, snapshot) is None
    # With no ceiling there is nothing to compare against, so the point is not
    # condemned by a viewport test; its own bounding box still has to contain it.
    assert target_coordinates_are_suspect(target, snapshot) is False


# --------------------------------------------------------------------------
# Suspect-point routing: a point that cannot be pressed must not be pressed.
# --------------------------------------------------------------------------


def test_point_outside_a_verified_viewport_is_suspect() -> None:
    """A point the pointer cannot reach routes to the semantic lane, not to a press."""

    snapshot = _verified(950, 761)
    target = {"x": 640, "y": 770, "left": 600, "top": 748, "right": 680, "bottom": 792, "width": 80, "height": 44}

    assert target_coordinates_are_suspect(target, snapshot) is True


def test_point_inside_a_verified_viewport_is_not_suspect() -> None:
    snapshot = _verified(950, 761)
    target = {"x": 640, "y": 300, "left": 600, "top": 278, "right": 680, "bottom": 322, "width": 80, "height": 44}

    assert target_coordinates_are_suspect(target, snapshot) is False


def test_a_point_exactly_on_the_viewport_edge_is_not_suspect() -> None:
    """The comparison is ``>=``, so the last reachable pixel is still reachable."""

    snapshot = _verified(950, 761)

    assert target_coordinates_are_suspect({"x": 949, "y": 760}, snapshot) is False
    assert target_coordinates_are_suspect({"x": 950, "y": 760}, snapshot) is True
    assert target_coordinates_are_suspect({"x": 949, "y": 761}, snapshot) is True


def test_a_payload_that_is_not_a_mapping_is_suspect() -> None:
    assert target_coordinates_are_suspect(None) is True


@pytest.mark.parametrize("payload", [{"x": None, "y": 5}, {"x": 5}, {"y": 5}, {}])
def test_missing_coordinates_are_suspect(payload: dict) -> None:
    """An unresolvable point is never dispatched as a coordinate click."""

    assert target_coordinates_are_suspect(payload) is True


def test_negative_coordinates_are_suspect() -> None:
    assert target_coordinates_are_suspect({"x": -3, "y": 5}) is True


def test_a_point_outside_its_own_bounding_box_is_suspect() -> None:
    assert target_coordinates_are_suspect({"x": 200, "y": 5, "left": 0, "right": 100}) is True
    assert target_coordinates_are_suspect({"x": 5, "y": 200, "top": 0, "bottom": 100}) is True


def test_origin_is_suspect_when_the_bounding_box_says_elsewhere() -> None:
    """0,0 is the classic "resolution silently failed" coordinate.

    If the box places the element far from the origin, a point of 0,0 did not come
    from that element and pressing it would hit whatever happens to be at the
    top-left corner.
    """

    assert target_coordinates_are_suspect({"x": 0, "y": 0, "left": 100, "top": 100, "width": 50, "height": 50}) is True


def test_origin_is_accepted_when_the_element_really_is_at_the_origin() -> None:
    """The 0,0 rule is a heuristic, not a blanket ban on the corner."""

    assert target_coordinates_are_suspect({"x": 0, "y": 0, "left": 0, "top": 0, "width": 1, "height": 1}) is False


def test_suspect_routing_works_without_any_display_snapshot() -> None:
    """The bounding-box checks are independent of the viewport check."""

    assert target_coordinates_are_suspect({"x": 200, "y": 5, "left": 0, "right": 100}, None) is True
    assert target_coordinates_are_suspect({"x": 50, "y": 5, "left": 0, "right": 100}, None) is False


# --------------------------------------------------------------------------
# Resolved targets: clamping is visible, and the true rect stays available.
# --------------------------------------------------------------------------


def test_resolved_target_is_clamped_into_the_verified_viewport() -> None:
    resolved = build_resolved_target(
        {"x": 1183, "y": 785, "width": 80, "height": 44},
        source="semantic",
        display_snapshot=_verified(),
    )

    assert (resolved.x, resolved.y) == (973, 767)
    assert resolved.display_snapshot is not None


def test_resolved_target_derives_bounds_from_a_centre_point() -> None:
    resolved = build_resolved_target(
        {"x": 100, "y": 100, "width": 20, "height": 20},
        source="semantic",
    )

    assert (resolved.left, resolved.top) == (90, 90)
    assert (resolved.right, resolved.bottom) == (110, 110)


def test_the_true_element_rect_is_available_unclamped() -> None:
    """A capture needs the real box, not a silently shrunken one.

    ``build_resolved_target`` clamps so a pointer always aims inside the window.
    ``element_rect_from_payload`` deliberately does the opposite: it reports what
    the DOM said, so a caller can see how much of the element is off screen.
    """

    rect = element_rect_from_payload({"left": 10, "top": 20, "width": 30, "height": 40})

    assert rect == {"left": 10.0, "top": 20.0, "width": 30.0, "height": 40.0}


def test_the_true_element_rect_is_derived_from_a_centre_when_bounds_are_absent() -> None:
    rect = element_rect_from_payload({"x": 100, "y": 100, "width": 20, "height": 20})

    assert rect == {"left": 90.0, "top": 90.0, "width": 20.0, "height": 20.0}


@pytest.mark.parametrize(
    "payload",
    [{"width": 0, "height": 5}, {"width": 5, "height": 0}, {"width": -1, "height": 5}, {"left": 0, "top": 0}],
)
def test_a_degenerate_element_rect_is_refused(payload: dict) -> None:
    assert element_rect_from_payload(payload) is None


def test_invalid_target_payload_is_named_not_guessed() -> None:
    assert resolved_target_geometry_error(None) == "Browser target payload was invalid"
    assert resolved_target_geometry_error({"width": 0}) == "Browser target resolved to non-positive width"
    assert resolved_target_geometry_error({"height": -2}) == "Browser target resolved to non-positive height"
    assert resolved_target_geometry_error({"left": 10, "right": 10}) == "Browser target resolved to an empty horizontal bounds"
    assert resolved_target_geometry_error({"top": 10, "bottom": 10}) == "Browser target resolved to an empty vertical bounds"


def test_a_well_formed_target_reports_no_geometry_error() -> None:
    assert resolved_target_geometry_error({"width": 5, "height": 5, "left": 0, "right": 5, "top": 0, "bottom": 5}) is None


# --------------------------------------------------------------------------
# Coordinate space: DOM client pixels are not rescaled to a display surface.
# --------------------------------------------------------------------------


def test_snapshot_nodes_are_not_rescaled_to_the_input_surface() -> None:
    """Scaling DOM nodes by outer dimensions corrupts every click target.

    The probe deliberately reports a different input viewport (1280x720) from the
    source viewport (774x763). The nodes must come back unchanged: a node produced
    by ``getBoundingClientRect()`` is already in the space the dispatcher consumes.
    """

    nodes = [{"depth": 0, "role": "button", "x": 182, "y": 283, "left": 132, "top": 233, "width": 100, "height": 100}]
    probe = {
        "source_viewport_width": 774,
        "source_viewport_height": 763,
        "input_viewport_width": 1280,
        "input_viewport_height": 720,
    }

    assert project_snapshot_nodes_to_input_space(nodes, probe) == nodes


def test_target_payloads_are_not_rescaled_to_the_input_surface() -> None:
    payload = {"role": "button", "name": "Center", "x": 182, "y": 283, "width": 100, "height": 100}
    probe = {
        "source_viewport_width": 774,
        "source_viewport_height": 763,
        "input_viewport_width": 1280,
        "input_viewport_height": 720,
    }

    assert project_target_payload_to_input_space(payload, probe) == payload


def test_non_mapping_inputs_are_refused_rather_than_coerced() -> None:
    assert project_target_payload_to_input_space(None, {}) is None
    assert project_snapshot_nodes_to_input_space(None, {}) == []
    assert project_snapshot_nodes_to_input_space([{"x": 1}, "not-a-node"], {}) == [{"x": 1}]


def test_probe_projection_scales_diagnostic_fields_only() -> None:
    """Scroll and page geometry are rescaled when an input surface differs.

    These are diagnostic numbers about the page, not click targets, so they do
    follow the input scale. Keeping them unscaled would make a verification
    summary compare two different coordinate spaces.
    """

    projected = project_probe_to_input_space(
        {
            "source_viewport_width": 500,
            "source_viewport_height": 400,
            "input_viewport_width": 1000,
            "input_viewport_height": 800,
            "page_width": 500,
            "scroll_x": 10,
            "origin_x": 5,
        }
    )

    assert projected is not None
    assert (projected["viewport_width"], projected["viewport_height"]) == (1000, 800)
    assert projected["page_width"] == 1000
    assert projected["scroll_x"] == 20
    assert projected["origin_x"] == 10


def test_probe_projection_of_a_non_mapping_is_none() -> None:
    assert project_probe_to_input_space(None) is None
