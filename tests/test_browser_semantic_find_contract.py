"""Read-only semantic find contract, including real isolated Chromium realms.

Run: python -m pytest tests/test_browser_semantic_find_contract.py -q
The Node fixture uses an installed Playwright and launches a new headless browser;
it never attaches to a running browser or user profile.
"""
from __future__ import annotations

import json
import queue
import shutil
import subprocess
import tempfile
import threading
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from browser_contract.contracts.browser import (
    BrowserActionKind,
    BrowserActionRequest,
    BrowserActionTarget,
    BrowserLimitValidationError,
    BrowserPolicyContract,
    BrowserSnapshotRef,
)
from browser_contract.services.browser.frames import browser_frame_path_for_request, with_find_frame_selector
from browser_contract.services.browser.snapshot.dom import (
    build_find_browser_targets_script,
    build_resolve_browser_target_script,
)


@pytest.mark.parametrize("limit", [0, 201, -1, True, "5", 2.5])
def test_find_reuses_browser_result_limit_contract(limit) -> None:
    with pytest.raises(BrowserLimitValidationError):
        build_find_browser_targets_script(target={"role": "button"}, limit=limit)


def test_find_builder_does_not_mutate_target_and_refuses_frame_documents() -> None:
    target = {"role": "button", "exact": True}
    before = json.dumps(target, sort_keys=True)
    script = build_find_browser_targets_script(target=target, limit=200)
    assert json.dumps(target, sort_keys=True) == before
    assert "collectSemanticTargetMatches(target)" in script
    # A frame chain selects the document the script runs in; it is never an in-document filter.
    with pytest.raises(ValueError, match="run find inside that frame"):
        build_find_browser_targets_script(target={**target, "frame_selector": ["#outer", "#inner"]})


