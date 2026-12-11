"""Value normalization shared by the browser asset-capture owner modules.

Owner boundary: pure parameter/filename/data-URL normalization only. Nothing here
touches a browser session, the assets service, or the filesystem - that
orchestration stays in ``asset_capture.py``, and the browser-side probe scripts
live in ``asset_capture_scripts.py``.
"""
from __future__ import annotations

import base64
import binascii
import mimetypes
import re
from collections.abc import Mapping
from datetime import datetime
from pathlib import Path
from typing import TypeAlias
from urllib.parse import unquote_to_bytes

from browser_contract._compat import UTC
from browser_contract.contracts.browser import resolve_browser_download_timeout_ms


_ASSET_CAPTURE_DEFAULT_DIR = "assets/browser-captures"


_DATA_URL_RE = re.compile(r"^data:(?P<mime>[^;,]+)?(?:;[^,]*)?,(?P<data>.*)$", re.IGNORECASE | re.DOTALL)


BrowserAssetAtom: TypeAlias = str | int | float | bool | None
BrowserAssetValue: TypeAlias = (
    BrowserAssetAtom
    | bytes
    | Path
    | list["BrowserAssetValue"]
    | dict[str, "BrowserAssetValue"]
)
BrowserAssetPayload: TypeAlias = Mapping[str, BrowserAssetValue]
BrowserAssetRecord: TypeAlias = dict[str, BrowserAssetValue]
BrowserAssetInternalParams: TypeAlias = dict[str, object]


def _normalize_text(value: object) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def _bool_param(params: BrowserAssetPayload, key: str, default: bool) -> bool:
    value = params.get(key)
    if value is None:
        return default
    if isinstance(value, str):
        return value.strip().lower() not in {"0", "false", "no", "off", ""}
    return bool(value)


def _public_asset_capture_params(params: BrowserAssetPayload) -> BrowserAssetRecord:
    """Return only caller/browser-facing asset-capture parameters.

    capture_browser_asset attaches private runtime helpers (for example the
    adapter and policy objects) to the internal params mapping for local helper
    functions. Those objects must never cross the browser runtime boundary,
    because Chromium/Electron bridges JSON-serialize action payloads.
    """
    return {str(key): value for key, value in params.items() if not str(key).startswith("_")}


_COORDINATE_SPACE_KEYS = ("coordinate_space", "coordinateSpace", "inputCoordinateSpace", "input_coordinate_space")


def _coordinate_space_param(params: BrowserAssetPayload) -> str | None:
    for key in _COORDINATE_SPACE_KEYS:
        value = _normalize_text(params.get(key))
        if value:
            return value
    point = params.get("point")
    if isinstance(point, Mapping):
        for key in _COORDINATE_SPACE_KEYS:
            value = _normalize_text(point.get(key))
            if value:
                return value
    return None


def _download_capture_params(params: BrowserAssetPayload) -> BrowserAssetRecord:
    resolved_timeout_ms = resolve_browser_download_timeout_ms(params)
    public_params = _public_asset_capture_params(params)
    public_params.pop("timeout_ms", None)
    public_params.pop("timeoutMs", None)
    coordinate_space = _coordinate_space_param(params)
    if coordinate_space:
        # Desktop/Electron maps download points as AI-browser viewport coordinates
        # by default. Canonicalize caller-supplied DOM/input coordinate hints to
        # the top-level key that the runtime mapper already honors.
        public_params["coordinate_space"] = coordinate_space
    public_params["download_timeout_ms"] = resolved_timeout_ms
    return public_params


def _float_value(value: object) -> float | None:
    if value in (None, ""):
        return None
    try:
        resolved = float(value)
    except (TypeError, ValueError):
        return None
    if resolved != resolved or resolved in {float("inf"), float("-inf")}:
        return None
    return resolved


def _normalize_point(raw: object) -> dict[str, float] | None:
    if not isinstance(raw, Mapping):
        return None
    x = _float_value(raw.get("x"))
    y = _float_value(raw.get("y"))
    if x is None or y is None:
        return None
    point = {"x": x, "y": y}
    coordinate_space = _normalize_text(
        raw.get("coordinate_space")
        or raw.get("coordinateSpace")
        or raw.get("inputCoordinateSpace")
        or raw.get("input_coordinate_space")
    )
    if coordinate_space is not None:
        point["coordinate_space"] = coordinate_space
    return point


