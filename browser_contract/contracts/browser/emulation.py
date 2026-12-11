"""Device emulation constants shared by every browser runtime (contract C5).

``emulate(mobile=true)`` means what DevTools' device mode and Playwright's device
descriptors mean: a phone viewport, a phone pixel ratio, touch, and an Android
user agent (with matching UA-CH metadata, because a modern site reads
``navigator.userAgentData`` and not the string).

The Desktop lane's ``automationFeatures.ts`` holds the identical constants for
the visible runtime. They are written here once so the two cannot drift into
"the same" device meaning two different devices.

Owner decision D7 bounds where the whole bundle applies: a disposable
isolated browser only. A visible or user_chrome session is the owner's real
browser and real profile, so there ``mobile: true`` changes size and mobile
metrics, and the user agent or touch change only when the caller asks for them.
"""

from __future__ import annotations

import re
from types import MappingProxyType

# Pixel 7-class phone, the DevTools "Mobile" default.
MOBILE_DEFAULT = MappingProxyType(
    {"width": 412, "height": 839, "device_scale_factor": 2.625, "max_touch_points": 5}
)

ANDROID_USER_AGENT_TEMPLATE = (
    "Mozilla/5.0 (Linux; Android 10; K) AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/{major}.0.0.0 Mobile Safari/537.36"
)

# The Android half of Playwright's calculateUserAgentMetadata. ``brands`` and
# ``fullVersion`` come from the running browser, never from a guessed table.
MOBILE_USER_AGENT_METADATA = MappingProxyType(
    {"platform": "Android", "platformVersion": "10", "architecture": "", "model": "K", "mobile": True}
)

# What a runtime re-reads from the page to prove an override took effect, and what
# it may only report. ``inner_width`` depends on the page's viewport meta tag and
# ``pointer_coarse`` on the host, so neither can decide whether we succeeded.
EMULATION_VERIFIED_FACTS = ("device_pixel_ratio", "screen_width", "user_agent", "max_touch_points")
EMULATION_OBSERVED_ONLY_FACTS = ("inner_width", "pointer_coarse")

_CHROME_MAJOR_PATTERN = re.compile(r"(?:Chrome|HeadlessChrome)/(\d{1,4})")
_LEADING_MAJOR_PATTERN = re.compile(r"^(\d{1,4})")


def chrome_major_version(value: object) -> str | None:
    """Read the Chrome major version from a product string or a bare version.

    Isolated reads it from ``Browser.getVersion``; Electron reads
    ``process.versions.chrome``. Both are the browser telling us what it is,
    which is the only honest source for a user agent that claims to be it.
    """

    text = str(value or "").strip()
    if not text:
        return None
    match = _CHROME_MAJOR_PATTERN.search(text) or _LEADING_MAJOR_PATTERN.match(text)
    return match.group(1) if match else None


def android_mobile_user_agent(chrome_major: object) -> str | None:
    major = chrome_major_version(chrome_major)
    return ANDROID_USER_AGENT_TEMPLATE.format(major=major) if major else None


def mobile_user_agent_metadata(
    *,
    brands: object = None,
    full_version: object = None,
) -> dict[str, object]:
    """UA-CH metadata for the Android bundle, keeping the browser's own brands."""

    metadata: dict[str, object] = dict(MOBILE_USER_AGENT_METADATA)
    if isinstance(brands, list) and brands:
        metadata["brands"] = [dict(brand) for brand in brands if isinstance(brand, dict)]
    version = str(full_version or "").strip()
    if version:
        metadata["fullVersion"] = version
    return metadata


__all__ = [
    "ANDROID_USER_AGENT_TEMPLATE",
    "EMULATION_OBSERVED_ONLY_FACTS",
    "EMULATION_VERIFIED_FACTS",
    "MOBILE_DEFAULT",
    "MOBILE_USER_AGENT_METADATA",
    "android_mobile_user_agent",
    "chrome_major_version",
    "mobile_user_agent_metadata",
]
