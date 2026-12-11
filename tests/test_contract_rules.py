"""Rules this contract layer owns, pinned to measured failures.

Every test here corresponds to a failure recorded in the module docstring: a click
that pressed the wrong element after the layout moved, text that landed in an
earlier field while ``type`` reported success, a repeated screenshot read as fresh
progress, and an evaluate wrapper that reported success after a compile failure.

The rules are pure functions of their arguments, which is why they can be pinned
without launching a browser.
"""

from __future__ import annotations

import asyncio

import pytest

from browser_contract.contracts.browser import keys
from browser_contract.services.browser import evaluate_script
from browser_contract.services.browser import evaluate_scanner
from browser_contract.services.browser import evaluate_source
from browser_contract.services.browser import pointer_aim
from browser_contract.services.browser import screenshot_freshness
from browser_contract.services.browser import typing_route
from browser_contract.utils import text_truncation


# --------------------------------------------------------------------------
# typing_route: insertText only where the probe saw a text-editable focus
# --------------------------------------------------------------------------


def test_text_editable_focus_keeps_insert_text():
    focus = {"ok": True, "editable": True, "tag": "input"}
    assert typing_route.typing_route_for_focus(focus) == typing_route.TYPING_ROUTE_INSERT_TEXT


@pytest.mark.parametrize(
    "focus",
    [
        None,
        {},
        {"editable": True},  # probe never reported ok
        {"ok": False, "editable": True},
        {"ok": True, "editable": False},  # canvas, body, keyboard widget
        {"ok": True, "editable": False, "tag": "div", "role": "textbox"},
    ],
)
def test_every_other_focus_gets_key_presses(focus):
    assert typing_route.typing_route_for_focus(focus) == typing_route.TYPING_ROUTE_KEY_EVENTS


def test_unobserved_focus_summary_says_so():
    assert typing_route.typing_focus_summary(None) == {"observed": False}
    assert typing_route.typing_focus_summary({}) == {"observed": False}
    assert typing_route.typing_focus_summary({"editable": True}) == {"observed": False}


def test_observed_focus_summary_keeps_editable_even_when_false():
    summary = typing_route.typing_focus_summary(
        {"ok": True, "editable": False, "tag": "canvas", "id": "", "focused": True}
    )
    # An observed focus reports the focus itself; only an unobserved one says so.
    assert "observed" not in summary
    assert summary["editable"] is False  # kept even when False: it is the decision input
    assert summary["tag"] == "canvas"
    assert "id" not in summary  # empty fields are dropped


def test_key_events_carry_text_so_chromium_dispatches_input():
    events = typing_route.cdp_key_events_for_text("Hi")
    assert len(events) == 4  # keyDown + keyUp per character
    first = events[0]
    assert first["type"] == "keyDown"
    assert first["text"] == "H"
    assert first["code"] == "KeyH"
    assert first["windowsVirtualKeyCode"] == ord("H")
    assert events[1]["type"] == "keyUp"
    assert "text" not in events[1]


def test_enter_carries_carriage_return_and_no_key_code_is_invented_for_hangul():
    events = typing_route.cdp_key_events_for_text("\n")
    assert events[0]["key"] == "Enter"
    assert events[0]["text"] == "\r"

    hangul = typing_route.cdp_key_events_for_text("가")
    assert hangul[0]["text"] == "가"
    assert hangul[0]["code"] == ""  # off the US layout: text without a key code
    assert hangul[0]["windowsVirtualKeyCode"] == 0


def test_shifted_character_maps_to_its_base_key():
    events = typing_route.cdp_key_events_for_text("!")
    assert events[0]["code"] == "Digit1"
    assert events[0]["text"] == "!"


# --------------------------------------------------------------------------
# pointer_aim: a click presses only where its target still is
# --------------------------------------------------------------------------


def test_moved_target_failure_reports_no_side_effect():
    failure = pointer_aim.pointer_target_moved_failure({"hit": "other-button"})
    assert failure["reason"] == pointer_aim.POINTER_TARGET_MOVED
    assert failure["error_code"] == "browser_target_not_actionable"
    assert failure["side_effect_started"] is False
    assert failure["hit"] == "other-button"


def test_failure_shape_survives_a_non_dict_hit():
    failure = pointer_aim.pointer_target_moved_failure(None)
    assert failure["hit"] is None
    assert failure["side_effect_started"] is False