@pytest.fixture(scope="module")
def chromium_find_evidence():
    node = shutil.which("node")
    if node is None:
        pytest.skip("Node and installed Playwright Chromium are required")
    playwright = _playwright_module()
    if playwright is None:
        pytest.skip("Node Playwright is not installed (set PLAYWRIGHT_MODULE to its directory)")

    def find(target, limit=20):
        return build_find_browser_targets_script(target=target, limit=limit)

    long_name = "a" * 160
    scripts = {
        "buttons": find({"role": "button"}, limit=2),
        "substring": find({"role": "button", "name": "save"}),
        "exact": find({"role": "button", "name": "  SAVE \n", "exact": True}),
        "text_exact": find({"role": "button", "text": "SAVE", "exact": True}),
        "text_ranked": find({"text": "Save"}),
        "text_resolved": build_resolve_browser_target_script(target={"text": "Save"}, focus=False),
        "nth": find({"role": "button", "nth": 1}, limit=1),
        "nth_outside": find({"role": "button", "nth": 500}),
        "not_found": find({"role": "button", "name": "definitely absent"}),
        "selector": find({"selector": "#save-as", "role": "button", "name": "Save"}),
        "near": find({"role": "button", "name": "Save", "near_text": "Billing section"}),
        "incompatible": find({"selector": "#save-as", "role": "textbox"}),
        "label": find({"role": "textbox", "name": "Contact email", "exact": True}),
        "aria_labelled": find({"role": "textbox", "name": "Account owner", "exact": True}),
        "long_exact": find({"role": "button", "name": long_name, "exact": True}),
        "long_text_exact": find({"role": "button", "text": long_name, "exact": True}),
        "long_default": find({"role": "button", "name": long_name}),
        "invalid_selector": find({"selector": "["}),
        "invalid_nth": find({"role": "button", "nth": -1}),
        "invalid_fraction": find({"role": "button", "nth": 0.5}),
        "invalid_exact": find({"role": "button", "exact": "yes"}),
        "all_buttons": find({"role": "button"}, limit=200),
        "read_only": find({"role": "button", "require_click_actionability": True}),
    }
    # Construct token-target scripts in Python rather than reimplementing the
    # public builder in JavaScript. The placeholder occurs only in target JSON.
    scripts["token_find"] = find({"element_token": "TOKEN_PLACEHOLDER"})
    scripts["token_resolve"] = build_resolve_browser_target_script(
        target={"element_token": "TOKEN_PLACEHOLDER"}, focus=False,
    )
    probe = r"""
const fs = require('fs');
const {chromium} = require(process.argv[2]);
const scripts = JSON.parse(fs.readFileSync(process.argv[3], 'utf8'));
const tokenScript = (source, token) => source.replace('"TOKEN_PLACEHOLDER"', JSON.stringify(token));
(async () => {
  if (!fs.existsSync(chromium.executablePath())) {
    console.log(JSON.stringify({skip: 'Installed Playwright Chromium executable not found'}));
    return;
  }
  const browser = await chromium.launch({headless: true});
  try {
    const result = {};
    const page = await browser.newPage({viewport: {width: 800, height: 600}});
    await page.setContent(`
      <input id="active" value="keep me">
      <section>Billing section
        <button id="save">Save</button><button id="save-as">Save as</button>
      </section>
      <section>Shipping section<button id="shipping">Save</button></section>
      <button id="hidden" style="display:none">Save</button>
      <label for="email">Contact email</label><input id="email">
      <span id="label-owner">Account owner</span><input id="owner" aria-labelledby="label-owner">
      <div style="height:1800px"></div><button id="offscreen">Distant</button>
      <button id="disabled" disabled>Disabled</button>
    `);
    for (const key of ['buttons','substring','exact','text_exact','text_ranked','text_resolved',
      'nth','nth_outside','not_found','selector','near','incompatible','label','aria_labelled',
      'invalid_selector','invalid_nth','invalid_fraction','invalid_exact']) {
      result[key] = await page.evaluate(scripts[key]);
    }
    result.repeated = await page.evaluate(scripts.buttons);
    const token = result.buttons.items[0].element_token;
    result.token_find = await page.evaluate(tokenScript(scripts.token_find, token));
    result.token_resolve = await page.evaluate(tokenScript(scripts.token_resolve, token));
    await page.evaluate(() => {
      document.querySelector('#active').focus();
      document.querySelector('#active').setSelectionRange(2, 4);
      window.scrollTo(0, 100);
      window.findEvents = [];
      window.findMutations = 0;
      for (const name of ['focus','blur','click','input','change']) {
        document.addEventListener(name, event => window.findEvents.push(event.type), true);
      }
      new MutationObserver(records => { window.findMutations += records.length; })
        .observe(document, {subtree: true, attributes: true, childList: true, characterData: true});
      for (const name of ['focus','click','scrollIntoView']) {
        HTMLElement.prototype[name] = () => { throw new Error('find invoked ' + name); };
      }
      window.scrollTo = window.scrollBy = () => { throw new Error('find invoked scroll'); };
    });
    const state = () => ({
      active: document.activeElement.id, value: document.activeElement.value,
      selection: [document.activeElement.selectionStart, document.activeElement.selectionEnd],
      scroll: [scrollX, scrollY], markup: document.documentElement.outerHTML,
      events: window.findEvents, mutations: window.findMutations,
    });
    result.before = await page.evaluate(state);
    result.read_only = await page.evaluate(scripts.read_only);
    result.after = await page.evaluate(state);
    await page.evaluate(() => {
      const old = document.querySelector('#save');
      old.replaceWith(old.cloneNode(true));
    });
    result.stale_find = await page.evaluate(tokenScript(scripts.token_find, token));
    result.stale_resolve = await page.evaluate(tokenScript(scripts.token_resolve, token));
    result.replacement = await page.evaluate(scripts.buttons);
    await page.close();

    const exactPage = await browser.newPage();
    await exactPage.setContent('<button id="long-exact">' + 'a'.repeat(160) + '</button>' +
      '<button id="long-prefix">' + 'a'.repeat(160) + ' tail</button>');
    for (const key of ['long_exact', 'long_text_exact', 'long_default']) {
      result[key] = await exactPage.evaluate(scripts[key]);
    }
    await exactPage.setContent(Array.from({length: 205}, (_, i) => `<button id="b-${i}">Item ${i}</button>`).join(''));
    result.bounded = await exactPage.evaluate(scripts.all_buttons);
    await exactPage.close();

    console.log(JSON.stringify(result));
  } finally {
    await browser.close();
  }
})().catch(error => { console.error(error.stack); process.exitCode = 1; });
"""
    # Do not leave generated JS, profiles or probe payloads in tracked source.
    with tempfile.TemporaryDirectory(prefix="bc-semantic-find-") as temporary:
        runner = Path(temporary) / "find-contract.cjs"
        payload = Path(temporary) / "scripts.json"
        runner.write_text(probe, encoding="utf-8")
        payload.write_text(json.dumps(scripts, ensure_ascii=False), encoding="utf-8")
        checked = subprocess.run(
            [node, str(runner), str(playwright), str(payload)],
            capture_output=True, text=True, encoding="utf-8", timeout=90, check=False,
        )
    assert checked.returncode == 0, checked.stderr
    evidence = json.loads(checked.stdout)
    if evidence.get("skip"):
        pytest.skip(evidence["skip"])
    return evidence


