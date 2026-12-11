"""Keyboard key grammar shared by every browser runtime.

A ``key`` names one key press: a single character or a named key, optionally with
held modifiers written as a chord (``Control+a``, ``Shift+ArrowLeft``,
``Control++``). Every runtime receives the same canonical key and modifiers.

Anything else fails closed. Runtimes used to interpret unknown strings themselves;
Browser-Use typed ``"End Backspace"`` into the focused field as literal text while
reporting success. Several keys are several key actions (or ``sequence`` steps).
"""

from __future__ import annotations

BROWSER_MODIFIER_ALIASES = {
    "alt": "Alt",
    "option": "Alt",
    "control": "Control",
    "ctrl": "Control",
    "meta": "Meta",
    "command": "Meta",
    "cmd": "Meta",
    "super": "Meta",
    "win": "Meta",
    "windows": "Meta",
    "shift": "Shift",
}

# Named keys every runtime path can dispatch: Browser-Use CDP, the visible
# Electron input path, and the visible CDP frame route (frameContexts).
_NAMED_KEYS = {
    "enter": "Enter",
    "return": "Enter",
    "tab": "Tab",
    "backspace": "Backspace",
    "delete": "Delete",
    "del": "Delete",
    "escape": "Escape",
    "esc": "Escape",
    "space": "Space",
    "spacebar": "Space",
    "arrowup": "ArrowUp",
    "up": "ArrowUp",
    "arrowdown": "ArrowDown",
    "down": "ArrowDown",
    "arrowleft": "ArrowLeft",
    "left": "ArrowLeft",
    "arrowright": "ArrowRight",
    "right": "ArrowRight",
    "home": "Home",
    "end": "End",
    "pageup": "PageUp",
    "pagedown": "PageDown",
    "insert": "Insert",
    **{f"f{number}": f"F{number}" for number in range(1, 13)},
    **{alias: canonical for alias, canonical in BROWSER_MODIFIER_ALIASES.items()},
}

BROWSER_NAMED_KEYS = tuple(dict.fromkeys(_NAMED_KEYS.values()))


def _unsupported(raw: str, reason: str) -> ValueError:
    return ValueError(
        f"Unsupported browser key {raw!r}: {reason}. A key is one character or a named key "
        f"({', '.join(BROWSER_NAMED_KEYS)}), optionally a chord such as 'Control+a' or "
        "'Shift+ArrowLeft'. Send several keys as separate key actions or sequence steps; "
        "use type for text."
    )


def _single_key(token: str, raw: str) -> str:
    if len(token) == 1:
        return token
    named = _NAMED_KEYS.get(token.strip().lower())
    if named is None:
        raise _unsupported(raw, f"{token!r} is not a key name")
    return named


def parse_browser_key(raw: str) -> tuple[str, tuple[str, ...]]:
    """Return the canonical key and the chord's modifiers (in written order)."""
    if not isinstance(raw, str) or raw == "":
        raise ValueError("Browser key must be a non-empty string")
    whitespace_keys = {" ": "Space", "\t": "Tab", "\n": "Enter", "\r": "Enter"}
    if raw in whitespace_keys:
        return whitespace_keys[raw], ()
    if len(raw) == 1:
        return raw, ()
    text = raw.strip()
    if len(text) == 1:
        return text, ()
    if not text or any(character.isspace() for character in text):
        raise _unsupported(raw, "it is not a single key")
    if text.endswith("++"):
        key_token, modifier_tokens = "+", text[:-2].split("+") if text[:-2] else []
    elif "+" in text:
        *modifier_tokens, key_token = text.split("+")
    else:
        return _single_key(text, raw), ()
    if not key_token:
        raise _unsupported(raw, "the chord has no key after its last '+'")
    modifiers: list[str] = []
    for token in modifier_tokens:
        modifier = BROWSER_MODIFIER_ALIASES.get(token.strip().lower())
        if modifier is None:
            raise _unsupported(raw, f"{token!r} is not a modifier (Alt, Control, Meta, Shift)")
        if modifier not in modifiers:
            modifiers.append(modifier)
    return _single_key(key_token, raw), tuple(modifiers)
