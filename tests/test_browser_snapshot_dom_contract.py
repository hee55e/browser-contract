from __future__ import annotations

import shutil
import subprocess
import json

import pytest

from browser_contract.services.browser.snapshot import (
    build_browser_dom_extract_script,
    build_browser_viewport_metrics_script,
    build_dispatch_browser_target_script,
    build_electron_dom_readiness_script,
    build_electron_dom_snapshot_script,
    build_resolve_browser_target_script,
    build_resolve_ref_target_script,
)


def _playwright_module():
    """Locate a Playwright install without assuming any particular project layout.

    Set ``PLAYWRIGHT_MODULE`` to the directory containing ``index.js``. Otherwise the
    usual ``node_modules`` locations relative to the test tree are tried. When none is
    present the browser-backed tests skip rather than fail: they need a real engine,
    and this package does not ship one.
    """
    import os
    from pathlib import Path

    candidates = []
    override = os.environ.get("PLAYWRIGHT_MODULE")
    if override:
        candidates.append(Path(override))
    for parent in Path(__file__).resolve().parents:
        candidates.append(parent / "node_modules" / "playwright")
    for candidate in candidates:
        if (candidate / "index.js").is_file():
            return candidate
    return None


def _normalize_visible_text_section(script: str) -> str:
    start = script.index("function normalizeVisibleText(raw)")
    end = script.index("function directTextOf", start)
    return script[start:end]


def _bounded_text_section(script: str) -> str:
    start = script.index("function textBounds(value, maxChars)")
    end = script.index("function boundedTextItem", start)
    return script[start:end]


def test_electron_dom_snapshot_script_uses_semantic_depth_contract() -> None:
    script = build_electron_dom_snapshot_script(max_depth=6)

    assert "maxDomDepth" in script
    assert "childSemanticDepth" in script
    assert "const childSemanticDepth = semanticDepth + (shouldInclude ? 1 : 0);" in script
    assert "directTextOf" in script


def test_browser_dom_generated_scripts_parse_for_minimal_snapshot_extract_and_fill(tmp_path) -> None:
    """Guard the shared DOM helper used by snapshot/extract/fill target resolution."""

    scripts = {
        "snapshot.js": build_electron_dom_snapshot_script(max_depth=6),
        "extract_visible_text.js": build_browser_dom_extract_script(kind="visible_text", limit=4),
        "extract_text.js": build_browser_dom_extract_script(kind="text", limit=4),
        "resolve_fill_target.js": build_resolve_browser_target_script(
            target={"role": "textbox", "name": "Email"},
            focus=True,
        ),
        "dispatch_click_target.js": build_dispatch_browser_target_script(
            target={"role": "button", "name": "Generate"},
            action="click",
        ),
    }
    for script in scripts.values():
        assert "el.disabled ?? false ||" not in script
        assert "Boolean((el.disabled ?? false) ||" in script
    resolve_script = scripts["resolve_fill_target.js"]
    assert "function stabilizeTargetViewportPosition" in resolve_script
    assert "preventScroll: true" in resolve_script
    assert "window.scrollTo({ left: nextLeft, top: nextTop" in resolve_script
    assert "function clickPointOfRect" in resolve_script
    assert "viewportWidth <= 1 || viewportHeight <= 1" in resolve_script
    assert "visibleRight > visibleLeft && visibleBottom > visibleTop" in resolve_script
    assert "x: clickPoint.x" in resolve_script
    assert "left: Math.round(rect.left)" in resolve_script

    node = shutil.which("node")
    if node is None:
        pytest.skip("node is required for generated browser JavaScript syntax check")
    for filename, script in scripts.items():
        path = tmp_path / filename
        path.write_text(script, encoding="utf-8")
        checked = subprocess.run([node, "--check", str(path)], capture_output=True, text=True, check=False)
        assert checked.returncode == 0, checked.stderr


def test_electron_dom_readiness_and_viewport_scripts_include_active_element_probe_helper() -> None:
    readiness_script = build_electron_dom_readiness_script()
    viewport_script = build_browser_viewport_metrics_script()

    for script in (readiness_script, viewport_script):
        assert "function activeElementPayload()" in script
        assert "const active = activeElementPayload();" in script
        assert "activeElementValue" in script
        assert "selectionStart" in script

    assert "interactiveCount" in readiness_script
    assert "documentReadyState" in readiness_script
    assert "textSample" in readiness_script
    assert "ready:" in readiness_script
    assert "documentReadyState" in viewport_script
    assert "isLoading:" in viewport_script
    assert "ready:" in viewport_script