def _playwright_module():
    """Locate a Playwright install without assuming any particular project layout.

    Set ``PLAYWRIGHT_MODULE`` to the directory containing ``index.js``. Otherwise
    the usual ``node_modules`` locations relative to the test tree are tried. When
    none is present the browser-backed tests skip rather than fail: they need a
    real engine, and this package does not ship one.
    """
    import os

    candidates = []
    override = os.environ.get("PLAYWRIGHT_MODULE")
    if override:
        candidates.append(Path(override))
    here = Path(__file__).resolve()
    for parent in here.parents:
        candidates.append(parent / "node_modules" / "playwright")
    for candidate in candidates:
        if (candidate / "index.js").is_file():
            return candidate
    return None


def _selectors(payload):
    return [item.get("selector") for item in payload["items"]]


def test_find_reuses_semantic_filters_and_name_sources(chromium_find_evidence) -> None:
    evidence = chromium_find_evidence
    assert _selectors(evidence["substring"]) == ["#save", "#shipping", "#save-as"]
    assert _selectors(evidence["exact"]) == ["#save", "#shipping"]
    assert _selectors(evidence["text_exact"]) == ["#save", "#shipping"]
    assert _selectors(evidence["selector"]) == ["#save-as"]
    assert _selectors(evidence["near"]) == ["#save", "#save-as"]
    assert _selectors(evidence["label"]) == ["#email"]
    assert _selectors(evidence["aria_labelled"]) == ["#owner"]
    assert evidence["incompatible"]["match_count"] == 0
    ranked = evidence["text_ranked"]["items"][0]
    assert ranked["element_token"] == evidence["text_resolved"]["element_token"]


def test_find_exact_matching_is_not_prefix_truncation(chromium_find_evidence) -> None:
    evidence = chromium_find_evidence
    assert _selectors(evidence["long_exact"]) == ["#long-exact"]
    assert _selectors(evidence["long_text_exact"]) == ["#long-exact"]
    assert evidence["long_default"]["match_count"] == 2  # Legacy substring semantics retained.
    assert len(evidence["long_exact"]["items"][0]["name"]) == 141  # Output stays compact.


def test_find_counts_nth_empty_and_limit_are_unambiguous(chromium_find_evidence) -> None:
    evidence = chromium_find_evidence
    found = evidence["buttons"]
    assert found["ok"] is True
    assert found["match_count"] == 5  # Hidden button excluded; offscreen/disabled descriptors retained.
    assert found["returned_count"] == found["limit"] == 2
    assert found["truncated"] is True
    assert [item["nth"] for item in found["items"]] == [0, 1]
    assert evidence["nth"]["match_count"] == 5
    assert _selectors(evidence["nth"]) == ["#save-as"]
    assert evidence["nth"]["items"][0]["nth"] == 1
    assert evidence["nth"]["truncated"] is False
    assert evidence["nth_outside"]["match_count"] == 5
    assert evidence["nth_outside"]["items"] == []
    empty = evidence["not_found"]
    assert empty["ok"] is True and empty["items"] == [] and empty["match_count"] == 0
    assert evidence["bounded"]["match_count"] == 205
    assert evidence["bounded"]["returned_count"] == 200
    assert evidence["bounded"]["truncated"] is True


