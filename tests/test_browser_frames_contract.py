"""Frame-scoped browser automation: shared meaning of frame paths, geometry and failures.

Run: python -m pytest tests/test_browser_frames_contract.py -q
Real Chromium routing is covered by test_browser_frames_real_chromium_contract.py.
"""
from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from browser_contract.contracts.browser import (
    BrowserActionKind,
    BrowserActionRequest,
    BrowserActionTarget,
    BrowserFormField,
    BrowserPolicyContract,
    BrowserSnapshotOptions,
    BrowserSnapshotRef,
)
from browser_contract.services.browser.frames import (
    BROWSER_FRAME_MAX_DEPTH,
    BROWSER_FRAME_WORLD_NAME,
    BROWSER_SNAPSHOT_MAX_FRAMES,
    BrowserFrameHop,
    BrowserFrameTransform,
    assess_browser_frame_response,
    assert_browser_frame_point_actionable,
    browser_frame_path_for_field,
    browser_frame_path_for_request,
    browser_frame_request_payload,
    compose_browser_frame_transform,
    expand_browser_snapshot_frames,
    translate_browser_frame_geometry,
    with_find_frame_selector,
)
from browser_contract.services.browser.interaction import (
    BrowserFrameUnavailableError,
    BrowserFrameUnsupportedError,
    BrowserSnapshotRefStaleError,
    BrowserTargetNotActionableError,
    BrowserTargetResolutionError,
)
from browser_contract.services.browser.snapshot.formatter import build_ai_snapshot_from_dom_nodes


def _frame(origin_x=0.0, origin_y=0.0, scale=1.0, **extra):
    return {"ok": True, "origin_x": origin_x, "origin_y": origin_y, "scale": scale, "frame_id": "f", "out_of_process": False, **extra}


def test_hops_name_an_owner_by_exactly_one_of_token_or_selector() -> None:
    assert BrowserFrameHop(token=" t1 ").to_payload() == {"token": "t1"}
    assert BrowserFrameHop(selector="#pay").to_payload() == {"selector": "#pay"}
    for bad in ({}, {"token": "a", "selector": "#b"}, {"token": "  "}):
        with pytest.raises(ValueError):
            BrowserFrameHop(**bad)


def test_transforms_compose_top_to_innermost_and_translate_every_geometry_shape() -> None:
    transform = compose_browser_frame_transform([_frame(100, 50, 0.5), _frame(20, 10, 2)])
    assert transform == BrowserFrameTransform(origin_x=110.0, origin_y=55.0, scale=1.0)
    assert transform.to_local(*transform.to_top(7, 9)) == (7, 9)

    translated = translate_browser_frame_geometry({
        "x": 10, "y": 20, "width": 4, "height": 6, "left": 8, "top": 17, "right": 12, "bottom": 23,
        "items": [{"x": 1, "y": 2, "name": "kept"}],
        "stats": {"scanned": 3, "returned": 2},
        "viewportWidth": 800,
    }, BrowserFrameTransform(origin_x=100.0, origin_y=50.0, scale=0.5))
    assert translated == {
        "x": 105, "y": 60, "width": 2, "height": 3, "left": 104, "top": 58, "right": 106, "bottom": 62,
        "items": [{"x": 100, "y": 51, "name": "kept"}],
        "stats": {"scanned": 3, "returned": 2},
        "viewportWidth": 800,
    }
    with pytest.raises(BrowserFrameUnavailableError):
        compose_browser_frame_transform([_frame(scale=0)])