def test_browser_dom_helper_normalize_visible_text_keeps_escaped_newline_literals() -> None:
    snapshot_script = build_electron_dom_snapshot_script(max_depth=6)
    extract_script = build_browser_dom_extract_script(kind="visible_text", limit=4)
    resolve_script = build_resolve_browser_target_script(target={"role": "button", "name": "Generate"})

    for script in (snapshot_script, extract_script, resolve_script):
        section = _normalize_visible_text_section(script)
        assert ".replace(/\\n\\n?/g, '\\n')" in section
        assert ".split('\\n')" in section
        assert "return lines.join('\\n');" in section


def test_resolve_target_script_keeps_center_when_viewport_metrics_are_unavailable(tmp_path) -> None:
    node = shutil.which("node")
    if node is None:
        pytest.skip("node is required for generated browser JavaScript execution check")

    resolve_script = build_resolve_browser_target_script(
        target={"role": "button", "name": "Viewport Zero"},
        focus=False,
    )
    probe = tmp_path / "viewport_zero_click_point_probe.js"
    probe.write_text(
        """
global.Element = class Element {};
global.HTMLInputElement = class HTMLInputElement extends Element {};
global.HTMLTextAreaElement = class HTMLTextAreaElement extends Element {};
global.HTMLSelectElement = class HTMLSelectElement extends Element {};
global.HTMLImageElement = class HTMLImageElement extends Element {};
global.HTMLVideoElement = class HTMLVideoElement extends Element {};
global.Node = { TEXT_NODE: 3 };
global.window = { innerWidth: 0, innerHeight: 0, scrollX: 0, scrollY: 0, location: { href: 'https://example.test/' }, getComputedStyle: () => ({ display: 'block', visibility: 'visible' }) };
global.document = {
  documentElement: { clientWidth: 0, clientHeight: 0 },
  body: null,
  getElementById: () => null,
};
class Button extends Element {
  constructor() {
    super();
    this.tagName = 'BUTTON';
    this.children = [];
    this.childNodes = [{ nodeType: 3, textContent: 'Viewport Zero' }];
    this.parentElement = null;
    this.innerText = 'Viewport Zero';
    this.textContent = 'Viewport Zero';
    this.isContentEditable = false;
  }
  getBoundingClientRect() { return { left: 37, top: 269, right: 82, bottom: 305, width: 45, height: 36 }; }
  getClientRects() { return [this.getBoundingClientRect()]; }
  getAttribute() { return null; }
  hasAttribute() { return false; }
  matches() { return false; }
  querySelector() { return null; }
  contains(node) { return node === this; }
}
const button = new Button();
global.document.body = button;
"""
        + f"\nconst result = {resolve_script};\n"
        + "console.log(JSON.stringify(result));\n",
        encoding="utf-8",
    )

    checked = subprocess.run([node, str(probe)], capture_output=True, text=True, check=False)
    assert checked.returncode == 0, checked.stderr
    payload = json.loads(checked.stdout)
    assert payload["ok"] is True
    assert payload["x"] == 60
    assert payload["y"] == 287
    assert payload["left"] == 37
    assert payload["top"] == 269



def test_resolve_target_script_reports_click_safe_point_separately_from_bounds(tmp_path) -> None:
    node = shutil.which("node")
    if node is None:
        pytest.skip("node is required for generated browser JavaScript execution check")

    resolve_script = build_resolve_browser_target_script(
        target={"role": "button", "name": "Edge Final"},
        focus=False,
    )
    probe = tmp_path / "edge_click_point_probe.js"
    probe.write_text(
        """
global.Element = class Element {};
global.HTMLInputElement = class HTMLInputElement extends Element {};
global.HTMLTextAreaElement = class HTMLTextAreaElement extends Element {};
global.HTMLSelectElement = class HTMLSelectElement extends Element {};
global.HTMLImageElement = class HTMLImageElement extends Element {};
global.HTMLVideoElement = class HTMLVideoElement extends Element {};
global.Node = { TEXT_NODE: 3 };
global.window = { innerWidth: 100, innerHeight: 80, scrollX: 0, scrollY: 0, location: { href: 'https://example.test/' }, getComputedStyle: () => ({ display: 'block', visibility: 'visible' }) };
global.document = {
  documentElement: { clientWidth: 100, clientHeight: 80 },
  body: null,
  getElementById: () => null,
};
class Button extends Element {
  constructor() {
    super();
    this.tagName = 'BUTTON';
    this.children = [];
    this.childNodes = [{ nodeType: 3, textContent: 'Edge Final' }];
    this.parentElement = null;
    this.innerText = 'Edge Final';
    this.textContent = 'Edge Final';
    this.isContentEditable = false;
  }
  getBoundingClientRect() { return { left: -60, top: 10, right: 40, bottom: 50, width: 100, height: 40 }; }
  getClientRects() { return [this.getBoundingClientRect()]; }
  getAttribute() { return null; }
  hasAttribute() { return false; }
  matches() { return false; }
  querySelector() { return null; }
  contains(node) { return node === this; }
}
const button = new Button();
global.document.body = button;
"""
        + f"\nconst result = {resolve_script};\n"
        + "console.log(JSON.stringify(result));\n",
        encoding="utf-8",
    )

    checked = subprocess.run([node, str(probe)], capture_output=True, text=True, check=False)
    assert checked.returncode == 0, checked.stderr
    payload = json.loads(checked.stdout)
    assert payload["ok"] is True
    assert payload["x"] == 20
    assert payload["y"] == 30
    assert payload["left"] == -60
    assert payload["right"] == 40
    assert payload["width"] == 100