def test_find_tokens_resolve_exact_identity_and_reject_replacement(chromium_find_evidence) -> None:
    evidence = chromium_find_evidence
    first = evidence["buttons"]["items"][0]
    assert first["element_token"] == evidence["repeated"]["items"][0]["element_token"]
    assert first["element_token"] == evidence["token_find"]["items"][0]["element_token"]
    assert first["element_token"] == evidence["token_resolve"]["element_token"]
    assert first["target"]["element_token"] == first["element_token"]
    assert "raw_value" not in first and "src" not in first and "href" not in first
    for key in ["stale_find", "stale_resolve"]:
        assert evidence[key]["ok"] is False
        assert evidence[key]["error_code"] == "browser_snapshot_ref_stale"
    assert evidence["replacement"]["items"][0]["element_token"] != first["element_token"]


def test_find_never_focuses_scrolls_clicks_or_mutates_dom(chromium_find_evidence) -> None:
    evidence = chromium_find_evidence
    assert evidence["before"] == evidence["after"]
    assert evidence["after"]["events"] == []
    assert evidence["after"]["mutations"] == 0
    assert evidence["read_only"]["side_effect_started"] is False
    disabled = next(item for item in evidence["read_only"]["items"] if item["selector"] == "#disabled")
    assert disabled["disabled"] is True


@pytest.mark.parametrize("key,reason", [
    ("invalid_selector", "invalid_selector"),
    ("invalid_nth", "invalid_nth"),
    ("invalid_fraction", "invalid_nth"),
    ("invalid_exact", "invalid_exact"),
])
def test_find_invalid_targets_never_fall_back(chromium_find_evidence, key, reason) -> None:
    result = chromium_find_evidence[key]
    assert result["ok"] is False
    assert result["reason"] == reason
    assert result["items"] == []
    assert result["match_count"] == 0
    assert result["side_effect_started"] is False


# ------------------------------------------------------------------ find, without a runtime
#
# These assertions previously drove a specific browser adapter. The adapter is the
# transport, not the contract, so the parts of that knowledge which are genuinely
# pure are asserted here directly. The parts that were only ever about one adapter
# — how it validates a malformed transport response, which settle and keyboard
# preambles it skips — are not contract facts and are not asserted here at all.


def test_a_hydrated_ref_targets_the_captured_token_not_a_whole_page_name_search() -> None:
    """A ref resolves to the exact captured element, not to a re-run text search.

    Re-searching by name would silently retarget the action when the page changed
    between snapshot and click, which is precisely the race a token exists to close.
    """

    script = build_find_browser_targets_script(
        target={"role": "button", "name": "Save", "nth": 0, "selector": "#save", "element_token": "captured-node"},
        limit=3,
    )

    assert "captured-node" in script


def test_a_token_target_does_not_require_a_name_or_selector() -> None:
    """The token alone identifies the element; the filters are optional context."""

    script = build_find_browser_targets_script(target={"element_token": "captured-node"}, limit=3)

    assert "captured-node" in script


def test_find_refuses_to_search_a_frame_document_from_the_top_page() -> None:
    """A frame-scoped find must run inside that frame, so it is refused here.

    Running the top-page script and hoping it reaches into the frame is how a
    "found" element ends up being a different element in a different document.
    """

    with pytest.raises(ValueError, match="frame_selector selects the frame document"):
        build_find_browser_targets_script(target={"role": "button", "frame_selector": ["#outer", "#inner"]})


@pytest.mark.parametrize("empty", ["", []])
def test_an_empty_frame_selector_is_not_a_frame_request(empty) -> None:
    """``""`` and ``[]`` mean "no frame", so they must not trigger the refusal."""

    script = build_find_browser_targets_script(target={"role": "button", "frame_selector": empty}, limit=3)

    assert isinstance(script, str) and script


