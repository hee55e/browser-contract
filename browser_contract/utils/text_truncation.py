"""Shared text truncation helpers for user/model-visible previews."""

from __future__ import annotations

import re
from typing import Any

MIN_OMITTED_TEXT_MARKER = "... omitted ..."
OMITTED_CHARS_MARKER_RE = re.compile(
    r"(?:^|\n)\s*\.\.\.\s+\d+\s+chars omitted\s+\.\.\.(?:\s*\n|$)",
    re.IGNORECASE,
)


def format_omitted_chars_marker(omitted_chars: int) -> str:
    omitted = max(0, int(omitted_chars))
    return f"... {omitted} chars omitted ..."


def format_omitted_bytes_marker(omitted_bytes: int) -> str:
    omitted = max(0, int(omitted_bytes))
    return f"... {omitted} bytes omitted ..."


def looks_like_omitted_chars_preview_text(value: str) -> bool:
    """Return true for text that ends with the omitted-chars preview marker."""

    if not isinstance(value, str):
        return False
    return bool(OMITTED_CHARS_MARKER_RE.search(value))


def contains_omitted_chars_preview_marker(value: Any, *, max_depth: int = 8, _seen: set[int] | None = None) -> bool:
    """Detect whether a nested payload contains an omitted-chars preview marker.

    This is for authority-boundary guards: preview strings must not be promoted
    to canonical final outputs when a lossless owner should be used instead.
    """

    if value is None:
        return False
    if isinstance(value, str):
        return looks_like_omitted_chars_preview_text(value)
    if max_depth <= 0 or not isinstance(value, (dict, list, tuple, set, frozenset)):
        return False

    if _seen is None:
        _seen = set()
    container_id = id(value)
    if container_id in _seen:
        return False
    _seen.add(container_id)
    try:
        if isinstance(value, dict):
            return any(
                contains_omitted_chars_preview_marker(item, max_depth=max_depth - 1, _seen=_seen)
                for item in value.values()
            )
        return any(
            contains_omitted_chars_preview_marker(item, max_depth=max_depth - 1, _seen=_seen)
            for item in value
        )
    finally:
        _seen.discard(container_id)


def strip_omitted_chars_preview_marker(value: str) -> str:
    if not isinstance(value, str):
        return value
    return OMITTED_CHARS_MARKER_RE.sub("", value).rstrip()


def _decode_bounded_prefix(raw: bytes, *, encoding: str) -> str:
    if not raw:
        return ""
    while raw:
        try:
            return raw.decode(encoding=encoding)
        except UnicodeDecodeError:
            raw = raw[:-1]
    return ""


def truncate_text_middle(text: str, *, max_chars: int) -> str:
    """Apply an exact, middle-preserving text budget with an omitted-count marker."""

    if not isinstance(max_chars, int) or max_chars <= 0 or len(text) <= max_chars:
        return text

    if max_chars <= len(MIN_OMITTED_TEXT_MARKER):
        return MIN_OMITTED_TEXT_MARKER[:max_chars]

    marker = MIN_OMITTED_TEXT_MARKER
    available = max_chars - len(marker)
    while True:
        head_chars = (available + 1) // 2
        tail_chars = available - head_chars
        omitted_chars = max(0, len(text) - head_chars - tail_chars)
        marker = f"\n{format_omitted_chars_marker(omitted_chars)}\n"
        next_available = max_chars - len(marker)
        if next_available < 0:
            marker = MIN_OMITTED_TEXT_MARKER
            available = max_chars - len(marker)
            head_chars = (available + 1) // 2
            tail_chars = available - head_chars
            break
        if next_available == available:
            break
        available = next_available

    head = text[:head_chars]
    tail = text[-tail_chars:] if tail_chars > 0 else ""
    return f"{head}{marker}{tail}"


def truncate_text_head(text: str, *, max_chars: int) -> str:
    """Apply an exact budget that keeps the beginning and says how much was dropped.

    Reading material is written front to back: a middle-preserving budget hands
    back an opening and an ending with the argument missing in between. The
    omitted count stays in the text so the reader knows the page was longer.
    """

    if not isinstance(max_chars, int) or max_chars <= 0 or len(text) <= max_chars:
        return text

    if max_chars <= len(MIN_OMITTED_TEXT_MARKER):
        return MIN_OMITTED_TEXT_MARKER[:max_chars]

    head_chars = max_chars - len(MIN_OMITTED_TEXT_MARKER)
    while True:
        marker = f"\n{format_omitted_chars_marker(max(0, len(text) - head_chars))}"
        next_head = max_chars - len(marker)
        if next_head <= 0:
            marker = MIN_OMITTED_TEXT_MARKER
            head_chars = max_chars - len(marker)
            break
        if next_head == head_chars:
            break
        head_chars = next_head
    return f"{text[:head_chars]}{marker}"