def test_electron_snapshot_nodes_preserve_click_point_separately_from_bounds(tmp_path) -> None:
    node = shutil.which("node")
    if node is None:
        pytest.skip("node is required for generated browser JavaScript execution check")

    snapshot_script = build_electron_dom_snapshot_script(max_depth=2, interactive_only=True, compact=False)
    probe = tmp_path / "snapshot_click_point_probe.js"
    probe.write_text(
        """
global.Element = class Element {};
global.HTMLInputElement = class HTMLInputElement extends Element {};
global.HTMLTextAreaElement = class HTMLTextAreaElement extends Element {};
global.HTMLSelectElement = class HTMLSelectElement extends Element {};
global.HTMLImageElement = class HTMLImageElement extends Element {};
global.HTMLVideoElement = class HTMLVideoElement extends Element {};
global.Node = { TEXT_NODE: 3 };
global.window = { innerWidth: 100, innerHeight: 80, scrollX: 0, scrollY: 0, location: { href: 'https://example.test/' }, getComputedStyle: () => ({ display: 'block', visibility: 'visible' }) };
class Button extends Element {
  constructor() {
    super();
    this.tagName = 'BUTTON';
    this.children = [];
    this.childNodes = [{ nodeType: 3, textContent: 'Edge Final' }];
    this.parentElement = null;
    this.innerText = 'Edge Final';
    this.textContent = 'Edge Final';
    this.isContentEditable = false;
  }
  getBoundingClientRect() { return { left: -60, top: 10, right: 40, bottom: 50, width: 100, height: 40 }; }
  getClientRects() { return [this.getBoundingClientRect()]; }
  getAttribute() { return null; }
  hasAttribute() { return false; }
  matches() { return false; }
  querySelector() { return null; }
  contains(node) { return node === this; }
}
const button = new Button();
global.document = {
  documentElement: { clientWidth: 100, clientHeight: 80 },
  body: button,
  getElementById: () => null,
};
"""
        + f"\nconst result = {snapshot_script};\n"
        + "console.log(JSON.stringify(result.nodes[0]));\n",
        encoding="utf-8",
    )

    checked = subprocess.run([node, str(probe)], capture_output=True, text=True, check=False)
    assert checked.returncode == 0, checked.stderr
    payload = json.loads(checked.stdout)
    assert payload["x"] == 20
    assert payload["y"] == 30
    assert payload["left"] == -60
    assert payload["right"] == 40
    assert payload["width"] == 100



def test_browser_dom_extract_bounded_text_reports_actual_omitted_count_contract(tmp_path) -> None:
    node = shutil.which("node")
    if node is None:
        pytest.skip("node is required for generated browser JavaScript execution check")

    extract_script = build_browser_dom_extract_script(kind="visible_text", limit=4, max_chars=40)
    helper = _bounded_text_section(extract_script)
    probe = tmp_path / "bounded_text_probe.js"
    probe.write_text(
        helper
        + r"""
const input = 'HEAD' + 'A'.repeat(96) + 'TAIL';
const bounds = textBounds(input, 40);
const output = boundedText(input, 40);
const match = output.match(/\.\.\. (\d+) chars omitted \.\.\./);
const markerStart = output.indexOf('\n... ');
const markerEnd = output.indexOf(' ...\n', markerStart) + ' ...\n'.length;
const head = markerStart >= 0 ? output.slice(0, markerStart) : output;
const tail = markerEnd >= 0 ? output.slice(markerEnd) : '';
const actual = input.length - head.length - tail.length;
console.log(JSON.stringify({
  output,
  outputLength: output.length,
  reported: match ? Number(match[1]) : null,
  actual,
  head,
  tail,
  bounds
}));
""",
        encoding="utf-8",
    )

    checked = subprocess.run([node, str(probe)], capture_output=True, text=True, check=False)
    assert checked.returncode == 0, checked.stderr
    payload = json.loads(checked.stdout)
    assert payload["outputLength"] <= 40
    assert payload["reported"] == payload["actual"]
    assert payload["bounds"]["truncated"] is True
    assert payload["bounds"]["total_chars"] == 104
    assert payload["bounds"]["returned_chars"] == payload["outputLength"]
    assert payload["bounds"]["omitted_chars"] == payload["actual"]
    assert payload["head"].startswith("HEAD")
    assert payload["tail"].endswith("TAIL")
    assert "[truncated" not in payload["output"].lower()