def test_find_does_not_mutate_the_caller_target() -> None:
    target = {"role": "button", "name": "Save", "nth": 1}
    snapshot = dict(target)

    build_find_browser_targets_script(target=target, limit=5)

    assert target == snapshot


def test_find_items_carry_the_frame_they_were_found_in() -> None:
    """Every item inherits the searched frame so its later action stays in that frame."""

    result = with_find_frame_selector(
        {
            "ok": True,
            "items": [{"element_token": "t", "target": {"element_token": "t"}}],
            "frame_selector": [],
        },
        ["#outer", "#inner"],
    )

    assert result["frame_selector"] == ["#outer", "#inner"]
    assert result["items"][0]["target"]["frame_selector"] == ["#outer", "#inner"]
    assert BrowserActionTarget.from_payload(result["items"][0]["target"]).frame_selector == ("#outer", "#inner")


def test_a_frame_find_item_keeps_its_frame_through_a_runtime_round_trip() -> None:
    """The frame survives serialization, so a later click cannot lose it."""

    framed_target = {"element_token": "frame-token", "selector": "#frame-save", "frame_selector": ["#outer", "#inner"]}
    target = BrowserActionTarget.from_payload(framed_target)
    assert target.frame_selector == ("#outer", "#inner")

    request = BrowserActionRequest(kind=BrowserActionKind.CLICK, target=target)
    click = BrowserActionRequest.from_runtime_payload(request.to_runtime_payload())

    assert [hop.selector for hop in browser_frame_path_for_request(click)] == ["#outer", "#inner"]


def test_a_find_result_that_is_not_a_mapping_passes_through_untouched() -> None:
    """``with_find_frame_selector`` annotates a result; it does not invent one."""

    assert with_find_frame_selector(None, ["#f"]) is None
    assert with_find_frame_selector("not-a-result", ["#f"]) == "not-a-result"


def test_find_tokens_survive_the_runtime_payload_round_trip(chromium_find_evidence) -> None:
    """A find item's token and frame survive serialization for both FIND and CLICK.

    Only the public request contract is exercised: the token must still identify the
    same element after a round trip, because the action that follows a find is built
    from that serialized form.
    """
    item = chromium_find_evidence["buttons"]["items"][0]

    for kind in [BrowserActionKind.FIND, BrowserActionKind.CLICK]:
        request = BrowserActionRequest(kind=kind, target=BrowserActionTarget.from_payload(item["target"]))
        reconstructed = BrowserActionRequest.from_runtime_payload(request.to_runtime_payload())
        assert reconstructed.target.element_token == item["element_token"]


