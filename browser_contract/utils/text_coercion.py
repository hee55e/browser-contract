"""Text coercion primitives shared across layers."""

from __future__ import annotations


def coerce_optional_text(value: object) -> str | None:
    """Return ``value`` as stripped text, or ``None`` when it is ``None`` or blank."""
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def ordered_unique_text(items: list[str]) -> list[str]:
    """Strip each item, drop blanks, and keep the first occurrence of every text in order."""
    seen: set[str] = set()
    ordered: list[str] = []
    for item in items:
        normalized = str(item or "").strip()
        if not normalized or normalized in seen:
            continue
        seen.add(normalized)
        ordered.append(normalized)
    return ordered