def test_browser_dom_visible_text_content_counts_are_not_item_preview_counts(tmp_path) -> None:
    node = shutil.which("node")
    if node is None:
        pytest.skip("node is required for generated browser JavaScript execution check")

    extract_script = build_browser_dom_extract_script(kind="visible_text", limit=2, max_chars=1000)
    probe = tmp_path / "visible_text_counts_probe.js"
    probe.write_text(
        r"""
class Element {}
class Body extends Element {
  constructor() {
    super();
    this.innerText = 'line1\nline2\nline3\nline4';
    this.textContent = this.innerText;
    this.children = [];
    this.childNodes = [];
    this.parentElement = null;
    this.tagName = 'BODY';
  }
  getBoundingClientRect() { return { left: 0, top: 0, right: 100, bottom: 100, width: 100, height: 100 }; }
  getClientRects() { return [this.getBoundingClientRect()]; }
  getAttribute() { return null; }
  hasAttribute() { return false; }
  querySelector() { return null; }
}
const body = new Body();
global.Element = Element;
global.Node = { TEXT_NODE: 3 };
global.window = { getComputedStyle: () => ({ display: 'block', visibility: 'visible' }), innerWidth: 800, innerHeight: 600 };
global.document = { body, documentElement: body, title: 'Fixture' };
"""
        + f"\nconst result = {extract_script};\n"
        + "console.log(JSON.stringify(result));\n",
        encoding="utf-8",
    )

    checked = subprocess.run([node, str(probe)], capture_output=True, text=True, check=False)
    assert checked.returncode == 0, checked.stderr
    payload = json.loads(checked.stdout)
    assert payload["content"] == "line1\nline2\nline3\nline4"
    assert payload["returned_count"] == 4
    assert payload["returned_item_count"] == 2
    assert payload["stats"]["returned_lines"] == 4
    assert payload["stats"]["returned_item_lines"] == 2
    assert payload["items_truncated"] is True
    assert payload["truncated"] is False