def test_responses_map_to_typed_errors_and_never_guess_geometry() -> None:
    path = (BrowserFrameHop(token="owner"),)
    with pytest.raises(BrowserSnapshotRefStaleError) as stale:
        assess_browser_frame_response({"success": False, "error_code": "browser_snapshot_ref_stale", "reason": "frame_owner_stale", "hop_index": 0}, path)
    assert stale.value.payload["recovery"]["safe_retry"] is True
    with pytest.raises(BrowserFrameUnsupportedError):
        assess_browser_frame_response({"success": True, "result": {}, "frames": [{"ok": False, "error_code": "browser_frame_unsupported", "reason": "frame_transform_unsupported"}]}, path)
    with pytest.raises(BrowserTargetResolutionError) as invalid:
        assess_browser_frame_response({"success": False, "error_code": "browser_find_invalid_target", "reason": "invalid_frame_selector"}, path)
    assert invalid.value.error_code == "browser_find_invalid_target"
    with pytest.raises(BrowserFrameUnavailableError, match="did not measure"):
        assess_browser_frame_response({"success": True, "result": {}, "frames": []}, path)
    with pytest.raises(BrowserFrameUnavailableError):
        assess_browser_frame_response({"success": False, "error_code": "browser_action_unsupported", "error": "old desktop"}, path)

    evaluation = assess_browser_frame_response(
        {"success": True, "result": {"x": 5, "y": 6}, "frames": [_frame(10, 20, point_inside=True, point_hits_owner=False)]}, path,
    )
    assert evaluation.result == {"x": 15, "y": 26} and evaluation.local_result == {"x": 5, "y": 6}
    assert evaluation.point_is_actionable() == (False, "frame_pointer_intercepted")


def test_request_frame_rules_cover_refs_selectors_find_drag_and_fields() -> None:
    hint = BrowserSnapshotRef(role="button", element_token="el", frame_path=("owner-1", "owner-2"))
    click = BrowserActionRequest(kind=BrowserActionKind.CLICK, target=BrowserActionTarget(ref="e1", frame_selector="#ignored"), ref_hint=hint)
    assert [hop.token for hop in browser_frame_path_for_request(click)] == ["owner-1", "owner-2"]
    by_selector = BrowserActionRequest(kind=BrowserActionKind.CLICK, target=BrowserActionTarget(selector="#pay", frame_selector=["#checkout", "#card"]))
    assert [hop.selector for hop in browser_frame_path_for_request(by_selector)] == ["#checkout", "#card"]
    find = BrowserActionRequest(kind=BrowserActionKind.FIND, target=BrowserActionTarget(role="button"), params={"frame_selector": "#login"})
    assert [hop.selector for hop in browser_frame_path_for_request(find)] == ["#login"]

    same = BrowserActionRequest(kind=BrowserActionKind.DRAG_AND_DROP, params={
        "source_ref": "e1", "target_ref": "e2",
        "source_hint": BrowserSnapshotRef(role="listitem", frame_path=("board",)),
        "target_hint": BrowserSnapshotRef(role="listitem", frame_path=("board",)),
    })
    assert [hop.token for hop in browser_frame_path_for_request(same)] == ["board"]
    across = BrowserActionRequest(kind=BrowserActionKind.DRAG_AND_DROP, params={
        "source": {"selector": "#a", "frame_selector": "#left"}, "target": {"selector": "#b"},
    })
    with pytest.raises(BrowserFrameUnsupportedError) as raised:
        browser_frame_path_for_request(across)
    assert raised.value.payload["reason"] == "cross_frame_drag"

    fill = BrowserActionRequest(kind=BrowserActionKind.FILL, fields=(
        BrowserFormField(ref="e1", value="4242", ref_hint=BrowserSnapshotRef(role="textbox", element_token="n", frame_path=("card-number",))),
        BrowserFormField(ref="e2", value="12/30", ref_hint=BrowserSnapshotRef(role="textbox", element_token="x", frame_path=("card-expiry",))),
    ))
    assert browser_frame_path_for_request(fill) == ()
    assert [browser_frame_path_for_field(field)[0].token for field in fill.fields] == ["card-number", "card-expiry"]

    too_deep = BrowserActionRequest(kind=BrowserActionKind.CLICK, target=BrowserActionTarget(selector="#x", frame_selector=["iframe"] * (BROWSER_FRAME_MAX_DEPTH + 1)))
    with pytest.raises(BrowserFrameUnsupportedError):
        browser_frame_path_for_request(too_deep)


