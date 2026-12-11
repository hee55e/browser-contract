from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True, slots=True)
class BrowserPolicyContract:
    """Minimal policy contract guarding browser actions and attachment expectations."""

    allows_navigation: bool = True
    allows_file_url_navigation: bool = True
    allows_pointer_actions: bool = True
    allows_text_input: bool = True
    allows_key_input: bool = True
    allows_scroll: bool = True
    allows_history_navigation: bool = True
    allows_screenshot: bool = True
    allows_state_query: bool = True
    allows_script_execution: bool = False
    requires_visible_attachment: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "allows_navigation": self.allows_navigation,
            "allows_file_url_navigation": self.allows_file_url_navigation,
            "allows_pointer_actions": self.allows_pointer_actions,
            "allows_text_input": self.allows_text_input,
            "allows_key_input": self.allows_key_input,
            "allows_scroll": self.allows_scroll,
            "allows_history_navigation": self.allows_history_navigation,
            "allows_screenshot": self.allows_screenshot,
            "allows_state_query": self.allows_state_query,
            "allows_script_execution": self.allows_script_execution,
            "requires_visible_attachment": self.requires_visible_attachment,
        }


    @classmethod
    def from_payload(cls, payload: Any) -> "BrowserPolicyContract":
        if isinstance(payload, cls):
            return payload
        if not isinstance(payload, dict):
            return cls()
        defaults = cls()
        values: dict[str, bool] = {}
        for field_name in cls.__dataclass_fields__:
            raw_value = payload.get(field_name, getattr(defaults, field_name))
            if isinstance(raw_value, bool):
                values[field_name] = raw_value
                continue
            if isinstance(raw_value, int) and raw_value in {0, 1}:
                values[field_name] = bool(raw_value)
                continue
            raise ValueError(f"Browser policy field '{field_name}' must be a boolean")
        return cls(**values)