def test_snapshot_element_token_rejects_replaced_same_semantic_dom_node(tmp_path) -> None:
    node = shutil.which("node")
    if node is None:
        pytest.skip("node is required for generated browser JavaScript execution check")

    snapshot_script = build_electron_dom_snapshot_script(max_depth=2, interactive_only=True, compact=False)
    resolve_script_template = build_resolve_browser_target_script(
        target={"role": "button", "name": "Save", "element_token": "__SNAPSHOT_TOKEN__"},
        focus=False,
    )
    probe = tmp_path / "stale_snapshot_element_token_probe.js"
    probe.write_text(
        r"""
global.Element = class Element {};
global.HTMLInputElement = class HTMLInputElement extends Element {};
global.HTMLTextAreaElement = class HTMLTextAreaElement extends Element {};
global.HTMLSelectElement = class HTMLSelectElement extends Element {};
global.HTMLImageElement = class HTMLImageElement extends Element {};
global.HTMLVideoElement = class HTMLVideoElement extends Element {};
global.Node = { TEXT_NODE: 3 };
global.window = { innerWidth: 800, innerHeight: 600, scrollX: 0, scrollY: 0, location: { href: 'https://example.test/same' }, getComputedStyle: () => ({ display: 'block', visibility: 'visible' }) };
class Button extends Element {
  constructor(label) {
    super();
    this.tagName = 'BUTTON';
    this.children = [];
    this.childNodes = [{ nodeType: 3, textContent: label }];
    this.parentElement = null;
    this.innerText = label;
    this.textContent = label;
    this.isContentEditable = false;
  }
  getBoundingClientRect() { return { left: 10, top: 20, right: 110, bottom: 60, width: 100, height: 40 }; }
  getClientRects() { return [this.getBoundingClientRect()]; }
  getAttribute() { return null; }
  hasAttribute() { return false; }
  matches() { return false; }
  querySelector() { return null; }
  contains(node) { return node === this; }
  scrollIntoView() {}
  focus() { document.activeElement = this; }
}
const original = new Button('Save');
original.isConnected = true;
global.document = {
  documentElement: { clientWidth: 800, clientHeight: 600 },
  body: original,
  activeElement: null,
  title: 'Same Page',
  querySelectorAll: () => [],
  getElementById: () => null,
};
"""
        + f"\nconst snapshot = {snapshot_script};\n"
        + "const token = snapshot.nodes[0].element_token;\n"
        + f"const freshResolveSource = {json.dumps(resolve_script_template)}.replace('__SNAPSHOT_TOKEN__', token);\n"
        + "const freshResolved = eval(freshResolveSource);\n"
        + "original.isConnected = false;\n"
        + "document.body = new Button('Save');\n"
        + "document.body.isConnected = true;\n"
        + f"const resolveSource = {json.dumps(resolve_script_template)}.replace('__SNAPSHOT_TOKEN__', token);\n"
        + "const resolved = eval(resolveSource);\n"
        + "global.window = { innerWidth: 800, innerHeight: 600, scrollX: 0, scrollY: 0, location: { href: 'https://example.test/same' }, getComputedStyle: () => ({ display: 'block', visibility: 'visible' }) };\n"
        + "const reloadedButton = new Button('Save');\n"
        + "reloadedButton.isConnected = true;\n"
        + "global.document = { documentElement: { clientWidth: 800, clientHeight: 600 }, body: reloadedButton, activeElement: null, title: 'Same Page', querySelectorAll: () => [], getElementById: () => null };\n"
        + f"const reloadedSnapshot = {snapshot_script};\n"
        + "const reloadedToken = reloadedSnapshot.nodes[0].element_token;\n"
        + "console.log(JSON.stringify({ token, reloadedToken, freshResolved, resolved }));\n",
        encoding="utf-8",
    )

    checked = subprocess.run([node, str(probe)], capture_output=True, text=True, check=False)
    assert checked.returncode == 0, checked.stderr
    payload = json.loads(checked.stdout)
    assert payload["token"]
    assert payload["reloadedToken"]
    assert payload["reloadedToken"] != payload["token"]
    assert payload["freshResolved"]["ok"] is True
    assert payload["freshResolved"]["element_token"] == payload["token"]
    assert payload["freshResolved"]["name"] == "Save"
    assert payload["resolved"]["ok"] is False
    assert payload["resolved"]["error_code"] == "browser_snapshot_ref_stale"
    assert payload["resolved"]["side_effect_started"] is False


