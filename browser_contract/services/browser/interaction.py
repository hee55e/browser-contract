from __future__ import annotations

from typing import Any, Mapping

from browser_contract.contracts.browser import (
    BrowserActionVerificationContract,
    BrowserCoordinateTransformContract,
    BrowserDisplaySnapshotContract,
    BrowserResolvedTargetContract,
)
from browser_contract.utils.text_coercion import coerce_optional_text


class BrowserTargetResolutionError(RuntimeError):
    """Raised when a semantic/ref browser target resolves to unusable geometry."""

    error_code = "browser_target_resolution_failed"

    def __init__(self, message: str, *, payload: Mapping[str, Any] | None = None) -> None:
        super().__init__(message)
        self.payload = dict(payload) if isinstance(payload, Mapping) else None


class BrowserTargetAmbiguityError(BrowserTargetResolutionError):
    """Raised when an implicit first match would make browser control unsafe."""

    error_code = "browser_target_ambiguous"


class BrowserTargetNotActionableError(BrowserTargetResolutionError):
    """Raised before semantic click dispatch to a disabled or intercepted target."""

    error_code = "browser_target_not_actionable"


class BrowserSnapshotRefStaleError(BrowserTargetResolutionError):
    """Raised when a snapshot ref resolves to a different same-page element."""

    error_code = "browser_snapshot_ref_stale"


class BrowserBackgroundTargetUnsupportedError(BrowserTargetResolutionError):
    """Raised before any side effect when an exact background tab cannot run this operation."""

    error_code = "browser_background_target_unsupported"


class BrowserTargetGenerationRequiredError(BrowserTargetResolutionError):
    """Raised when an explicit tab target arrives without its enumeration generation."""

    error_code = "browser_target_generation_required"


class BrowserTargetUnavailableError(BrowserTargetResolutionError):
    """Raised when the runtime cannot hand out a CDP session for an existing tab.

    Browser-Use raises ValueError when a target detached or focus recovery
    failed. That is a runtime condition, not a malformed request, so it must not
    reach the AI as browser_invalid_request.
    """

    error_code = "browser_target_unavailable"


class BrowserFrameUnavailableError(BrowserTargetResolutionError):
    """Raised before any side effect when a frame document cannot be reached or measured."""

    error_code = "browser_frame_unavailable"


class BrowserFrameUnsupportedError(BrowserTargetResolutionError):
    """Raised before any side effect for frames whose geometry cannot be mapped exactly."""

    error_code = "browser_frame_unsupported"


def assert_browser_target_unambiguous(
    resolved_payload: Mapping[str, Any],
    target_payload: Mapping[str, Any],
) -> None:
    try:
        match_count = int(resolved_payload.get("match_count") or 0)
    except (TypeError, ValueError):
        match_count = 0
    if match_count <= 1 or target_payload.get("nth") is not None:
        return
    payload = dict(resolved_payload)
    payload.update(
        {
            "error_code": BrowserTargetAmbiguityError.error_code,
            "match_count": match_count,
            "recovery": {
                "next_action": "snapshot_then_retry_with_ref_or_unique_selector",
                "safe_retry": True,
            },
        }
    )
    raise BrowserTargetAmbiguityError(
        f"Browser target matched {match_count} visible elements; use a fresh snapshot ref or a unique selector.",
        payload=payload,
    )

def _to_int(value: Any) -> int | None:
    if value is None:
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _to_float(value: Any) -> float | None:
    if value is None:
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _ref_hint_geometry(ref_hint: Any) -> dict[str, int] | None:
    if ref_hint is None:
        return None
    values: dict[str, int] = {}
    for key in ("left", "top", "right", "bottom", "width", "height", "x", "y"):
        resolved = _to_int(getattr(ref_hint, key, None))
        if resolved is not None:
            values[key] = resolved
    if "left" not in values and "x" in values and "width" in values:
        values["left"] = int(round(values["x"] - values["width"] / 2))
    if "top" not in values and "y" in values and "height" in values:
        values["top"] = int(round(values["y"] - values["height"] / 2))
    if "right" not in values and "left" in values and "width" in values:
        values["right"] = values["left"] + values["width"]
    if "bottom" not in values and "top" in values and "height" in values:
        values["bottom"] = values["top"] + values["height"]
    if "x" not in values and "left" in values and "width" in values:
        values["x"] = int(round(values["left"] + values["width"] / 2))
    if "y" not in values and "top" in values and "height" in values:
        values["y"] = int(round(values["top"] + values["height"] / 2))
    required = {"left", "top", "right", "bottom", "width", "height", "x", "y"}
    return values if required.issubset(values) else None