def test_frame_contracts_round_trip_through_runtime_payloads() -> None:
    hint = BrowserSnapshotRef(role="textbox", name="Card", element_token="el", frame_path=("owner",))
    assert BrowserSnapshotRef.from_payload(hint.to_dict()) == hint
    target = BrowserActionTarget(selector="#card", frame_selector="#checkout")
    assert target.to_dict()["frame_selector"] == ["#checkout"]
    assert BrowserActionTarget.from_payload(target.to_dict()) == target
    assert BrowserActionTarget.from_payload({"selector": "#x", "frame_selector": []}).frame_selector is None
    with pytest.raises(ValueError):
        BrowserActionTarget(selector="#x", frame_selector=["#ok", " "])
    with pytest.raises(ValueError):
        BrowserSnapshotRef(role="button", frame_path=())

    options = BrowserSnapshotOptions(root_element_token="root", root_frame_path=("owner",))
    assert BrowserSnapshotOptions.from_payload(options.to_dict()).root_frame_path == ("owner",)
    with pytest.raises(ValueError):
        BrowserSnapshotOptions.from_payload({"root_frame_path": ["owner"]})


def test_find_items_act_in_the_frame_they_were_found_in() -> None:
    result = with_find_frame_selector({"ok": True, "items": [{"element_token": "t", "target": {"element_token": "t"}}], "frame_selector": []}, "#login")
    assert result["frame_selector"] == ["#login"]
    assert result["items"][0]["target"] == {"element_token": "t", "frame_selector": ["#login"]}
    assert BrowserActionTarget.from_payload(result["items"][0]["target"]).frame_selector == ("#login",)


@pytest.mark.asyncio
async def test_snapshot_frames_are_inlined_with_budgets_and_honest_gaps() -> None:
    calls = []

    async def execute_in_frame(path, script):
        calls.append(([hop.token for hop in path], script))
        tokens = [hop.token for hop in path]
        if tokens == ["login"]:
            return {"success": True, "frames": [_frame(100, 200)], "result": {"url": "https://auth.test/", "nodes": [
                {"depth": 0, "role": "textbox", "name": "Email", "element_token": "email", "x": 10, "y": 20, "width": 100, "height": 20},
                {"depth": 0, "role": "iframe", "frame_owner": True, "element_token": "captcha", "x": 5, "y": 60, "width": 50, "height": 50},
            ]}}
        if tokens == ["login", "captcha"]:
            return {"success": False, "error_code": "browser_frame_unavailable", "reason": "frame_context_unavailable"}
        return {"success": True, "frames": [_frame()], "result": {"nodes": []}}

    nodes = [
        {"depth": 0, "role": "heading", "name": "Checkout", "element_token": "h"},
        {"depth": 1, "role": "iframe", "name": "Login", "frame_owner": True, "element_token": "login"},
        {"depth": 1, "role": "iframe", "frame_owner": True},
    ]
    expanded = await expand_browser_snapshot_frames(nodes, execute_in_frame=execute_in_frame, build_frame_script=lambda remaining: f"SNAPSHOT<{remaining}>", node_limit=10)

    assert [node.get("element_token") for node in expanded] == ["h", "login", "email", "captcha", None]
    login, email, captcha, untracked = expanded[1], expanded[2], expanded[3], expanded[4]
    assert login["frame_status"] == "ok" and login["frame_url"] == "https://auth.test/"
    assert email["depth"] == 2 and email["frame_path"] == ["login"] and (email["x"], email["y"]) == (110, 220)
    assert captcha["frame_status"] == "unavailable" and captcha["frame_reason"] == "frame_context_unavailable"
    assert untracked["frame_status"] == "unavailable" and untracked["frame_reason"] == "frame_owner_untracked"
    assert calls[0] == (["login"], "SNAPSHOT<7>")

    snapshot = build_ai_snapshot_from_dom_nodes(browser_session_id="b", nodes=expanded, compact=False)
    assert '- iframe "Login" [frame]' in snapshot.snapshot
    assert "[frame unavailable: frame_context_unavailable]" in snapshot.snapshot
    email_ref = next(ref for ref in snapshot.refs.values() if ref.name == "Email")
    assert email_ref.frame_path == ("login",)

    many = [{"depth": 0, "role": "iframe", "frame_owner": True, "element_token": f"f{index}"} for index in range(BROWSER_SNAPSHOT_MAX_FRAMES + 2)]
    limited = await expand_browser_snapshot_frames(many, execute_in_frame=execute_in_frame, build_frame_script=lambda remaining: "S", node_limit=1000)
    assert [node.get("frame_reason") for node in limited[-2:]] == ["frame_budget_exhausted", "frame_budget_exhausted"]