def test_subtree_snapshot_script_starts_at_exact_token_and_fails_closed_when_stale(tmp_path) -> None:
    node = shutil.which("node")
    if node is None:
        pytest.skip("node is required for generated browser JavaScript execution check")

    full_script = build_electron_dom_snapshot_script(max_depth=4, compact=False)
    subtree_template = build_electron_dom_snapshot_script(max_depth=4, compact=False, root_element_token="__ROOT__")
    assert subtree_template != full_script
    assert build_electron_dom_snapshot_script(max_depth=4, compact=False, root_element_token="a") != subtree_template
    probe = tmp_path / "subtree_snapshot_probe.js"
    probe.write_text(
        r"""
global.Element = class Element {};
global.HTMLInputElement = class HTMLInputElement extends Element {};
global.HTMLTextAreaElement = class HTMLTextAreaElement extends Element {};
global.HTMLSelectElement = class HTMLSelectElement extends Element {};
global.HTMLImageElement = class HTMLImageElement extends Element {};
global.HTMLVideoElement = class HTMLVideoElement extends Element {};
global.Node = { TEXT_NODE: 3 };
global.window = { innerWidth: 800, innerHeight: 600, scrollX: 0, scrollY: 0, location: { href: 'https://example.test/page' }, getComputedStyle: () => ({ display: 'block', visibility: 'visible' }) };
class El extends Element {
  constructor(tagName, attrs, children, label) {
    super();
    this.tagName = tagName;
    this.attrs = attrs || {};
    this.children = children || [];
    this.childNodes = label ? [{ nodeType: 3, textContent: label }] : [];
    this.innerText = label || '';
    this.textContent = label || '';
    this.isConnected = true;
    this.isContentEditable = false;
    for (const child of this.children) child.parentElement = this;
  }
  getBoundingClientRect() { return { left: 10, top: 20, right: 110, bottom: 60, width: 100, height: 40 }; }
  getClientRects() { return [this.getBoundingClientRect()]; }
  getAttribute(name) { return this.attrs[name] ?? null; }
  hasAttribute(name) { return name in this.attrs; }
  matches() { return false; }
  querySelector() { return null; }
  contains(node) { return node === this; }
}
const left = new El('DIV', { role: 'group', 'aria-label': 'Left panel' }, [new El('BUTTON', {}, [], 'Save')]);
const right = new El('DIV', { role: 'group', 'aria-label': 'Right panel' }, [new El('BUTTON', {}, [], 'Delete')]);
global.document = { documentElement: { clientWidth: 800, clientHeight: 600 }, body: new El('BODY', {}, [left, right]), activeElement: null, title: 'Page', querySelectorAll: () => [], getElementById: () => null };
"""
        + f"\nconst full = {full_script};\n"
        + "const leftNode = full.nodes.find(n => n.name === 'Left panel');\n"
        + f"const subtree = eval({json.dumps(subtree_template)}.replace('\"__ROOT__\"', JSON.stringify(leftNode.element_token)));\n"
        + "left.isConnected = false;\n"
        + f"const stale = eval({json.dumps(subtree_template)}.replace('\"__ROOT__\"', JSON.stringify(leftNode.element_token)));\n"
        + "console.log(JSON.stringify({ full: full.nodes.map(n => [n.name, n.depth, n.element_token]), subtree: subtree.nodes.map(n => [n.name, n.depth, n.element_token]), stale }));\n",
        encoding="utf-8",
    )

    checked = subprocess.run([node, str(probe)], capture_output=True, text=True, check=False)
    assert checked.returncode == 0, checked.stderr
    payload = json.loads(checked.stdout)
    full_tokens = {name: token for name, _depth, token in payload["full"]}
    assert {"Left panel", "Save", "Right panel", "Delete"} <= set(full_tokens)
    assert [(name, depth) for name, depth, _token in payload["subtree"]] == [("Left panel", 0), ("Save", 1)]
    assert [token for _name, _depth, token in payload["subtree"]] == [full_tokens["Left panel"], full_tokens["Save"]]
    assert payload["stale"]["ok"] is False
    assert payload["stale"]["error_code"] == "browser_snapshot_ref_stale"
    assert "nodes" not in payload["stale"]


def test_electron_dom_scripts_reuse_cached_strings_contract() -> None:
    snapshot_script_a = build_electron_dom_snapshot_script(max_depth=6, compact=True)
    snapshot_script_b = build_electron_dom_snapshot_script(max_depth=6, compact=True)
    readiness_script_a = build_electron_dom_readiness_script()
    readiness_script_b = build_electron_dom_readiness_script()
    resolve_script_a = build_resolve_ref_target_script(role="button", name="Login", nth=0)
    resolve_script_b = build_resolve_ref_target_script(role="button", name="Login", nth=0)
    semantic_resolve_a = build_resolve_browser_target_script(target={"role": "button", "name": "Generate"})
    semantic_resolve_b = build_resolve_browser_target_script(target={"role": "button", "name": "Generate"})
    semantic_dispatch_a = build_dispatch_browser_target_script(target={"role": "button", "name": "Generate"}, action="click")
    semantic_dispatch_b = build_dispatch_browser_target_script(target={"role": "button", "name": "Generate"}, action="click")
    extract_script_a = build_browser_dom_extract_script(kind="visible_media", limit=4)
    extract_script_b = build_browser_dom_extract_script(kind="visible_media", limit=4)

    assert snapshot_script_a is snapshot_script_b
    assert readiness_script_a is readiness_script_b
    assert resolve_script_a is resolve_script_b
    assert semantic_resolve_a is semantic_resolve_b
    assert semantic_dispatch_a is semantic_dispatch_b
    assert extract_script_a is extract_script_b
    assert "resolveSemanticTarget" in semantic_resolve_a
    assert "dispatchDomSemanticTarget" in semantic_dispatch_a
    assert "dispatch_method: 'dom_semantic'" in semantic_dispatch_a
    assert "extractStructured" in extract_script_a
    assert "collectReadableTextBlocks" in extract_script_a
    assert "latestMeaningfulItem" in extract_script_a
    assert "normalizeVisibleText" in extract_script_a
    assert "collectVisibleBodyText" in extract_script_a
    assert "el.currentSrc ||" in extract_script_a
    assert "el.getAttribute('src') ||" in extract_script_a
    assert extract_script_a.index("el.currentSrc ||") < extract_script_a.index("el.getAttribute('src') ||")
    text_extract_script = build_browser_dom_extract_script(kind="text_excerpt", limit=4)
    latest_result_script = build_browser_dom_extract_script(kind="latest_result", limit=4)
    assert "collectReadableTextBlocks" in text_extract_script
    assert "collectPrimaryText" in text_extract_script
    assert "latestMeaningfulItem" in latest_result_script