@pytest.fixture(scope="module")
def owned_find_transport():
    """Bounded JSON-line bridge to one newly launched headless Chromium.

    Python adapter-produced JS runs unchanged in a persistent real document.
    This is not a connection to an application browser or a user-owned tab.
    """
    node = shutil.which("node")
    playwright = _playwright_module()
    if node is None or playwright is None:
        pytest.skip("Node and installed Playwright Chromium are required (set PLAYWRIGHT_MODULE)")
    source = r"""
const {chromium} = require(process.argv[2]);
const fs = require('fs');
const readline = require('readline');
(async () => {
  if (!fs.existsSync(chromium.executablePath())) {
    console.log(JSON.stringify({skip: 'Playwright Chromium executable not installed'})); return;
  }
  const browser = await chromium.launch({headless: true});
  try {
    const page = await browser.newPage({viewport: {width: 800, height: 600}});
    await page.route('**/*', route => route.fulfill({contentType: 'text/html', body: `
      <title>Owned FIND fixture</title><input id="keep" value="untouched">
      <button id="save">Save</button><button id="save-as">Save as</button>
      <iframe id="child" srcdoc="<button id='inside'>Inner</button>"></iframe>`}));
    console.log(JSON.stringify({ready: true}));
    for await (const line of readline.createInterface({input: process.stdin})) {
      try {
        const request = JSON.parse(line);
        let value;
        if (request.op === 'close') { console.log(JSON.stringify({value: true})); break; }
        if (request.op === 'reset') {
          await page.goto('http://owned-find.fixture.test/');
          await page.evaluate(() => {
            window.contractClicks = [];
            document.addEventListener('click', event => window.contractClicks.push(event.target.id), true);
            document.querySelector('#keep').focus();
          });
          value = true;
        } else if (request.op === 'evaluate') {
          value = await page.evaluate(request.script);
        } else if (request.op === 'click') {
          const before = await page.evaluate(() => window.contractClicks.length);
          await page.mouse.click(request.x, request.y);
          const events = await page.evaluate(() => window.contractClicks);
          const observed = events.length === before + 1;
          value = {success: observed, ok: observed,
            dispatch_verification: {verified: observed, target_matched: observed && events.at(-1) === request.expected}};
        } else if (request.op === 'insert_text') {
          await page.keyboard.insertText(request.text); value = {success:true};
        } else if (request.op === 'key') {
          await page.keyboard.press(request.key); value = {success:true};
        } else if (request.op === 'move') {
          await page.mouse.move(request.x, request.y);
          value = {success: true};
        } else { throw new Error('Unsupported fixture operation: ' + request.op); }
        console.log(JSON.stringify({value}));
      } catch (error) { console.log(JSON.stringify({error: error.stack})); }
    }
  } finally { await browser.close(); }
})().catch(error => { console.error(error.stack); process.exitCode = 1; });
"""
    with tempfile.TemporaryDirectory(prefix="bc-find-adapter-") as temporary:
        runner = Path(temporary) / "transport.cjs"
        runner.write_text(source, encoding="utf-8")
        with (Path(temporary) / "stderr.log").open("w+", encoding="utf-8") as stderr:
            process = subprocess.Popen(
                [node, str(runner), str(playwright)], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                stderr=stderr, text=True, encoding="utf-8", bufsize=1,
            )
            output = queue.Queue()

            def read_output():
                for line in process.stdout:
                    output.put(line)
                output.put(None)

            reader = threading.Thread(target=read_output, daemon=True)
            reader.start()

            def receive():
                try:
                    line = output.get(timeout=20)
                except queue.Empty:
                    pytest.fail("Owned Chromium transport exceeded 20-second response bound")
                assert line is not None, "Owned Chromium transport exited before replying"
                result = json.loads(line)
                assert not result.get("error"), result.get("error")
                return result

            calls = []

            def rpc(op, **params):
                assert len(calls) < 200, "Owned fixture exceeded bounded transport budget"
                calls.append({"op": op, **params})
                process.stdin.write(json.dumps({"op": op, **params}) + "\n")
                process.stdin.flush()
                return receive().get("value")

            try:
                ready = receive()
                if ready.get("skip"):
                    pytest.skip(ready["skip"])
                assert ready == {"ready": True}
                yield SimpleNamespace(rpc=rpc, calls=calls)
            finally:
                if process.poll() is None:
                    process.stdin.close()  # EOF closes only our browser in the JS finally block.
                    try:
                        process.wait(timeout=10)
                    except subprocess.TimeoutExpired:
                        process.kill()
                        process.wait(timeout=5)
                reader.join(timeout=2)
                process.stdout.close()
                stderr.seek(0)
                diagnostics = stderr.read()
                assert process.returncode == 0, diagnostics


