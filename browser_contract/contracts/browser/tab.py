from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True, slots=True)
class BrowserTabContract:
    """Truthful current-runtime target/tab projection for browser management surfaces."""

    target_id: str
    active: bool
    url: str | None = None
    title: str | None = None
    target_generation: int | None = None
    #: runtime='user_chrome' only: how the tab joined the agent group - ``agent`` (the agent opened
    #: it, or a tab the agent opened did), ``user`` (the owner put it in the group) or ``opener`` (an owner tab
    #: opened it). None elsewhere.
    origin: str | None = None
    #: runtime='user_chrome' only: the owner's own tab (``user``/``opener``). The agent may not close it
    #: unless the owner allowed that in the extension.
    owner_shared: bool | None = None

    def to_dict(self) -> dict[str, Any]:
        payload = {
            "target_id": self.target_id,
            "active": self.active,
            "url": self.url,
            "title": self.title,
            "target_generation": self.target_generation,
            "origin": self.origin,
            "owner_shared": self.owner_shared,
        }
        return {key: value for key, value in payload.items() if value is not None}
