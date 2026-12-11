"""Frame-scoped browser automation shared by every runtime.

A *frame path* names one frame document: the chain of ``<iframe>``/``<frame>`` owner
elements from the top document down. Each hop identifies its owner inside the parent
document by an element token (snapshot refs) or by a unique CSS selector (``find`` and
``target.frame_selector``).

Runtimes implement one primitive, ``frame_execute``: walk the path over CDP (the owner's
``DOM.describeNode`` frameId selects the child frame, in-process or out-of-process), run
a DOM script in that frame's :data:`BROWSER_FRAME_WORLD_NAME` isolated world, then
measure every owner with :data:`BROWSER_FRAME_OWNER_GEOMETRY_FUNCTION`. The meaning of
those measurements — top-viewport translation, scale and occlusion rules, error codes —
lives here, so the visible and isolated runtimes cannot drift apart.

Frame documents always use the isolated world: page scripts cannot read or forge the
element tokens minted there, and strict page CSP does not apply to it.
"""
from __future__ import annotations

import json
import math
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from browser_contract.services.browser.interaction import (
    BrowserFrameUnavailableError,
    BrowserFrameUnsupportedError,
    BrowserSnapshotRefStaleError,
    BrowserTargetNotActionableError,
    BrowserTargetResolutionError,
)

BROWSER_FRAME_WORLD_NAME = "browser_contract_frames"
# Matches the public frame_selector bound; deeper chains are refused rather than walked.
BROWSER_FRAME_MAX_DEPTH = 8
BROWSER_SNAPSHOT_MAX_FRAMES = 16

# Returns the owner element (a CDP node object) or null. Runs in the parent document's
# world: the main world for the top document, the frame world below it.
BROWSER_FRAME_OWNER_LOOKUP_FUNCTION = r"""function (hop) {
  let owner = null;
  if (hop && typeof hop.token === 'string') {
    const registry = globalThis.__BROWSER_CONTRACT_ELEMENT_TOKENS__;
    owner = registry && registry.byToken instanceof Map ? registry.byToken.get(hop.token) || null : null;
  } else if (hop && typeof hop.selector === 'string') {
    let matches = [];
    try { matches = document.querySelectorAll(hop.selector); } catch (_error) { return null; }
    owner = matches.length === 1 ? matches[0] : null;
  }
  if (!owner || owner.isConnected === false || owner.ownerDocument !== document) return null;
  return owner.localName === 'iframe' || owner.localName === 'frame' ? owner : null;
}"""