def test_browser_dom_primary_reading_owns_text_and_markdown_kinds() -> None:
    text_script = build_browser_dom_extract_script(kind="text", limit=4)
    markdown_script = build_browser_dom_extract_script(kind="markdown", limit=4)

    # main/article first, with an honest fall back to the body when the wrapper
    # holds almost none of the page.
    assert "PRIMARY_ROOT_SELECTORS = ['main', '[role=\"main\"]', 'article', '[role=\"article\"]']" in text_script
    assert "PRIMARY_ROOT_MIN_SHARE = 0.25" in text_script
    assert "bestChars < bodyChars * PRIMARY_ROOT_MIN_SHARE" in text_script
    assert "function collectPrimaryText(maxChars)" in text_script
    assert "function collectPrimaryMarkdown(maxChars)" in markdown_script
    assert "'dom_main_text'" in text_script
    assert "'dom_main_markdown'" in markdown_script
    # Head-first truncation: the reader keeps the beginning and is told the total.
    assert "function headBounds(value, maxChars)" in text_script
    assert "more chars ..." in text_script
    assert "page_text_chars: picked.body_text_chars" in text_script
    # A block already inside an emitted block would repeat the same words.
    assert "emitted.some((ancestor) => ancestor.contains(el))" in markdown_script
    # The 140-char shared helpers are untouched, so find()/snapshot payloads stay small.
    assert "function textOf(node, maxChars = 140)" in text_script


def test_browser_dom_readable_blocks_still_drop_an_ancestor_after_a_descendant() -> None:
    """The latest_* kinds still rank blocks; that collector keeps its guard."""
    script = build_browser_dom_extract_script(kind="latest_result", limit=4)

    assert "element: candidate" in script
    assert "acceptedElements.some((descendant) => candidate.element?.contains?.(descendant))" in script
    assert "const { element: _element, ...publicCandidate } = candidate;" in script
    assert "acceptedCount > items.length" in script
    assert "total_text_chars: acceptedTextChars" in script
    assert "omitted_text_chars: Math.max(0, acceptedTextChars - returnedTextChars)" in script


@pytest.mark.parametrize("mode", ["click", "pointer"])
@pytest.mark.parametrize("case", ["disabled", "aria", "inert", "overlay", "enabled"])
def test_semantic_pointer_actionability_generated_guard(case, mode):
    node = shutil.which("node")
    if node is None:
        pytest.skip("Node.js is required for generated guard execution")
    flag = f"require_{mode}_actionability"
    script = build_resolve_browser_target_script(target={"selector": "#target", flag: True})
    # Execute the actual generated helper with a minimal DOM port; the live Edge
    # matrix additionally covers native fieldset/legend and hit-test semantics.
    start = script.index("  function pointerActionabilityError(")
    end = script.index("  function resolveSemanticTarget(", start)
    helper = script[start:end]
    code = helper + "\n" + r"""
const which = __CASE__;
const el = {matches: () => which === 'disabled', getAttribute: () => which === 'aria' ? 'true' : null, hasAttribute: () => which === 'inert', contains: x => x === el};
const stabilizeTargetViewportPosition = () => {};
const buildElementPayload = () => ({x:10,y:10});
const document = {elementFromPoint: () => which === 'overlay' ? {} : el};
console.log(JSON.stringify(pointerActionabilityError(el, {__FLAG__: true})));
""".replace("__CASE__", json.dumps(case)).replace("__FLAG__", flag)
    result = subprocess.run([node], input=code, text=True, capture_output=True, timeout=10)
    assert result.returncode == 0, result.stderr
    payload = json.loads(result.stdout)
    # Hover/raw pointer input needs the target on top, not enabled; click needs both.
    if case == "enabled" or (mode == "pointer" and case != "overlay"):
        assert payload is None
    else:
        assert payload["error_code"] == "browser_target_not_actionable"
        assert payload["input_dispatched"] is False
        assert payload["error"].startswith(f"Browser {mode} target is not actionable")


