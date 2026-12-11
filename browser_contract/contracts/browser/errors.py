from __future__ import annotations

from typing import Any


class BrowserLimitValidationError(ValueError):
    """Fail-closed browser limit/size validation error with reload-stable identity."""

    def __init__(
        self,
        *,
        field: str,
        received: Any,
        minimum: int,
        maximum: int,
        expected: str | None = None,
    ) -> None:
        self.field = field
        self.received = received
        self.minimum = minimum
        self.maximum = maximum
        self.expected = expected or f"integer in range {minimum}..{maximum}"
        super().__init__(f"{field} must be an {self.expected}; received {received!r}")

    def to_detail(self) -> dict[str, Any]:
        return {
            "field": self.field,
            "expected": self.expected,
            "received": self.received,
            "minimum": self.minimum,
            "maximum": self.maximum,
        }