def assert_snapshot_ref_identity_current(
    resolved_payload: Mapping[str, Any],
    ref_hint: Any,
) -> None:
    """Fail closed when a selector-less snapshot ref remaps to another element.

    Selector-less refs only have captured geometry as an identity anchor. Large
    geometry drift is rejected before input dispatch; small layout jitter remains
    within the bounded tolerance.
    """

    if (
        ref_hint is None
        or coerce_optional_text(getattr(ref_hint, "element_token", None))
        or coerce_optional_text(getattr(ref_hint, "selector_hint", None))
    ):
        return
    expected = _ref_hint_geometry(ref_hint)
    if expected is None:
        return
    actual = {key: _to_int(resolved_payload.get(key)) for key in expected}
    if any(value is None for value in actual.values()):
        return
    actual_values = {key: int(value) for key, value in actual.items() if value is not None}
    size_tolerance = max(2, int(round(max(expected["width"], expected["height"]) * 0.15)))
    position_tolerance = max(4, int(round(max(expected["width"], expected["height"]) * 0.25)))
    width_delta = abs(actual_values["width"] - expected["width"])
    height_delta = abs(actual_values["height"] - expected["height"])
    x_delta = abs(actual_values["x"] - expected["x"])
    y_delta = abs(actual_values["y"] - expected["y"])
    left_delta = abs(actual_values["left"] - expected["left"])
    top_delta = abs(actual_values["top"] - expected["top"])
    right_delta = abs(actual_values["right"] - expected["right"])
    bottom_delta = abs(actual_values["bottom"] - expected["bottom"])
    geometry_matches = (
        width_delta <= size_tolerance
        and height_delta <= size_tolerance
        and x_delta <= position_tolerance
        and y_delta <= position_tolerance
        and left_delta <= position_tolerance
        and top_delta <= position_tolerance
        and right_delta <= position_tolerance
        and bottom_delta <= position_tolerance
    )
    if geometry_matches:
        return

    payload = dict(resolved_payload)
    payload.update(
        {
            "error_code": BrowserSnapshotRefStaleError.error_code,
            "expected_ref_geometry": expected,
            "geometry_delta": {
                "width": width_delta,
                "height": height_delta,
                "x": x_delta,
                "y": y_delta,
                "left": left_delta,
                "top": top_delta,
                "right": right_delta,
                "bottom": bottom_delta,
                "size_tolerance_px": size_tolerance,
                "position_tolerance_px": position_tolerance,
            },
            "recovery": {
                "next_action": "snapshot_then_retry_with_fresh_ref",
                "safe_retry": True,
            },
        }
    )
    raise BrowserSnapshotRefStaleError(
        "Browser snapshot ref no longer identifies the captured element; take a fresh snapshot and retry.",
        payload=payload,
    )


def _scale_int(value: Any, factor: float | None, *, minimum: int | None = None) -> int | None:
    resolved = _to_int(value)
    if resolved is None:
        return None
    if factor is not None and factor > 0:
        resolved = int(round(resolved * factor))
    if minimum is not None:
        resolved = max(minimum, resolved)
    return resolved


