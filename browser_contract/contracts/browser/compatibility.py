from __future__ import annotations

import hashlib
import json
import math
from collections.abc import Mapping, Sequence
from enum import Enum
from typing import Any


_BROWSER_USE_EPHEMERAL_SIGNATURE_VERSION = "browser-use-ephemeral-v1"

BROWSER_USE_EPHEMERAL_REUSE_SIGNATURE_FIELD = "_browser_use_ephemeral_reuse_signature"

# Browser-Use config key naming the owner's browser family of a runtime='user_chrome' session
# ("chrome" / "edge"); absent when the connect flow chooses the browser itself.
USER_CHROME_BROWSER_CONFIG_FIELD = "user_chrome_browser"


def _normalize_optional_text(value: Any) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def _normalize_user_browser(value: object) -> str | None:
    text = _normalize_optional_text(value)
    return text.lower() if text is not None else None


def _canonical_json_value(value: Any) -> Any:
    """Return a deterministic JSON-compatible projection for compatibility hashing."""

    if value is None or isinstance(value, (bool, int, str)):
        return value
    if isinstance(value, float):
        return value if math.isfinite(value) else str(value)
    if isinstance(value, Enum):
        return _canonical_json_value(value.value)
    if isinstance(value, Mapping):
        return {
            str(key): _canonical_json_value(item)
            for key, item in sorted(value.items(), key=lambda item: str(item[0]))
        }
    if isinstance(value, (set, frozenset)):
        normalized = [_canonical_json_value(item) for item in value]
        return sorted(
            normalized,
            key=lambda item: json.dumps(item, ensure_ascii=False, sort_keys=True, separators=(",", ":")),
        )
    if isinstance(value, Sequence) and not isinstance(value, (str, bytes, bytearray)):
        return [_canonical_json_value(item) for item in value]
    if isinstance(value, (bytes, bytearray)):
        return value.hex()
    return str(value)


def build_browser_use_ephemeral_reuse_signature(config: Mapping[str, Any] | None) -> str | None:
    """Hash launch-affecting Browser-Use ephemeral config without exposing raw values.

    Persistent profile, existing-CDP, and cloud sessions are intentionally excluded.
    Scope identity (user/owner/bound AI) remains a separate manager/dispatcher check.
    """

    config_payload = dict(config or {})
    # A named profile the caller owns is a persistent store, exactly like `profile`: it must never be
    # admitted to the ephemeral reuse lane, or two different named profiles could be handed one
    # live session and share cookies.
    from browser_contract.services.browser.isolated_profile import ISOLATED_PROFILE_CONFIG_FIELD

    if (
        _normalize_optional_text(config_payload.get("profile")) is not None
        or _normalize_optional_text(config_payload.get(ISOLATED_PROFILE_CONFIG_FIELD)) is not None
        or _normalize_optional_text(config_payload.get("cdp_url")) is not None
        or bool(config_payload.get("use_cloud", False))
    ):
        return None

    stealth = config_payload.get("stealth")
    recording = config_payload.get("recording")
    user_chrome = config_payload.get("user_chrome") is True
    compatibility_payload: dict[str, object] = {
        "runtime_mode": "user_chrome" if user_chrome else "ephemeral",
        "headed": bool(config_payload.get("headed", False)),
        "stealth": _canonical_json_value(stealth) if isinstance(stealth, Mapping) else {},
        "recording": _canonical_json_value(recording) if isinstance(recording, Mapping) else {},
    }
    if user_chrome:
        # The owner's browser is part of what a user_chrome session is: a request for Edge must
        # never reuse a live Chrome pairing (or the reverse). None = "not chosen at plan time".
        compatibility_payload["user_browser"] = _normalize_user_browser(
            config_payload.get(USER_CHROME_BROWSER_CONFIG_FIELD)
        )
    canonical_json = json.dumps(
        compatibility_payload,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    )
    digest = hashlib.sha256(canonical_json.encode("utf-8")).hexdigest()
    return f"{_BROWSER_USE_EPHEMERAL_SIGNATURE_VERSION}:{digest}"