def _normalize_region(raw: object) -> dict[str, float] | None:
    if not isinstance(raw, Mapping):
        return None
    x = _float_value(raw.get("x"))
    y = _float_value(raw.get("y"))
    width = _float_value(raw.get("width") if "width" in raw else raw.get("w"))
    height = _float_value(raw.get("height") if "height" in raw else raw.get("h"))
    if x is None or y is None or width is None or height is None:
        return None
    if width <= 0 or height <= 0:
        return None
    return {"x": x, "y": y, "width": width, "height": height}


def _normalize_asset_register(value: object) -> str:
    normalized = str(value or "workspace").strip().lower()
    if normalized not in {"workspace", "runtime_image", "both", "none"}:
        return "workspace"
    return normalized


def _safe_filename(value: str | None, *, default: str) -> str:
    raw = str(value or "").strip() or default
    raw = raw.replace("\\", "/").split("/")[-1]
    safe = "".join(ch if ch.isalnum() or ch in "._- ()[]" else "_" for ch in raw).strip(" .")
    return safe or default


def _extension_for_mime_type(mime_type: str | None) -> str:
    normalized = str(mime_type or "image/png").lower().split(";", 1)[0]
    if normalized == "image/jpeg":
        return ".jpg"
    if normalized == "image/webp":
        return ".webp"
    if normalized == "image/svg+xml":
        return ".svg"
    guessed = mimetypes.guess_extension(normalized)
    if guessed:
        return {".jpe": ".jpg", ".jpeg": ".jpg"}.get(guessed, guessed)
    return ".png"


def _default_capture_filename(kind: str, mime_type: str | None = "image/png") -> str:
    suffix = _extension_for_mime_type(mime_type)
    timestamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%S%fZ")
    return f"browser-{kind}-{timestamp}{suffix}"


def _data_url_mime_type(data_url: str) -> str | None:
    match = _DATA_URL_RE.match(data_url.strip())
    if not match:
        return None
    return match.group("mime") or "application/octet-stream"


def _decode_data_url(data_url: str) -> tuple[bytes, str] | None:
    match = _DATA_URL_RE.match(data_url.strip())
    if not match:
        return None
    mime_type = match.group("mime") or "application/octet-stream"
    payload = match.group("data") or ""
    header = data_url.split(",", 1)[0].lower()
    try:
        if ";base64" in header:
            return base64.b64decode(payload, validate=False), mime_type
        return unquote_to_bytes(payload), mime_type
    except (ValueError, binascii.Error):
        return None


def _url_source_kind(value: str) -> str | None:
    raw = value.strip()
    lowered = raw.lower()
    if lowered.startswith("data:"):
        return "data_url"
    if lowered.startswith(("http://", "https://")):
        return "http_url"
    if raw.startswith("/files/") or raw.startswith("/api/v1/"):
        return "files_url" if raw.startswith("/files/") else "runtime_asset_url"
    return None


def _first_image_segment_url(*payloads: BrowserAssetPayload) -> str | None:
    for payload in payloads:
        for key in ("output_segments", "content"):
            items = payload.get(key)
            if not isinstance(items, list):
                continue
            for item in items:
                if not isinstance(item, Mapping):
                    continue
                image_url = item.get("image_url")
                if isinstance(image_url, Mapping) and isinstance(image_url.get("url"), str):
                    return image_url["url"]
    return None


def _filename_with_default_suffix(value: str | None, *, default_filename: str) -> str:
    filename = _safe_filename(value, default=default_filename)
    default_suffix = Path(default_filename).suffix
    if not default_suffix:
        return filename
    suffix = Path(filename).suffix
    if not suffix:
        return filename + default_suffix
    default_mime = mimetypes.guess_type(default_filename)[0]
    requested_mime = mimetypes.guess_type(filename)[0]
    if default_mime and requested_mime and default_mime != requested_mime:
        return str(Path(filename).with_suffix(default_suffix))
    return filename


def _destination_from_params(params: BrowserAssetPayload, *, default_filename: str) -> str:
    destination = params.get("destination")
    if isinstance(destination, str) and destination.strip():
        return destination

    asset_name = _normalize_text(params.get("asset_name") or params.get("filename") or params.get("name"))
    asset_folder = _normalize_text(params.get("asset_folder") or params.get("workspace_dir")) or _ASSET_CAPTURE_DEFAULT_DIR
    filename = _filename_with_default_suffix(asset_name, default_filename=default_filename)
    normalized_folder = asset_folder.rstrip("/\\")
    return f"{normalized_folder}/{filename}"


def _mime_type_for_path(path: str | Path, fallback: str = "application/octet-stream") -> str:
    guessed, _encoding = mimetypes.guess_type(str(path))
    return guessed or fallback