# Returns plain data about one owner: where its content box starts in the parent
# document's viewport, the uniform scale applied to it, and (with a child-frame point)
# whether that point is visible in the parent and actually lands on the owner.
BROWSER_FRAME_OWNER_GEOMETRY_FUNCTION = r"""function (hop, point) {
  const fail = (error_code, reason, extra) => Object.assign({ ok: false, error_code, reason }, extra || {});
  let owner = null;
  if (hop && typeof hop.token === 'string') {
    const registry = globalThis.__BROWSER_CONTRACT_ELEMENT_TOKENS__;
    owner = registry && registry.byToken instanceof Map ? registry.byToken.get(hop.token) || null : null;
    if (!owner || owner.isConnected === false || owner.ownerDocument !== document) {
      return fail('browser_snapshot_ref_stale', 'frame_owner_stale');
    }
  } else if (hop && typeof hop.selector === 'string') {
    let matches;
    try { matches = document.querySelectorAll(hop.selector); } catch (_error) {
      return fail('browser_find_invalid_target', 'invalid_frame_selector');
    }
    if (matches.length !== 1) {
      return fail('browser_frame_unavailable', matches.length ? 'ambiguous_frame' : 'frame_not_found', { frame_match_count: matches.length });
    }
    owner = matches[0];
  } else {
    return fail('browser_find_invalid_target', 'invalid_frame_hop');
  }
  if (owner.localName !== 'iframe' && owner.localName !== 'frame') {
    return fail('browser_find_invalid_target', 'not_a_frame');
  }
  const view = document.defaultView || window;
  const style = view.getComputedStyle(owner);
  const rect = owner.getBoundingClientRect();
  if (!style || style.display === 'none' || style.visibility === 'hidden' || rect.width <= 0 || rect.height <= 0) {
    return fail('browser_frame_unavailable', 'frame_not_visible');
  }
  // An origin plus one scale maps a frame only when no rotation, skew or flip applies.
  for (let node = owner; node;) {
    const computed = view.getComputedStyle(node);
    if (computed.transform && computed.transform !== 'none') {
      const matrix = new view.DOMMatrixReadOnly(computed.transform);
      if (!matrix.is2D || Math.abs(matrix.b) > 1e-6 || Math.abs(matrix.c) > 1e-6 || matrix.a <= 0 || matrix.d <= 0) {
        return fail('browser_frame_unsupported', 'frame_transform_unsupported');
      }
    }
    if (computed.rotate && computed.rotate !== 'none' && !/^0(deg|rad|turn|grad)?$/.test(computed.rotate.trim())) {
      return fail('browser_frame_unsupported', 'frame_transform_unsupported');
    }
    if (computed.scale && computed.scale !== 'none' && computed.scale.trim().split(/\s+/).some((part) => !(Number.parseFloat(part) > 0))) {
      return fail('browser_frame_unsupported', 'frame_transform_unsupported');
    }
    const root = node.getRootNode ? node.getRootNode() : null;
    node = node.parentElement || (root && root.host) || null;
  }
  const scaleX = owner.offsetWidth > 0 ? rect.width / owner.offsetWidth : 1;
  const scaleY = owner.offsetHeight > 0 ? rect.height / owner.offsetHeight : 1;
  if (Math.abs(scaleX - scaleY) > 0.01 * Math.max(scaleX, scaleY)) {
    return fail('browser_frame_unsupported', 'frame_scale_non_uniform');
  }
  const scale = (scaleX + scaleY) / 2;
  const px = (value) => Number.parseFloat(value) || 0;
  const originX = rect.left + (owner.clientLeft + px(style.paddingLeft)) * scale;
  const originY = rect.top + (owner.clientTop + px(style.paddingTop)) * scale;
  const contentWidth = Math.max(0, owner.clientWidth - px(style.paddingLeft) - px(style.paddingRight)) * scale;
  const contentHeight = Math.max(0, owner.clientHeight - px(style.paddingTop) - px(style.paddingBottom)) * scale;
  const docEl = document.documentElement;
  const viewportWidth = view.innerWidth || (docEl && docEl.clientWidth) || 0;
  const viewportHeight = view.innerHeight || (docEl && docEl.clientHeight) || 0;
  const content = { left: originX, top: originY, right: originX + contentWidth, bottom: originY + contentHeight };
  const visible = {
    left: Math.max(0, content.left), top: Math.max(0, content.top),
    right: Math.min(viewportWidth, content.right), bottom: Math.min(viewportHeight, content.bottom),
  };
  const geometry = {
    ok: true, origin_x: originX, origin_y: originY, scale, content, visible,
    viewport: { width: viewportWidth, height: viewportHeight },
  };
  if (point && Number.isFinite(point.x) && Number.isFinite(point.y)) {
    const parentPoint = { x: originX + point.x * scale, y: originY + point.y * scale };
    const inside = parentPoint.x >= visible.left && parentPoint.x < visible.right
      && parentPoint.y >= visible.top && parentPoint.y < visible.bottom;
    let hit = inside ? document.elementFromPoint(parentPoint.x, parentPoint.y) : null;
    while (hit && hit.shadowRoot && hit.shadowRoot.elementFromPoint) {
      const inner = hit.shadowRoot.elementFromPoint(parentPoint.x, parentPoint.y);
      if (!inner || inner === hit) break;
      hit = inner;
    }
    geometry.parent_point = parentPoint;
    geometry.point_inside = inside;
    geometry.point_hits_owner = hit === owner;
  }
  return geometry;
}"""

_GEOMETRY_X_KEYS = ("x", "left", "right")
_GEOMETRY_Y_KEYS = ("y", "top", "bottom")
_GEOMETRY_SIZE_KEYS = ("width", "height")
_TOKEN_STALE_CODE = BrowserSnapshotRefStaleError.error_code