def _aim_case(aim, move_ok, hits, resolved="resolved"):
    """Run aim_pointer_at_target against scripted runtime primitives."""
    calls = {"move": 0, "hit": 0, "resolve": 0}
    hit_queue = list(hits)

    def aim_of(_target):
        return aim

    async def move(_x, _y):
        calls["move"] += 1
        return move_ok

    async def hit(_token, _x, _y):
        calls["hit"] += 1
        return hit_queue.pop(0) if hit_queue else {"ok": False}

    async def resolve():
        calls["resolve"] += 1
        return resolved

    target, note, failure = asyncio.run(
        pointer_aim.aim_pointer_at_target(
            "original", aim_of=aim_of, move=move, hit=hit, resolve=resolve
        )
    )
    return target, note, failure, calls


def test_aim_that_lands_on_the_target_presses_without_a_note():
    target, note, failure, calls = _aim_case(("tok", 10, 20), True, [{"ok": True}])
    assert (target, note, failure) == ("original", None, None)
    assert calls == {"move": 1, "hit": 1, "resolve": 0}


def test_aim_that_misses_once_retargets_and_reports_the_retarget():
    target, note, failure, calls = _aim_case(
        ("tok", 10, 20), True, [{"ok": False}, {"ok": True}]
    )
    assert target == "resolved"
    assert note == {"retargeted": True}
    assert failure is None
    assert calls["resolve"] == 1


def test_aim_that_misses_twice_fails_before_any_press():
    target, note, failure, calls = _aim_case(
        ("tok", 10, 20), True, [{"ok": False}, {"ok": False}]
    )
    assert note is None
    assert failure["reason"] == pointer_aim.POINTER_TARGET_MOVED
    assert failure["side_effect_started"] is False
    assert calls["hit"] == 2


def test_no_aim_means_the_check_does_not_apply():
    target, note, failure, calls = _aim_case(None, True, [])
    assert (target, note, failure) == ("original", None, None)
    assert calls["move"] == 0


def test_undelivered_move_presses_as_before_instead_of_failing():
    target, note, failure, calls = _aim_case(("tok", 10, 20), False, [])
    assert (target, note, failure) == ("original", None, None)
    assert calls["hit"] == 0


# --------------------------------------------------------------------------
# screenshot_freshness: repeated pixels are reported, not passed off as fresh
# --------------------------------------------------------------------------


class _FakeRuntimeState:
    def __init__(self):
        self.table = {}

    def get_table(self, scope, key, field, default):
        return self.table.get((scope, field), default)

    def set_table(self, scope, key, field, value):
        self.table[(scope, field)] = value


def test_scope_is_one_per_session_not_per_adapter_or_ai():
    assert screenshot_freshness.browser_session_scope_id("abc") == "browser:abc"
    assert screenshot_freshness.browser_session_scope_id("browser:abc") == "browser:abc"
    assert screenshot_freshness.browser_session_scope_id("  abc  ") == "browser:abc"
    assert screenshot_freshness.browser_session_scope_id("") == ""
    assert screenshot_freshness.browser_session_scope_id(None) == ""


def test_identical_pixels_are_marked_as_a_repeat():
    state = _FakeRuntimeState()
    first = {"basis_frame_id": "/tmp/shot-1:deadbeef"}
    second = {"basis_frame_id": "/tmp/shot-2:deadbeef"}  # new path stem, same pixels

    out1 = screenshot_freshness.annotate_repeated_screenshot_frame(
        first, runtime_state=state, browser_session_id="s1"
    )
    out2 = screenshot_freshness.annotate_repeated_screenshot_frame(
        second, runtime_state=state, browser_session_id="s1"
    )

    assert "repeated_frame" not in out1
    assert out2["repeated_frame"] is True
    assert out2["frame_freshness"] == "repeated"
    assert out2["repeated_frame_of"] == "/tmp/shot-2:deadbeef"
    assert out2["frame_freshness_note"] == screenshot_freshness.REPEATED_FRAME_NOTE


def test_changed_pixels_are_not_a_repeat():
    state = _FakeRuntimeState()
    for digest in ("aaaa", "bbbb"):
        out = screenshot_freshness.annotate_repeated_screenshot_frame(
            {"basis_frame_id": f"/tmp/x:{digest}"},
            runtime_state=state,
            browser_session_id="s1",
        )
        assert "repeated_frame" not in out


def test_a_different_session_does_not_inherit_the_previous_digest():
    state = _FakeRuntimeState()
    payload = {"basis_frame_id": "/tmp/x:same"}
    screenshot_freshness.annotate_repeated_screenshot_frame(
        payload, runtime_state=state, browser_session_id="s1"
    )
    out = screenshot_freshness.annotate_repeated_screenshot_frame(
        dict(payload), runtime_state=state, browser_session_id="s2"
    )
    assert "repeated_frame" not in out