@pytest.mark.parametrize("restriction", ["readonly", "aria_readonly", "disabled", "inert"])
def test_fill_generated_guard_rejects_before_value_or_events(restriction):
    """The generated fill guard refuses a non-editable target before touching it.

    Only the pure generated script is exercised here. The equivalent inline script
    that a specific runtime adapter embeds is that adapter's business, not this
    package's: asserting it would test the transport instead of the contract.
    """
    node = shutil.which("node")
    if node is None:
        pytest.skip("Node.js is required for generated guard execution")
    generated = build_dispatch_browser_target_script(target={"selector": "#ro"}, action="fill", action_payload={"value": "changed"})
    start = generated.index("  function dispatchDomSemanticTarget(")
    end = generated.index("  return dispatchDomSemanticTarget(", start)
    script = "(() => {" + generated[start:end] + "return dispatchDomSemanticTarget({}, 'fill', {value:'changed'});})()"
    setup = r'''
const restriction = __RESTRICTION__;
class HTMLInputElement {}
class HTMLTextAreaElement {}
const el = new HTMLTextAreaElement();
el.value = 'locked'; el.readOnly = restriction === 'readonly';
el.matches = () => restriction === 'disabled';
el.getAttribute = () => restriction === 'aria_readonly' ? 'true' : null;
el.closest = () => restriction === 'inert' ? {} : null;
let events = 0; el.dispatchEvent = () => { events++; };
const document = {activeElement:el};
const findDispatchTarget = () => ({ok:true,element:el,match_count:1});
const stabilizeTargetViewportPosition = () => {};
const buildElementPayload = () => ({disabled:false});
const compactTargetState = x => x;
'''.replace("__RESTRICTION__", json.dumps(restriction))
    code = setup + "\nconst result = " + script.rstrip(";\n ") + ";\nconsole.log(JSON.stringify({result,value:el.value,events}));"
    completed = subprocess.run([node], input=code, text=True, capture_output=True, timeout=10)
    assert completed.returncode == 0, completed.stderr
    observed = json.loads(completed.stdout)
    assert observed["value"] == "locked"
    assert observed["events"] == 0
    assert observed["result"]["error_code"] == "browser_target_not_editable"
    assert observed["result"]["side_effect_started"] is False


@pytest.mark.parametrize("wrapper_style,expected", [
    ("display:contents", True),
    ("visibility:hidden", True),
    ("display:none", False),
    ("display:block", True),
])
def test_snapshot_traverses_boxless_wrapper_in_real_chromium(wrapper_style, expected):
    """A direct form can paint even when its ancestor has no visible box."""
    from pathlib import Path
    playwright = _playwright_module()
    node = shutil.which("node")
    if node is None or playwright is None:
        pytest.skip("Node Playwright is required for real snapshot visibility coverage (set PLAYWRIGHT_MODULE)")
    script = build_electron_dom_snapshot_script(max_depth=6)
    html = f'''<body><h1>Surrounding</h1><div id="wrapper" style="{wrapper_style}">
      <form style="position:absolute;top:80px;visibility:visible">
      <button role="tab">Video</button><button>Seedance</button>
      <div contenteditable="true">Prompt</div><button>Reference upload</button>
      <select aria-label="Resolution"><option>720p</option></select>
      <select aria-label="Duration"><option>8s</option></select><button>Generate</button>
      </form></div></body>'''
    harness = r'''
const {chromium} = require(PLAYWRIGHT);
(async () => {
 const browser = await chromium.launch({headless:true});
 try {
  const page = await browser.newPage();
  await page.setContent(HTML);
  const before = await page.evaluate(SCRIPT);
  const text = await page.locator('body').innerText();
  await page.locator('#wrapper').evaluate(e => e.style.display = 'block');
  const counterfactual = await page.evaluate(SCRIPT);
  console.log(JSON.stringify({before, text, counterfactual}));
 } finally { await browser.close(); }
})().catch(e => {console.error(e); process.exitCode=1});
'''.replace("PLAYWRIGHT", json.dumps(str(playwright))).replace("HTML", json.dumps(html)).replace("SCRIPT", json.dumps(script))
    completed = subprocess.run([node], input=harness, text=True, capture_output=True, timeout=30)
    assert completed.returncode == 0, completed.stderr
    payload = json.loads(completed.stdout)
    names = {n.get("name") for n in payload["before"]["nodes"]}
    controls = {"Video", "Seedance", "Prompt", "Reference upload", "Resolution", "Duration", "Generate"}
    assert controls <= names if expected else controls.isdisjoint(names)
    assert ("Generate" in payload["text"]) is expected
    assert controls <= {n.get("name") for n in payload["counterfactual"]["nodes"]}