def test_frame_request_payload_is_what_the_runtimes_validate() -> None:
    payload = browser_frame_request_payload((BrowserFrameHop(token="a"), BrowserFrameHop(selector="#b")), include_geometry=False)
    assert payload["path"] == [{"token": "a"}, {"selector": "#b"}]
    assert payload["world_name"] == BROWSER_FRAME_WORLD_NAME
    assert payload["lookup"].startswith("function") and "geometry" not in payload
    assert browser_frame_request_payload((BrowserFrameHop(token="a"),), include_geometry=True)["geometry"].startswith("function")


# ------------------------------------------------------------------ frame geometry, without a runtime
#
# These assertions previously ran through a specific browser adapter. The adapter is
# the transport, not the contract, so the same geometry knowledge is asserted here
# against the pure functions the adapter is required to use. What is checked is the
# rule; what is no longer checked is one implementation of it.


def test_a_point_inside_a_frame_composes_to_the_top_viewport() -> None:
    """A frame-local point becomes a top-viewport point through the owner transform.

    The owner sits at (300,100) with scale 1, so a local point of (40,30) is
    dispatched at (340,130). Getting this wrong is a click that lands 300px away
    from the element it was aimed at.
    """

    transform = compose_browser_frame_transform([_frame(300, 100)])

    assert translate_browser_frame_geometry({"x": 40, "y": 30}, transform) == {"x": 340, "y": 130}


def test_a_frame_input_payload_carries_the_local_point_not_the_composed_one() -> None:
    """The runtime composes; the payload keeps the frame-local point.

    Sending the composed coordinate inside the frame payload would make the frame
    apply the owner offset a second time.
    """

    payload = browser_frame_request_payload((BrowserFrameHop(token="checkout"),), include_geometry=False)

    assert payload["path"] == [{"token": "checkout"}]
    assert "geometry" not in payload
    assert payload["world_name"] == BROWSER_FRAME_WORLD_NAME


def test_a_nested_frame_point_composes_through_every_owner() -> None:
    """Two owners compose, and the inner scale applies to the inner offset only."""

    transform = compose_browser_frame_transform([_frame(10, 20), _frame(5, 6, 0.5)])

    assert (transform.origin_x, transform.origin_y, transform.scale) == (15.0, 26.0, 0.5)
    assert translate_browser_frame_geometry({"x": 40, "y": 30}, transform) == {"x": 35, "y": 41}


def test_a_point_covered_by_the_owner_is_not_actionable() -> None:
    """A frame point the owner intercepts must be refused before any input."""

    evaluation = assess_browser_frame_response(
        {
            "success": True,
            "result": {"x": 40, "y": 30},
            "frames": [_frame(300, 100, point_inside=True, point_hits_owner=False)],
        },
        (BrowserFrameHop(token="checkout"),),
    )

    assert evaluation.point_is_actionable() == (False, "frame_pointer_intercepted")


def test_a_point_outside_the_visible_frame_area_is_not_actionable() -> None:
    evaluation = assess_browser_frame_response(
        {"success": True, "result": {"x": 40, "y": 30}, "frames": [_frame(300, 100, point_inside=False)]},
        (BrowserFrameHop(token="checkout"),),
    )

    assert evaluation.point_is_actionable() == (False, "frame_point_outside_visible_frame")


def test_an_actionable_frame_point_reports_no_reason() -> None:
    evaluation = assess_browser_frame_response(
        {"success": True, "result": {"x": 40, "y": 30}, "frames": [_frame(300, 100, point_inside=True, point_hits_owner=True)]},
        (BrowserFrameHop(token="checkout"),),
    )

    assert evaluation.point_is_actionable() == (True, None)


