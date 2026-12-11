"""Where typed text goes: whatever holds keyboard focus, as when a person types.

CDP ``Input.insertText`` and Electron ``webContents.insertText`` write into the
frame's current selection and focus its editing host. With a canvas, the page body
or a keyboard widget focused, that is an earlier text field still holding a caret:
the text landed there and ``type`` reported success (2026-09-22, both runtimes).

A text-editable focus keeps insertText (one call, native beforeinput/input, any
script). Every other focus - including a cross-origin frame whose focus the page
cannot inspect - gets one key press per character, which is where a person's
typing goes (Playwright ``keyboard.type``). This module owns the decision for every
runtime; each runtime keeps its own key encoding (isolated: :func:`cdp_key_events_for_text`,
visible: desktop ``cdpKeyDefinition``).
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

TYPING_ROUTE_INSERT_TEXT = "insert_text"
TYPING_ROUTE_KEY_EVENTS = "key_events"
BROWSER_TYPING_ROUTES = (TYPING_ROUTE_INSERT_TEXT, TYPING_ROUTE_KEY_EVENTS)

# Evaluated in the document that owns the action: the top document, or the target's
# frame document. Descends shadow roots and same-origin frames to the focused element.
TYPING_FOCUS_SCRIPT = r"""(() => {
  const NON_TEXT_INPUTS = ['button', 'submit', 'reset', 'checkbox', 'radio', 'file', 'image', 'range', 'color', 'hidden'];
  let doc = document;
  let el = doc.activeElement;
  let crossOriginFrame = false;
  for (let depth = 0; el && depth < 16; depth += 1) {
    if (el.shadowRoot && el.shadowRoot.activeElement) { el = el.shadowRoot.activeElement; continue; }
    if (el.localName !== 'iframe' && el.localName !== 'frame') break;
    let inner = null;
    try { inner = el.contentDocument; } catch (_error) { inner = null; }
    if (!inner) { crossOriginFrame = true; break; }
    doc = inner;
    el = inner.activeElement;
  }
  let editable = false;
  if (!crossOriginFrame && el) {
    if (doc.designMode === 'on' || el.isContentEditable) editable = true;
    else if (el.localName === 'textarea') editable = !el.disabled && !el.readOnly;
    else if (el.localName === 'input') {
      editable = !NON_TEXT_INPUTS.includes(String(el.type || 'text').toLowerCase()) && !el.disabled && !el.readOnly;
    }
  }
  const attr = (name) => (el && el.getAttribute ? String(el.getAttribute(name) || '').trim() || undefined : undefined);
  return {
    ok: true,
    editable,
    cross_origin_frame: crossOriginFrame,
    focused: crossOriginFrame || Boolean(el && el !== doc.body && el !== doc.documentElement),
    tag: el && el.localName ? String(el.localName) : undefined,
    id: el && el.id ? String(el.id) : undefined,
    role: attr('role'),
    name: attr('aria-label') || attr('name'),
  };
})()"""


def typing_route_for_focus(focus: Any) -> str:
    """insertText only for a focus the probe saw as text-editable; key presses otherwise."""
    if isinstance(focus, Mapping) and focus.get("ok") is True and focus.get("editable") is True:
        return TYPING_ROUTE_INSERT_TEXT
    return TYPING_ROUTE_KEY_EVENTS


def typing_focus_summary(focus: Any) -> dict[str, Any]:
    """Where the text went, for the action result (compact: no empty fields)."""
    if not isinstance(focus, Mapping) or focus.get("ok") is not True:
        return {"observed": False}
    keys = ("tag", "id", "role", "name", "editable", "cross_origin_frame", "focused")
    return {key: focus[key] for key in keys if focus.get(key) not in (None, "", False) or key == "editable"}


_PUNCTUATION_CODES = {
    "-": ("Minus", 189), "=": ("Equal", 187), "[": ("BracketLeft", 219), "]": ("BracketRight", 221),
    "\\": ("Backslash", 220), ";": ("Semicolon", 186), "'": ("Quote", 222), ",": ("Comma", 188),
    ".": ("Period", 190), "/": ("Slash", 191), "`": ("Backquote", 192),
}
_SHIFTED_BASE = {
    "!": "1", "@": "2", "#": "3", "$": "4", "%": "5", "^": "6", "&": "7", "*": "8", "(": "9", ")": "0",
    "_": "-", "+": "=", "{": "[", "}": "]", "|": "\\", ":": ";", '"': "'", "<": ",", ">": ".", "?": "/", "~": "`",
}


def _key_press_for_character(character: str) -> dict[str, Any]:
    if character == "\n":
        return {"key": "Enter", "code": "Enter", "windowsVirtualKeyCode": 13, "text": "\r", "unmodifiedText": "\r"}
    if character == "\t":
        return {"key": "Tab", "code": "Tab", "windowsVirtualKeyCode": 9}
    base = _SHIFTED_BASE.get(character, character)
    if base == " ":
        code, virtual_key = "Space", 32
    elif base.isascii() and base.isalpha():
        code, virtual_key = f"Key{base.upper()}", ord(base.upper())
    elif base.isascii() and base.isdigit():
        code, virtual_key = f"Digit{base}", ord(base)
    else:
        # Characters off the US layout (Hangul, accents, emoji) carry their text with no key code.
        code, virtual_key = _PUNCTUATION_CODES.get(base, ("", 0))
    return {"key": character, "code": code, "windowsVirtualKeyCode": virtual_key, "text": character, "unmodifiedText": character}


def cdp_key_events_for_text(text: str) -> list[dict[str, Any]]:
    """``Input.dispatchKeyEvent`` params typing ``text`` as key presses into the current focus.

    A keyDown carrying ``text`` makes Chromium dispatch keydown/keypress/input to the focused
    element (any Unicode character); keys without text go down as rawKeyDown, like Puppeteer.
    """
    events: list[dict[str, Any]] = []
    for character in text.replace("\r\n", "\n").replace("\r", "\n"):
        press = _key_press_for_character(character)
        key_down_type = "keyDown" if "text" in press else "rawKeyDown"
        events.append({"type": key_down_type, **press})
        events.append({"type": "keyUp", **{key: value for key, value in press.items() if key not in {"text", "unmodifiedText"}}})
    return events