def truncate_text_middle_by_bytes(text: str, *, max_bytes: int, encoding: str = "utf-8") -> tuple[str, int, bool]:
    """Apply an exact byte budget to text while preserving head and tail."""

    if not isinstance(max_bytes, int) or max_bytes <= 0:
        return text, len(text.encode(encoding, errors="ignore")), False

    encoded = text.encode(encoding, errors="ignore")
    if len(encoded) <= max_bytes:
        return text, len(encoded), False

    marker = f"\n{MIN_OMITTED_TEXT_MARKER}\n"
    marker_bytes = marker.encode(encoding, errors="ignore")
    if len(marker_bytes) > max_bytes:
        bounded = _decode_bounded_prefix(marker_bytes[:max_bytes], encoding=encoding)
        return bounded, len(bounded.encode(encoding, errors="ignore")), True

    best = marker
    low = 0
    high = max(0, len(text) - 1)
    while low <= high:
        kept_chars = (low + high) // 2
        head_chars = (kept_chars + 1) // 2
        tail_chars = kept_chars - head_chars
        omitted_chars = max(0, len(text) - head_chars - tail_chars)
        marker = f"\n{format_omitted_chars_marker(omitted_chars)}\n"
        candidate = f"{text[:head_chars]}{marker}{text[-tail_chars:] if tail_chars > 0 else ''}"
        candidate_bytes = candidate.encode(encoding, errors="ignore")
        if len(candidate_bytes) <= max_bytes:
            best = candidate
            low = kept_chars + 1
        else:
            high = kept_chars - 1

    used_bytes = len(best.encode(encoding, errors="ignore"))
    if best == f"\n{MIN_OMITTED_TEXT_MARKER}\n":
        fallback, fallback_used = join_text_head_tail_by_bytes(
            head=text,
            tail="",
            marker=best,
            max_bytes=max_bytes,
            encoding=encoding,
        )
        if fallback != best:
            return fallback, fallback_used, True
    return best, used_bytes, True


def join_text_head_tail_by_bytes(
    *,
    head: str,
    tail: str,
    marker: str,
    max_bytes: int,
    encoding: str = "utf-8",
) -> tuple[str, int]:
    """Join preselected head/tail text under a byte budget."""

    if not isinstance(max_bytes, int) or max_bytes <= 0:
        rendered = f"{head}{marker}{tail}"
        return rendered, len(rendered.encode(encoding, errors="ignore"))

    marker_bytes = marker.encode(encoding, errors="ignore")
    if len(marker_bytes) > max_bytes:
        bounded = _decode_bounded_prefix(marker_bytes[:max_bytes], encoding=encoding)
        return bounded, len(bounded.encode(encoding, errors="ignore"))

    best = marker
    total_chars = len(head) + len(tail)
    low = 0
    high = total_chars

    def _render(kept_chars: int) -> str:
        head_chars = min(len(head), (kept_chars + 1) // 2)
        tail_chars = min(len(tail), kept_chars - head_chars)
        remainder = kept_chars - head_chars - tail_chars
        if remainder > 0 and head_chars < len(head):
            extra = min(remainder, len(head) - head_chars)
            head_chars += extra
            remainder -= extra
        if remainder > 0 and tail_chars < len(tail):
            tail_chars += min(remainder, len(tail) - tail_chars)
        tail_part = tail[-tail_chars:] if tail_chars > 0 else ""
        return f"{head[:head_chars]}{marker}{tail_part}"

    while low <= high:
        kept_chars = (low + high) // 2
        candidate = _render(kept_chars)
        candidate_bytes = candidate.encode(encoding, errors="ignore")
        if len(candidate_bytes) <= max_bytes:
            best = candidate
            low = kept_chars + 1
        else:
            high = kept_chars - 1

    used_bytes = len(best.encode(encoding, errors="ignore"))
    return best, used_bytes


def truncate_text_head_preview(text: str, *, visible_chars: int) -> str:
    """Return a head preview plus omitted-count marker; visible_chars is not a total payload cap."""

    if not isinstance(visible_chars, int) or visible_chars <= 0 or len(text) <= visible_chars:
        return text

    omitted_chars = max(0, len(text) - visible_chars)
    prefix = text[:visible_chars].rstrip()
    marker = format_omitted_chars_marker(omitted_chars)
    return f"{prefix}\n{marker}" if prefix else marker