@dataclass(frozen=True, slots=True)
class BrowserFrameHop:
    """One owner element, found in its parent document by exact token or unique selector."""

    token: str | None = None
    selector: str | None = None

    def __post_init__(self) -> None:
        token = self.token.strip() if isinstance(self.token, str) else None
        selector = self.selector.strip() if isinstance(self.selector, str) else None
        if bool(token) == bool(selector):
            raise ValueError("A frame hop needs exactly one of token or selector")
        object.__setattr__(self, "token", token or None)
        object.__setattr__(self, "selector", selector or None)

    def to_payload(self) -> dict[str, str]:
        return {"token": self.token} if self.token else {"selector": str(self.selector)}


BrowserFramePath = tuple[BrowserFrameHop, ...]


def browser_frame_path_from_tokens(tokens: Sequence[str] | None) -> BrowserFramePath:
    return tuple(BrowserFrameHop(token=token) for token in tokens or ())


def browser_frame_path_from_selectors(selectors: str | Sequence[str] | None) -> BrowserFramePath:
    """``frame_selector`` accepts one selector or a chain, one per nesting level."""
    if selectors is None:
        return ()
    chain = [selectors] if isinstance(selectors, str) else list(selectors)
    if not chain or not all(isinstance(item, str) and item.strip() for item in chain):
        raise ValueError("frame_selector must be a CSS selector or a chain of nonempty selectors")
    return tuple(BrowserFrameHop(selector=item) for item in chain)


def _target_frame_path(hint: Any, target: Any) -> BrowserFramePath:
    if hint is not None and getattr(hint, "frame_path", None):
        return browser_frame_path_from_tokens(hint.frame_path)
    if target is not None and getattr(target, "frame_selector", None):
        return browser_frame_path_from_selectors(target.frame_selector)
    if isinstance(target, Mapping) and target.get("frame_selector"):
        return browser_frame_path_from_selectors(target["frame_selector"])
    return ()


def browser_frame_path_for_field(field: Any) -> BrowserFramePath:
    path = _target_frame_path(getattr(field, "ref_hint", None), getattr(field, "target", None))
    assert_browser_frame_path_depth(path)
    return path


def browser_frame_path_for_request(request: Any) -> BrowserFramePath:
    """The frame document a request acts in; ``()`` is the top document.

    An exact snapshot ref chain wins over ``target.frame_selector``. ``find`` also accepts
    ``params.frame_selector``. Both drag endpoints must share one frame. A multi-field fill
    names no single frame: each field carries its own (see :func:`browser_frame_path_for_field`).
    """
    kind = getattr(getattr(request, "kind", None), "value", None)
    params = getattr(request, "params", None) or {}
    if kind == "find" and params.get("frame_selector") not in (None, [], ""):
        path = browser_frame_path_from_selectors(params["frame_selector"])
    elif kind == "drag_and_drop":
        endpoints = [
            _target_frame_path(params.get(f"{side}_hint"), params.get(side))
            for side in ("source", "target")
        ]
        if endpoints[0] != endpoints[1]:
            raise BrowserFrameUnsupportedError(
                "Drag and drop between different frame documents is not supported",
                payload={"error_code": BrowserFrameUnsupportedError.error_code, "reason": "cross_frame_drag", "side_effect_started": False},
            )
        path = endpoints[0]
    elif kind == "fill":
        path = ()
    else:
        path = _target_frame_path(getattr(request, "ref_hint", None), getattr(request, "target", None))
    assert_browser_frame_path_depth(path)
    return path


def browser_frame_path_payload(path: BrowserFramePath) -> list[dict[str, str]]:
    return [hop.to_payload() for hop in path]


def browser_frame_path_from_payload(value: Any) -> BrowserFramePath:
    if not isinstance(value, (list, tuple)):
        return ()
    hops = []
    for item in value:
        if isinstance(item, Mapping):
            hops.append(BrowserFrameHop(token=item.get("token"), selector=item.get("selector")))
    return tuple(hops)