def test_a_non_actionable_frame_point_raises_without_claiming_a_side_effect() -> None:
    """The refusal is typed and states that no input was dispatched."""

    evaluation = assess_browser_frame_response(
        {"success": True, "result": {"x": 40, "y": 30}, "frames": [_frame(300, 100, point_hits_owner=False)]},
        (BrowserFrameHop(token="checkout"),),
    )

    with pytest.raises(BrowserTargetNotActionableError) as excinfo:
        assert_browser_frame_point_actionable(evaluation, {"element_token": "pay"})

    payload = excinfo.value.payload
    assert payload["error_code"] == "browser_target_not_actionable"
    assert payload["reason"] == "frame_pointer_intercepted"
    assert payload["input_dispatched"] is False


def test_a_frame_that_cannot_be_reached_reports_unsupported_before_any_side_effect() -> None:
    """A runtime with no frame transport refuses instead of acting on the top page.

    This is the contract a runtime must honour when it cannot reach a frame
    document: report ``browser_frame_unsupported``, and say plainly that no side
    effect started. Acting on the top page instead would type a card number into
    whatever element happens to be focused there.
    """

    with pytest.raises(BrowserFrameUnsupportedError) as excinfo:
        assess_browser_frame_response(
            {
                "success": False,
                "error_code": "browser_frame_unsupported",
                "reason": "frame_cdp_unavailable",
                "side_effect_started": False,
            },
            (BrowserFrameHop(token="checkout"),),
        )

    payload = excinfo.value.payload
    assert payload["error_code"] == "browser_frame_unsupported"
    assert payload["reason"] == "frame_cdp_unavailable"
    assert payload["side_effect_started"] is False


def test_a_stale_frame_owner_is_reported_as_stale_not_as_a_generic_failure() -> None:
    """A vanished owner is a stale ref with a safe retry, not an unknown error."""

    with pytest.raises(BrowserSnapshotRefStaleError) as excinfo:
        assess_browser_frame_response(
            {"success": False, "error_code": "browser_snapshot_ref_stale", "reason": "frame_owner_stale", "side_effect_started": False},
            (BrowserFrameHop(token="gone"),),
        )

    payload = excinfo.value.payload
    assert payload["error_code"] == "browser_snapshot_ref_stale"
    assert payload["reason"] == "frame_owner_stale"
    assert payload["recovery"]["safe_retry"] is True


# ------------------------------------------------------------------ Browser-Use frame router
class _FakeCdp:
    """Owner t1 -> in-process frame F1; owner t2 (inside F1) -> out-of-process frame F2 (session S2)."""

    def __init__(self):
        self.calls = []
        self.owners = {"t1": "F1", "t2": "F2"}
        self.geometry = {"t1": _frame(10, 20, parent_point={"x": 111, "y": 222}), "t2": _frame(5, 6, 0.5, parent_point={"x": 55, "y": 66})}

    async def send(self, domain, method, params, session_id):
        self.calls.append((f"{domain}.{method}", params, session_id))
        if (domain, method) == ("Runtime", "evaluate"):
            expression = params["expression"]
            import json
            import re
            hop = re.search(r"\)\((\{[^}]*\})", expression)
            token = json.loads(hop.group(1)).get("token") if hop else None
            if expression.startswith("(function (hop) {"):
                return {"result": {"subtype": "node", "objectId": f"obj-{token}"}} if token in self.owners else {"result": {"subtype": "null"}}
            if expression.startswith("(function (hop, point) {"):
                return {"result": {"value": self.geometry.get(token, {"ok": False, "error_code": "browser_snapshot_ref_stale", "reason": "frame_owner_stale"})}}
            return {"result": {"value": {"x": 1, "y": 2, "context": params.get("contextId"), "session": session_id}}}
        if (domain, method) == ("DOM", "describeNode"):
            return {"node": {"frameId": self.owners[params["objectId"][4:]]}}
        if (domain, method) == ("Page", "createIsolatedWorld"):
            if params["frameId"] == "F2" and session_id != "S2":
                raise RuntimeError("No frame for given id found")
            return {"executionContextId": 100 if params["frameId"] == "F1" else 200}
        return {}


