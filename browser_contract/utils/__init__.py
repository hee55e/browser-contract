"""Text helpers shared by the browser contract modules.

Two concerns live here and nothing else: optional-text coercion, and the
truncation helpers that produce the bounded previews a snapshot or an evaluate
result is allowed to return. Both are pure functions over strings, so they are
importable and testable without a browser.
"""

from __future__ import annotations

from .text_coercion import coerce_optional_text, ordered_unique_text
from .text_truncation import (
    contains_omitted_chars_preview_marker,
    format_omitted_bytes_marker,
    format_omitted_chars_marker,
    join_text_head_tail_by_bytes,
    looks_like_omitted_chars_preview_text,
    strip_omitted_chars_preview_marker,
    truncate_text_head,
    truncate_text_head_preview,
    truncate_text_middle,
    truncate_text_middle_by_bytes,
)

__all__ = [
    "coerce_optional_text",
    "ordered_unique_text",
    "contains_omitted_chars_preview_marker",
    "format_omitted_bytes_marker",
    "format_omitted_chars_marker",
    "join_text_head_tail_by_bytes",
    "looks_like_omitted_chars_preview_text",
    "strip_omitted_chars_preview_marker",
    "truncate_text_head",
    "truncate_text_head_preview",
    "truncate_text_middle",
    "truncate_text_middle_by_bytes",
]