def assert_browser_frame_path_depth(path: BrowserFramePath) -> None:
    if len(path) > BROWSER_FRAME_MAX_DEPTH:
        raise BrowserFrameUnsupportedError(
            f"Frames nested deeper than {BROWSER_FRAME_MAX_DEPTH} levels are not supported",
            payload={"error_code": BrowserFrameUnsupportedError.error_code, "reason": "frame_depth_exceeded", "depth": len(path)},
        )


def browser_frame_request_payload(path: BrowserFramePath, *, include_geometry: bool) -> dict[str, Any]:
    """The frame part of a runtime command; the runtime only walks and evaluates it."""
    payload: dict[str, Any] = {
        "path": [hop.to_payload() for hop in path],
        "world_name": BROWSER_FRAME_WORLD_NAME,
        "lookup": BROWSER_FRAME_OWNER_LOOKUP_FUNCTION,
    }
    if include_geometry:
        payload["geometry"] = BROWSER_FRAME_OWNER_GEOMETRY_FUNCTION
    return payload


def build_browser_frame_owner_call(function_source: str, hop: BrowserFrameHop | Mapping[str, Any], point: Mapping[str, Any] | None = None) -> str:
    hop_payload = hop.to_payload() if isinstance(hop, BrowserFrameHop) else dict(hop)
    arguments = [json.dumps(hop_payload, ensure_ascii=False)]
    if point is not None:
        arguments.append(json.dumps({"x": point.get("x"), "y": point.get("y")}))
    return f"({function_source})({', '.join(arguments)})"


@dataclass(frozen=True, slots=True)
class BrowserFrameTransform:
    """Affine map from a frame document's viewport to the top document's viewport."""

    origin_x: float = 0.0
    origin_y: float = 0.0
    scale: float = 1.0

    def to_top(self, x: float, y: float) -> tuple[float, float]:
        return self.origin_x + x * self.scale, self.origin_y + y * self.scale

    def to_local(self, x: float, y: float) -> tuple[float, float]:
        return (x - self.origin_x) / self.scale, (y - self.origin_y) / self.scale

    def to_dict(self) -> dict[str, float]:
        return {"origin_x": self.origin_x, "origin_y": self.origin_y, "scale": self.scale}