def _resolve_input_coordinate_space(probe: Mapping[str, Any] | None) -> tuple[int, int, int, int, float | None, float | None] | None:
    if not isinstance(probe, Mapping):
        return None
    source_width = _to_int(probe.get("source_viewport_width")) or _to_int(probe.get("viewport_width"))
    source_height = _to_int(probe.get("source_viewport_height")) or _to_int(probe.get("viewport_height"))
    input_width = _to_int(probe.get("input_viewport_width")) or _to_int(probe.get("viewport_width")) or source_width
    input_height = _to_int(probe.get("input_viewport_height")) or _to_int(probe.get("viewport_height")) or source_height
    if not source_width or not source_height or not input_width or not input_height:
        return None
    scale_x = (float(input_width) / float(source_width)) if source_width > 0 else None
    scale_y = (float(input_height) / float(source_height)) if source_height > 0 else None
    return source_width, source_height, input_width, input_height, scale_x, scale_y


def project_probe_to_input_space(probe: Mapping[str, Any] | None) -> dict[str, Any] | None:
    if not isinstance(probe, Mapping):
        return None
    projected = dict(probe)
    coordinate_space = _resolve_input_coordinate_space(probe)
    if coordinate_space is None:
        return projected
    _source_width, _source_height, input_width, input_height, scale_x, scale_y = coordinate_space
    projected["viewport_width"] = input_width
    projected["viewport_height"] = input_height
    for key, factor in (("page_width", scale_x), ("scroll_x", scale_x), ("origin_x", scale_x)):
        scaled = _scale_int(probe.get(key), factor, minimum=0)
        if scaled is not None:
            projected[key] = scaled
    for key, factor in (("page_height", scale_y), ("scroll_y", scale_y), ("origin_y", scale_y)):
        scaled = _scale_int(probe.get(key), factor, minimum=0)
        if scaled is not None:
            projected[key] = scaled
    return projected


def project_target_payload_to_input_space(
    payload: Mapping[str, Any] | None,
    probe: Mapping[str, Any] | None,
) -> dict[str, Any] | None:
    del probe
    if not isinstance(payload, Mapping):
        return None
    # DOM snapshot/ref resolution already returns CSS client-viewport coordinates
    # from getBoundingClientRect(). Electron sendInputEvent for a webview guest
    # consumes that same coordinate space. Do not scale these target/ref payloads
    # to the outer display capture size; doing so can move the click
    # outside window.innerWidth/window.innerHeight.
    return dict(payload)


def project_snapshot_nodes_to_input_space(
    nodes: list[dict[str, Any]] | None,
    probe: Mapping[str, Any] | None,
) -> list[dict[str, Any]]:
    del probe
    if not isinstance(nodes, list):
        return []
    # DOM snapshot/ref nodes are produced from getBoundingClientRect() in the
    # guest page client viewport. Electron guest input and target/ref actions
    # consume that same coordinate space, so scaling snapshot nodes by outer
    # display dimensions corrupts click targets.
    return [dict(node) for node in nodes if isinstance(node, dict)]


def resolved_target_geometry_error(payload: Mapping[str, Any] | None) -> str | None:
    if not isinstance(payload, Mapping):
        return "Browser target payload was invalid"
    width = _to_int(payload.get("width"))
    height = _to_int(payload.get("height"))
    if width is not None and width <= 0:
        return "Browser target resolved to non-positive width"
    if height is not None and height <= 0:
        return "Browser target resolved to non-positive height"
    left = _to_int(payload.get("left"))
    right = _to_int(payload.get("right"))
    if left is not None and right is not None and right <= left:
        return "Browser target resolved to an empty horizontal bounds"
    top = _to_int(payload.get("top"))
    bottom = _to_int(payload.get("bottom"))
    if top is not None and bottom is not None and bottom <= top:
        return "Browser target resolved to an empty vertical bounds"
    return None