def test_payload_without_a_frame_id_is_left_alone():
    state = _FakeRuntimeState()
    payload = {"data": "..."}
    assert (
        screenshot_freshness.annotate_repeated_screenshot_frame(
            payload, runtime_state=state, browser_session_id="s1"
        )
        is payload
    )


# --------------------------------------------------------------------------
# evaluate: budget, plan, and the honest compile-failure mapping
# --------------------------------------------------------------------------


def test_budget_defaults_and_clamps():
    assert evaluate_script.resolve_browser_evaluate_budget(None) == 30000
    assert evaluate_script.resolve_browser_evaluate_budget("abc") == 30000
    assert evaluate_script.resolve_browser_evaluate_budget(True) == 30000
    assert evaluate_script.resolve_browser_evaluate_budget(5) == 5
    assert evaluate_script.resolve_browser_evaluate_budget(0) == 1
    assert evaluate_script.resolve_browser_evaluate_budget(-3) == 1
    assert evaluate_script.resolve_browser_evaluate_budget(10**9) == 100000


def test_plan_carries_a_primary_and_a_fallback_script():
    plan = evaluate_script.plan_browser_evaluate("1+1")
    assert plan.budget == 30000
    assert plan.script
    assert plan.fallback_script
    assert plan.script != plan.fallback_script


def test_plan_accepts_an_async_function_source():
    plan = evaluate_script.plan_browser_evaluate("async () => 42")
    assert plan.completion is not None
    assert plan.script


def test_plan_of_empty_source_still_produces_a_script():
    plan = evaluate_script.plan_browser_evaluate(None)
    assert plan.script
    assert plan.budget == 30000


def test_compile_reports_function_and_expression_shapes_differently():
    expression = evaluate_source.compile_browser_evaluate_source("1+1")
    function = evaluate_source.compile_browser_evaluate_source("async () => 42")
    assert expression.runner
    assert function.runner
    assert expression.invoke_function is not function.invoke_function


def test_compile_failure_detection_is_per_runtime_and_exact():
    # A whole-script compile error is reported as Uncaught + SyntaxError, not as a
    # generic failure: treating it as a runtime error would retry a script that can
    # never compile and report the retry as progress.
    assert evaluate_script.is_cdp_evaluate_compile_failure(
        {"text": "Uncaught", "exception": {"className": "SyntaxError"}}
    )
    assert not evaluate_script.is_cdp_evaluate_compile_failure(
        {"text": "Uncaught", "exception": {"className": "TypeError"}}
    )
    assert not evaluate_script.is_cdp_evaluate_compile_failure(None)


def test_runtime_fingerprints_are_deterministic():
    # These signatures feed runtime fingerprinting; a non-deterministic value would
    # make every session look like a different runtime.
    assert evaluate_scanner.scanner_table_signature() == evaluate_scanner.scanner_table_signature()
    assert evaluate_source.evaluate_source_scanner_signature() == evaluate_source.evaluate_source_scanner_signature()
    assert evaluate_script.browser_evaluate_script_signature() == evaluate_script.browser_evaluate_script_signature()
    assert evaluate_scanner.scanner_table_signature()


# --------------------------------------------------------------------------
# text_truncation: an exact budget that says how much it dropped
# --------------------------------------------------------------------------


def test_marker_names_the_count_it_dropped():
    assert text_truncation.format_omitted_chars_marker(1234) == "... 1234 chars omitted ..."
    assert text_truncation.format_omitted_bytes_marker(2048) == "... 2048 bytes omitted ..."
    assert text_truncation.format_omitted_chars_marker(-5) == "... 0 chars omitted ..."


@pytest.mark.parametrize("budget", [17, 20, 30, 40, 80])
def test_middle_budget_is_exact_and_never_exceeded(budget):
    out = text_truncation.truncate_text_middle("a" * 200, max_chars=budget)
    assert len(out) <= budget
    assert "omitted" in out


@pytest.mark.parametrize("budget", [17, 20, 30, 40, 80])
def test_head_budget_is_exact_and_never_exceeded(budget):
    out = text_truncation.truncate_text_head("a" * 200, max_chars=budget)
    assert len(out) <= budget
    assert "omitted" in out


@pytest.mark.parametrize("budget", [30, 40, 80])
def test_a_budget_that_fits_the_count_says_how_much_was_dropped(budget):
    out = text_truncation.truncate_text_middle("a" * 200, max_chars=budget)
    assert "chars omitted" in out