def _finite_number(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    number = float(value)
    return number if math.isfinite(number) else None


def compose_browser_frame_transform(frames: Sequence[Mapping[str, Any]]) -> BrowserFrameTransform:
    """Compose owner measurements ordered top → innermost into one transform."""
    origin_x, origin_y, scale = 0.0, 0.0, 1.0
    for index, frame in enumerate(frames):
        frame_origin_x = _finite_number(frame.get("origin_x"))
        frame_origin_y = _finite_number(frame.get("origin_y"))
        frame_scale = _finite_number(frame.get("scale"))
        if frame_origin_x is None or frame_origin_y is None or frame_scale is None or frame_scale <= 0:
            raise BrowserFrameUnavailableError(
                "Frame geometry is incomplete",
                payload={"error_code": BrowserFrameUnavailableError.error_code, "reason": "frame_geometry_invalid", "hop_index": index},
            )
        origin_x += frame_origin_x * scale
        origin_y += frame_origin_y * scale
        scale *= frame_scale
    return BrowserFrameTransform(origin_x=origin_x, origin_y=origin_y, scale=scale)


def _translated(value: Any, offset: float, scale: float) -> Any:
    number = _finite_number(value)
    if number is None:
        return value
    translated = offset + number * scale
    return round(translated) if isinstance(value, int) else translated


def translate_browser_frame_geometry(value: Any, transform: BrowserFrameTransform) -> Any:
    """Map every geometry-shaped dict (``x``/``y`` or ``left``/``top``) to top-viewport CSS px."""
    if isinstance(value, list):
        return [translate_browser_frame_geometry(item, transform) for item in value]
    if not isinstance(value, dict):
        return value
    translated = {key: translate_browser_frame_geometry(item, transform) for key, item in value.items()}
    is_point = _finite_number(value.get("x")) is not None and _finite_number(value.get("y")) is not None
    is_box = _finite_number(value.get("left")) is not None and _finite_number(value.get("top")) is not None
    if not (is_point or is_box):
        return translated
    for key in _GEOMETRY_X_KEYS:
        if key in value:
            translated[key] = _translated(value[key], transform.origin_x, transform.scale)
    for key in _GEOMETRY_Y_KEYS:
        if key in value:
            translated[key] = _translated(value[key], transform.origin_y, transform.scale)
    for key in _GEOMETRY_SIZE_KEYS:
        if key in value:
            translated[key] = _translated(value[key], 0.0, transform.scale)
    return translated


def _frame_error(error_code: str | None, message: str, payload: dict[str, Any]) -> BrowserTargetResolutionError:
    payload = {**payload, "error_code": error_code or BrowserFrameUnavailableError.error_code}
    if error_code == _TOKEN_STALE_CODE:
        payload.setdefault("recovery", {"next_action": "snapshot_then_retry_with_fresh_ref", "safe_retry": True})
        return BrowserSnapshotRefStaleError(message, payload=payload)
    if error_code == BrowserFrameUnsupportedError.error_code:
        return BrowserFrameUnsupportedError(message, payload=payload)
    if error_code == "browser_find_invalid_target":
        error = BrowserTargetResolutionError(message, payload=payload)
        error.error_code = "browser_find_invalid_target"
        return error
    return BrowserFrameUnavailableError(message, payload=payload)


@dataclass(frozen=True, slots=True)
class BrowserFrameEvaluation:
    """A frame script result mapped into the top viewport."""

    result: Any
    transform: BrowserFrameTransform
    frames: tuple[dict[str, Any], ...]
    # The script result before translation, in the frame document's own viewport.
    local_result: Any = None

    def point_is_actionable(self) -> tuple[bool, str | None]:
        """Whether the hit-tested point is visible through every owner and not covered."""
        for frame in self.frames:
            if frame.get("point_inside") is False:
                return False, "frame_point_outside_visible_frame"
            if frame.get("point_hits_owner") is False:
                return False, "frame_pointer_intercepted"
        return True, None

    def frame_payload(self) -> dict[str, Any]:
        return {
            "transform": self.transform.to_dict(),
            "depth": len(self.frames),
            "out_of_process": any(frame.get("out_of_process") is True for frame in self.frames),
        }


def assess_browser_frame_response(response: Mapping[str, Any], path: BrowserFramePath) -> BrowserFrameEvaluation:
    """Validate a runtime ``frame_execute`` response; raise typed errors, never guess."""
    if not isinstance(response, Mapping):
        raise BrowserFrameUnavailableError(
            "Frame command returned an invalid payload",
            payload={"error_code": BrowserFrameUnavailableError.error_code, "reason": "frame_response_invalid"},
        )
    base_payload: dict[str, Any] = {"frame_path": [hop.to_payload() for hop in path]}
    if response.get("success") is not True:
        detail = {key: response[key] for key in ("reason", "hop_index", "frame_match_count", "side_effect_started") if key in response}
        raise _frame_error(
            str(response.get("error_code") or "") or None,
            str(response.get("error") or "Frame is unavailable"),
            {**base_payload, **detail},
        )
    frames = response.get("frames")
    if not isinstance(frames, list) or len(frames) != len(path):
        raise BrowserFrameUnavailableError(
            "Frame command did not measure every frame owner",
            payload={**base_payload, "error_code": BrowserFrameUnavailableError.error_code, "reason": "frame_geometry_missing"},
        )
    for index, frame in enumerate(frames):
        if not isinstance(frame, Mapping) or frame.get("ok") is not True:
            detail = dict(frame) if isinstance(frame, Mapping) else {}
            raise _frame_error(
                str(detail.get("error_code") or "") or None,
                f"Frame owner {index} is not usable: {detail.get('reason') or 'unknown'}",
                {**base_payload, "reason": detail.get("reason"), "hop_index": index},
            )
    measured = tuple(dict(frame) for frame in frames)
    transform = compose_browser_frame_transform(measured)
    return BrowserFrameEvaluation(
        result=translate_browser_frame_geometry(response.get("result"), transform),
        transform=transform,
        frames=measured,
        local_result=response.get("result"),
    )


def assert_browser_frame_point_actionable(evaluation: BrowserFrameEvaluation, payload: Mapping[str, Any], *, action: str = "click") -> None:
    actionable, reason = evaluation.point_is_actionable()
    if actionable:
        return
    raise BrowserTargetNotActionableError(
        f"Browser {action} target inside a frame is not actionable: " + str(reason),
        payload={**dict(payload), "error_code": BrowserTargetNotActionableError.error_code, "reason": reason, "input_dispatched": False},
    )


def with_find_frame_selector(result: Any, frame_selector: str | Sequence[str]) -> Any:
    """A frame ``find`` reports the chain it searched, and each item's target acts in that frame."""
    if not isinstance(result, Mapping):
        return result
    chain = [frame_selector] if isinstance(frame_selector, str) else list(frame_selector)
    items = []
    for item in result.get("items") or []:
        if isinstance(item, Mapping):
            target = {**dict(item.get("target") or {}), "frame_selector": chain}
            items.append({**item, "frame_selector": chain, "target": target})
    return {**result, "frame_selector": chain, "items": items}


FrameExecutor = Callable[[BrowserFramePath, str], Awaitable[Mapping[str, Any]]]


async def expand_browser_snapshot_frames(
    nodes: list[dict[str, Any]],
    *,
    execute_in_frame: FrameExecutor,
    build_frame_script: Callable[[int], str],
    node_limit: int,
    base_path: BrowserFramePath = (),
) -> list[dict[str, Any]]:
    """Inline each visible frame's document under its owner node.

    ``build_frame_script(remaining)`` returns the same snapshot script bounded to the
    remaining node budget. A frame that cannot be read keeps its owner line with a
    ``frame_status`` so the model sees the frame exists and why its content is absent.
    """
    budget = {"frames": BROWSER_SNAPSHOT_MAX_FRAMES, "nodes": max(0, node_limit - len(nodes))}
    return await _expand_frames(nodes, execute_in_frame, build_frame_script, base_path, budget)


async def _expand_frames(
    nodes: list[dict[str, Any]],
    execute_in_frame: FrameExecutor,
    build_frame_script: Callable[[int], str],
    base_path: BrowserFramePath,
    budget: dict[str, int],
) -> list[dict[str, Any]]:
    expanded: list[dict[str, Any]] = []
    for node in nodes:
        base_tokens = [hop.token for hop in base_path if hop.token]
        entry = {**node, "frame_path": base_tokens} if base_path else dict(node)
        expanded.append(entry)
        if node.get("frame_owner") is not True:
            continue
        token = node.get("element_token")
        if not isinstance(token, str) or not token:
            entry["frame_status"] = "unavailable"
            entry["frame_reason"] = "frame_owner_untracked"
            continue
        path = (*base_path, BrowserFrameHop(token=token))
        if len(path) > BROWSER_FRAME_MAX_DEPTH:
            entry["frame_status"] = "skipped"
            entry["frame_reason"] = "frame_depth_exceeded"
            continue
        if budget["frames"] <= 0 or budget["nodes"] <= 0:
            entry["frame_status"] = "skipped"
            entry["frame_reason"] = "frame_budget_exhausted"
            continue
        budget["frames"] -= 1
        try:
            evaluation = assess_browser_frame_response(await execute_in_frame(path, build_frame_script(budget["nodes"])), path)
        except BrowserTargetResolutionError as exc:
            entry["frame_status"] = "unavailable"
            entry["frame_reason"] = (exc.payload or {}).get("reason") or exc.error_code
            continue
        result = evaluation.result if isinstance(evaluation.result, Mapping) else {}
        child_nodes = [dict(child) for child in result.get("nodes") or [] if isinstance(child, Mapping)]
        child_nodes = child_nodes[: budget["nodes"]]
        budget["nodes"] -= len(child_nodes)
        entry["frame_status"] = "ok"
        if isinstance(result.get("url"), str):
            entry["frame_url"] = result["url"]
        owner_depth = int(node.get("depth") or 0)
        for child in child_nodes:
            child["depth"] = owner_depth + 1 + int(child.get("depth") or 0)
        expanded.extend(await _expand_frames(child_nodes, execute_in_frame, build_frame_script, path, budget))
    return expanded