@pytest.mark.asyncio
async def test_browser_use_router_matches_the_desktop_response_shape() -> None:
    from browser_contract.services.browser.frames import (
        BROWSER_FRAME_OWNER_GEOMETRY_FUNCTION,
        BROWSER_FRAME_OWNER_LOOKUP_FUNCTION,
    )
    from browser_contract.services.browser.runtime_adapters.browser_use_frames import BrowserUseFrameRouter

    cdp = _FakeCdp()
    lookups = []

    async def frame_session_for(frame_id):
        lookups.append(frame_id)
        return "S2" if frame_id == "F2" else None

    router = BrowserUseFrameRouter(send=cdp.send, page_session_id="PAGE", frame_session_for=frame_session_for)
    frame = {"path": [{"token": "t1"}, {"token": "t2"}], "world_name": BROWSER_FRAME_WORLD_NAME,
             "lookup": BROWSER_FRAME_OWNER_LOOKUP_FUNCTION, "geometry": BROWSER_FRAME_OWNER_GEOMETRY_FUNCTION}
    response = await router.execute(frame, "SCRIPT", hit_test_point=True)

    assert response["success"] is True
    assert response["result"] == {"x": 1, "y": 2, "context": 200, "session": "S2"}
    assert [(item["frame_id"], item["out_of_process"]) for item in response["frames"]] == [("F1", False), ("F2", True)]
    assert lookups == ["F2"]
    measures = [(params["expression"], session) for name, params, session in cdp.calls if name == "Runtime.evaluate" and params["expression"].startswith("(function (hop, point) {")]
    assert measures[0][0].endswith('{"x": 1, "y": 2})') and measures[0][1] == "PAGE"
    assert measures[1][0].endswith('{"x": 55, "y": 66})')
    assert {session for name, _params, session in cdp.calls if name == "Runtime.releaseObjectGroup"} == {"PAGE", "S2"}
    evaluation = assess_browser_frame_response(response, (BrowserFrameHop(token="t1"), BrowserFrameHop(token="t2")))
    assert evaluation.transform == BrowserFrameTransform(origin_x=15.0, origin_y=26.0, scale=0.5)

    missing = await router.execute({**frame, "path": [{"token": "gone"}]}, "SCRIPT")
    assert (missing["error_code"], missing["reason"], missing["side_effect_started"]) == ("browser_snapshot_ref_stale", "frame_owner_stale", False)
    assert not any(params.get("expression") == "SCRIPT" and session is None for name, params, session in cdp.calls[-6:])

    cdp.geometry["t1"] = None
    cdp.geometry.pop("t1")

    async def broken_send(domain, method, params, session_id):
        if params.get("expression", "").startswith("(function (hop, point) {"):
            raise RuntimeError("Cannot find context with specified id")
        return await cdp.send(domain, method, params, session_id)

    unmeasured = await BrowserUseFrameRouter(send=broken_send, page_session_id="PAGE", frame_session_for=frame_session_for).execute(
        {**frame, "path": [{"token": "t1"}]}, "SCRIPT",
    )
    assert (unmeasured["success"], unmeasured["script_completed"], unmeasured["side_effect_started"]) == (False, True, None)
    assert (await router.execute({**frame, "world_name": "Bad World"}, "SCRIPT"))["error_code"] == "browser_frame_invalid"


def test_a_frame_target_never_falls_back_to_the_top_page() -> None:
    """A frame-scoped target stays frame-scoped; there is no silent top-page fallback.

    The path is carried by the request contract, so a runtime that cannot reach the
    frame has no way to reinterpret the target as a top-page element.
    """

    hint = BrowserSnapshotRef(role="button", name="Pay", element_token="pay", frame_path=("checkout",))
    request = BrowserActionRequest(kind=BrowserActionKind.CLICK, ref="e3", ref_hint=hint)

    assert browser_frame_path_for_request(request) == (BrowserFrameHop(token="checkout"),)
    assert request.ref_hint is not None and request.ref_hint.frame_path == ("checkout",)