def target_coordinates_are_suspect(
    payload: Mapping[str, Any] | None,
    display_snapshot: BrowserDisplaySnapshotContract | None = None,
) -> bool:
    """Return True when a semantic target's click-safe point is unsafe for coordinate dispatch.

    This is deliberately conservative: semantic/ref actions should not fall through
    to a dangerous desktop coordinate such as 0,0 when the bounding box says the
    element is elsewhere.  The adapter may then choose a semantic DOM lane or
    fail closed instead of issuing a misleading coordinate click.
    """

    if not isinstance(payload, Mapping):
        return True
    x = _to_int(payload.get("x"))
    y = _to_int(payload.get("y"))
    if x is None or y is None:
        return True

    left = _to_int(payload.get("left"))
    top = _to_int(payload.get("top"))
    right = _to_int(payload.get("right"))
    bottom = _to_int(payload.get("bottom"))
    width = _to_int(payload.get("width"))
    height = _to_int(payload.get("height"))

    if display_snapshot is not None and (
        x >= display_snapshot.viewport_width or y >= display_snapshot.viewport_height
    ):
        # A snapshot is only built from a verified DOM viewport, so a point outside it
        # cannot be pressed: the pointer would land on nothing. Send it to the semantic
        # lane instead of issuing a coordinate click that can only miss.
        return True

    if x < 0 or y < 0:
        return True

    if left is not None and right is not None and not (left <= x <= right):
        return True
    if top is not None and bottom is not None and not (top <= y <= bottom):
        return True

    if x == 0 and y == 0:
        center_x: float | None = None
        center_y: float | None = None
        if left is not None and width is not None:
            center_x = left + (width / 2)
        elif left is not None and right is not None:
            center_x = (left + right) / 2
        if top is not None and height is not None:
            center_y = top + (height / 2)
        elif top is not None and bottom is not None:
            center_y = (top + bottom) / 2
        if center_x is not None and center_y is not None and (center_x > 1 or center_y > 1):
            return True

    return False


def build_display_snapshot(probe: Mapping[str, Any] | None) -> BrowserDisplaySnapshotContract | None:
    if not isinstance(probe, Mapping):
        return None
    # Browser action coordinates are DOM client coordinates. Prefer the DOM
    # viewport reported by window.innerWidth/innerHeight; keep outer/input capture
    # dimensions only as diagnostic fields on the probe.
    source_width = _to_int(probe.get("source_viewport_width"))
    source_height = _to_int(probe.get("source_viewport_height"))
    if probe.get("dom_viewport_verified") is False and not (source_width and source_height):
        # The runtime said it could not read window.innerWidth/innerHeight and only
        # knows the outer window size. Clamping against that moves a valid point and
        # then blames the snapshot when the press misses. No ceiling is better than
        # a wrong one.
        return None
    viewport_width = source_width or _to_int(probe.get("viewport_width")) or _to_int(probe.get("input_viewport_width"))
    viewport_height = source_height or _to_int(probe.get("viewport_height")) or _to_int(probe.get("input_viewport_height"))
    if viewport_width is None or viewport_height is None or viewport_width <= 0 or viewport_height <= 0:
        return None
    page_width = _to_int(probe.get("page_width"))
    page_height = _to_int(probe.get("page_height"))
    return BrowserDisplaySnapshotContract(
        viewport_width=viewport_width,
        viewport_height=viewport_height,
        page_width=page_width if page_width and page_width > 0 else None,
        page_height=page_height if page_height and page_height > 0 else None,
        scroll_x=_to_int(probe.get("scroll_x")) or 0,
        scroll_y=_to_int(probe.get("scroll_y")) or 0,
        origin_x=_to_int(probe.get("origin_x")) or 0,
        origin_y=_to_int(probe.get("origin_y")) or 0,
        device_scale_factor=_to_float(probe.get("device_scale_factor")),
        target_id=coerce_optional_text(probe.get("target_id")),
        current_url=coerce_optional_text(probe.get("url")),
        current_title=coerce_optional_text(probe.get("title")),
    )


def clamp_coordinate_transform(
    requested_x: int,
    requested_y: int,
    display_snapshot: BrowserDisplaySnapshotContract | None,
) -> BrowserCoordinateTransformContract | None:
    if display_snapshot is None:
        return None
    max_x = max(display_snapshot.viewport_width - 1, 0)
    max_y = max(display_snapshot.viewport_height - 1, 0)
    resolved_x = min(max(int(requested_x), 0), max_x)
    resolved_y = min(max(int(requested_y), 0), max_y)
    return BrowserCoordinateTransformContract(
        requested_x=int(requested_x),
        requested_y=int(requested_y),
        resolved_x=resolved_x,
        resolved_y=resolved_y,
        clamped=(resolved_x != int(requested_x) or resolved_y != int(requested_y)),
        display_snapshot=display_snapshot,
    )