def test_a_budget_too_small_for_the_count_still_says_something_was_omitted():
    # Documented fallback: the counted marker does not fit, so the bare marker is
    # used. It still admits the text was cut, which is the part that matters.
    # Middle truncation keeps both ends, so the marker sits between them.
    out = text_truncation.truncate_text_middle("a" * 200, max_chars=20)
    assert text_truncation.MIN_OMITTED_TEXT_MARKER in out
    assert "chars omitted" not in out
    assert len(out) == 20
    assert out.startswith("a") and out.endswith("a")


def test_text_that_already_fits_is_returned_untouched():
    assert text_truncation.truncate_text_middle("abc", max_chars=10) == "abc"
    assert text_truncation.truncate_text_head("abc", max_chars=10) == "abc"
    assert text_truncation.truncate_text_middle("", max_chars=5) == ""


def test_a_budget_smaller_than_the_marker_returns_a_marker_prefix():
    # Documented fallback: the marker itself does not fit, so its opening is the
    # only honest thing left to say within the budget.
    out = text_truncation.truncate_text_middle("abcdefghij", max_chars=5)
    assert out == text_truncation.MIN_OMITTED_TEXT_MARKER[:5]
    assert len(out) <= 5


def test_marker_detection_round_trips_through_strip():
    truncated = text_truncation.truncate_text_head("y" * 100, max_chars=40)
    assert text_truncation.looks_like_omitted_chars_preview_text(truncated) is True
    assert text_truncation.strip_omitted_chars_preview_marker(truncated) == "y" * 15
    assert text_truncation.looks_like_omitted_chars_preview_text("hello world") is False
    assert text_truncation.looks_like_omitted_chars_preview_text(123) is False


def test_nested_payload_marker_detection_finds_it_anywhere():
    truncated = text_truncation.truncate_text_head("y" * 100, max_chars=40)
    assert text_truncation.contains_omitted_chars_preview_marker({"a": [truncated]}) is True
    assert text_truncation.contains_omitted_chars_preview_marker({"a": ["clean"]}) is False
    assert text_truncation.contains_omitted_chars_preview_marker(None) is False


def test_nested_marker_detection_survives_a_cycle():
    cyclic: dict = {}
    cyclic["self"] = cyclic
    assert text_truncation.contains_omitted_chars_preview_marker(cyclic) is False


@pytest.mark.parametrize("budget", [40, 60, 100])
def test_byte_budget_is_never_exceeded_for_multibyte_text(budget):
    out, used, truncated = text_truncation.truncate_text_middle_by_bytes(
        "가" * 100, max_bytes=budget
    )
    assert truncated is True
    assert used <= budget
    assert used == len(out.encode("utf-8"))
    assert "chars omitted" in out


def test_byte_budget_that_fits_reports_no_truncation():
    out, used, truncated = text_truncation.truncate_text_middle_by_bytes("가나다", max_bytes=100)
    assert out == "가나다"
    assert truncated is False
    assert used == 9


def test_join_keeps_head_and_tail_under_a_byte_budget():
    out, used = text_truncation.join_text_head_tail_by_bytes(
        head="HEAD", tail="TAIL", marker="...", max_bytes=12
    )
    assert used <= 12
    assert out.startswith("HEAD")
    assert out.endswith("TAIL")


def test_head_preview_is_a_preview_not_a_total_cap():
    out = text_truncation.truncate_text_head_preview("y" * 100, visible_chars=10)
    assert out.startswith("y" * 10)
    assert "90 chars omitted" in out
    assert len(out) > 10  # the marker is not counted against visible_chars


# --------------------------------------------------------------------------
# keys: one canonical key and the chord's modifiers, in written order
# --------------------------------------------------------------------------


def test_bare_key_has_no_modifiers():
    assert keys.parse_browser_key("a") == ("a", ())
    assert keys.parse_browser_key("F5") == ("F5", ())
    assert keys.parse_browser_key("Escape") == ("Escape", ())


def test_chord_splits_the_key_from_its_modifiers_in_written_order():
    assert keys.parse_browser_key("Control+a") == ("a", ("Control",))
    assert keys.parse_browser_key("Shift+Enter") == ("Enter", ("Shift",))
    assert keys.parse_browser_key("Control+Shift+z") == ("z", ("Control", "Shift"))
    assert keys.parse_browser_key("Shift+Control+z") == ("z", ("Shift", "Control"))


def test_empty_key_is_rejected_rather_than_silently_accepted():
    with pytest.raises(ValueError):
        keys.parse_browser_key("")