@pytest.mark.asyncio
@pytest.mark.parametrize("runtime", ["browser_use", "visible"])
async def test_find_adapter_real_chromium_token_to_click_and_no_requery(runtime, owned_find_transport) -> None:
    transport = owned_find_transport
    transport.rpc("reset")
    adapter, session = _find_adapter(runtime, lambda script: transport.rpc("evaluate", script=script))
    session.state = {"connected": True, "current_url": "http://owned-find.fixture.test/",
                     "current_title": "Owned FIND fixture", "current_target_id": "owned-tab"}
    scripts = []
    input_calls = []

    def evaluate(script):
        scripts.append(script)
        return transport.rpc("evaluate", script=script)

    if runtime == "browser_use":
        # Exercise real execute_action/_execute_runtime_expression with the
        # established session command seam; do not mock target resolution.
        session.browser_session.is_cdp_connected = True
        session.browser_session.get_browser_state_summary = AsyncMock(return_value=SimpleNamespace(
            url=session.state["current_url"], title=session.state["current_title"],
        ))

        async def command(name, params):
            if name == "eval":
                return {"result": evaluate(params["js"])}
            assert name == "click", name
            input_calls.append(params)
            return transport.rpc("click", x=params["args"][0], y=params["args"][1], expected="save")

        session.execute_browser_use_command = AsyncMock(side_effect=command)
    else:
        async def command(name, params):
            if name == "execute":
                return {"success": True, "result": evaluate(params["script"])}
            if name == "get_state":
                return {"success": True, "url": session.state["current_url"], "title": session.state["current_title"],
                        "target_id": "owned-tab", "width": 800, "height": 600}
            if name == "mousemove":  # The click aim brings the pointer first (services/browser/pointer_aim.py).
                return transport.rpc("move", x=params["x"], y=params["y"])
            assert name == "click", name
            input_calls.append(params)
            return transport.rpc("click", x=params["x"], y=params["y"], expected="save")

        session.handle_action = AsyncMock(side_effect=command)

    policy = BrowserPolicyContract()
    query = BrowserActionRequest(kind=BrowserActionKind.FIND,
                                 target=BrowserActionTarget(role="button", name="Save", exact=True))
    query = BrowserActionRequest.from_runtime_payload(query.to_runtime_payload())
    found = await adapter.execute_action(session, query, policy)
    assert found.success is True and found.payload["match_count"] == 1
    assert len(scripts) == 1 and len(_transport_calls(runtime, session)) == 1  # Default FIND has no probes.
    assert input_calls == []
    assert transport.rpc("evaluate", script="document.activeElement.id") == "keep"
    item = found.payload["items"][0]
    target = BrowserActionTarget.from_payload(item["target"])
    assert target.element_token == item["element_token"] and target.selector == "#save"

    token_request = BrowserActionRequest(kind=BrowserActionKind.FIND, target=target)
    token_result = await adapter.execute_action(session, token_request, policy)
    assert token_result.success is True
    assert token_result.payload["items"][0]["element_token"] == target.element_token
    click = BrowserActionRequest.from_runtime_payload(
        BrowserActionRequest(kind=BrowserActionKind.CLICK, target=target).to_runtime_payload()
    )
    clicked = await adapter.execute_action(session, click, policy)
    assert clicked.success is True, clicked.to_dict()
    assert len(input_calls) == 1
    assert transport.rpc("evaluate", script="window.contractClicks") == ["save"]

    # Replace the exact node with an identical selector/name. Counterfactual
    # fresh discovery still succeeds, but the old token must never requery it.
    transport.rpc("evaluate", script="document.querySelector('#save').replaceWith(document.querySelector('#save').cloneNode(true))")
    scripts.clear()
    stale_find = await adapter.execute_action(session, token_request, policy)
    assert stale_find.success is False and stale_find.payload["error_code"] == "browser_snapshot_ref_stale"
    assert len(scripts) == 1 and target.element_token in scripts[0]
    scripts.clear()
    stale_click = await adapter.execute_action(session, click, policy)
    assert stale_click.success is False and stale_click.payload["error_code"] == "browser_snapshot_ref_stale"
    resolutions = [script for script in scripts if "return resolveSemanticTarget(" in script]
    assert len(resolutions) == 1 and target.element_token in resolutions[0]
    assert len(input_calls) == 1
    assert transport.rpc("evaluate", script="window.contractClicks") == ["save"]
    fresh = await adapter.execute_action(session, query, policy)
    assert fresh.success is True and fresh.payload["match_count"] == 1
    assert fresh.payload["items"][0]["element_token"] != target.element_token