def build_resolved_target(
    payload: Mapping[str, Any],
    *,
    source: str,
    display_snapshot: BrowserDisplaySnapshotContract | None = None,
) -> BrowserResolvedTargetContract:
    x = _to_int(payload.get("x")) or 0
    y = _to_int(payload.get("y")) or 0
    width = max(_to_int(payload.get("width")) or 0, 0)
    height = max(_to_int(payload.get("height")) or 0, 0)
    left = _to_int(payload.get("left"))
    top = _to_int(payload.get("top"))

    if left is None:
        left = x - (width // 2)
    if top is None:
        top = y - (height // 2)
    right = _to_int(payload.get("right"))
    bottom = _to_int(payload.get("bottom"))
    if right is None:
        right = left + width
    if bottom is None:
        bottom = top + height

    if display_snapshot is not None:
        max_x = max(display_snapshot.viewport_width - 1, 0)
        max_y = max(display_snapshot.viewport_height - 1, 0)
        x = min(max(x, 0), max_x)
        y = min(max(y, 0), max_y)
        left = min(max(left, 0), max_x)
        top = min(max(top, 0), max_y)
        right = min(max(right, left), display_snapshot.viewport_width)
        bottom = min(max(bottom, top), display_snapshot.viewport_height)
        width = max(right - left, 0)
        height = max(bottom - top, 0)

    return BrowserResolvedTargetContract(
        source=source,
        x=x,
        y=y,
        left=left,
        top=top,
        right=right,
        bottom=bottom,
        width=width,
        height=height,
        role=coerce_optional_text(payload.get("role")),
        name=coerce_optional_text(payload.get("name")),
        text=coerce_optional_text(payload.get("text")),
        description=coerce_optional_text(payload.get("description")),
        context_text=coerce_optional_text(payload.get("context_text")),
        tag=coerce_optional_text(payload.get("tag")),
        href=coerce_optional_text(payload.get("href")),
        src=coerce_optional_text(payload.get("src")),
        display_snapshot=display_snapshot,
    )


def element_rect_from_payload(payload: Mapping[str, Any]) -> dict[str, float] | None:
    """The element's own DOM rect, before any viewport clamping.

    ``build_resolved_target`` clamps to the display snapshot so a pointer always
    aims inside the window. A capture needs the opposite: the true rect, so the
    caller can see how much of the element is off screen instead of being handed
    a silently shrunken box.
    """

    left = _to_int(payload.get("left"))
    top = _to_int(payload.get("top"))
    width = _to_int(payload.get("width"))
    height = _to_int(payload.get("height"))
    if width is None or height is None or width <= 0 or height <= 0:
        return None
    if left is None or top is None:
        x, y = _to_int(payload.get("x")), _to_int(payload.get("y"))
        if x is None or y is None:
            return None
        left, top = x - (width // 2), y - (height // 2)
    return {"left": float(left), "top": float(top), "width": float(width), "height": float(height)}


def build_action_verification(
    *,
    before: Mapping[str, Any] | None,
    after: Mapping[str, Any] | None,
    changed: bool,
    settled: bool,
) -> BrowserActionVerificationContract:
    def _slice(payload: Mapping[str, Any] | None) -> dict[str, Any]:
        if not isinstance(payload, Mapping):
            return {}
        keys = (
            "target_id",
            "url",
            "title",
            "is_loading",
            "viewport_width",
            "viewport_height",
            "page_width",
            "page_height",
            "scroll_x",
            "scroll_y",
            "text_length",
            "text_excerpt",
            "active_element",
            "active_element_role",
            "active_element_value",
            "selection_start",
            "selection_end",
        )
        return {key: payload.get(key) for key in keys if payload.get(key) is not None}

    return BrowserActionVerificationContract(
        changed=bool(changed),
        settled=bool(settled),
        before=_slice(before),
        after=_slice(after),
    )
