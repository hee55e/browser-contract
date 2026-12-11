from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from .enums import BrowserProfileStrategy, BrowserRuntimeMode


@dataclass(frozen=True, slots=True)
class BrowserProfileContract:
    """Explicit browser profile contract for persistence/login strategy."""

    profile_id: str
    name: str
    strategy: BrowserProfileStrategy
    runtime_preference: BrowserRuntimeMode | None = None
    user_id: str | None = None
    owner_profile_id: str | None = None
    is_default: bool = False
    is_sensitive: bool = False
    allows_login_reuse: bool = False
    requires_visible_attachment: bool = False
    metadata: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        payload = {
            "profile_id": self.profile_id,
            "name": self.name,
            "strategy": self.strategy.value,
            "runtime_preference": self.runtime_preference.value if self.runtime_preference else None,
            "user_id": self.user_id,
            "owner_profile_id": self.owner_profile_id,
            "is_default": self.is_default,
            "is_sensitive": self.is_sensitive,
            "allows_login_reuse": self.allows_login_reuse,
            "requires_visible_attachment": self.requires_visible_attachment,
        }
        if self.metadata:
            payload["metadata"] = dict(self.metadata)
        return {key: value for key, value in payload.items() if value is not None}
