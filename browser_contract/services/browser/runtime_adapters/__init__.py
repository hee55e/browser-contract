"""Runtime adapter surfaces that are pure and browser-independent.

The emulation module maps a caller's device request onto the concrete emulation
parameters a runtime would apply, and it does so without holding a browser
handle. Adapters that drive a live browser are deliberately not part of this
package — they are the runtime, not the contract, and a contract layer that
shipped them would be asserting its own transport instead of the rules the
transport must obey.

The frame router is included because it is a pure protocol implementation: it
takes an injected ``send`` callable and never opens a connection itself.
"""

from __future__ import annotations

from .browser_use_emulation import (
    BRANDS_FROM_BROWSER_VERSION,
    BRANDS_FROM_PAGE,
    BRANDS_UNAVAILABLE,
    EMULATION_PROBE,
    USER_AGENT_BRANDS_PROBE,
    chrome_full_version,
    chrome_product,
    fact_matches,
    mobile_bundle_overrides,
    observe_user_agent_metadata,
    read_emulation_state,
    read_user_agent_baseline,
    read_user_agent_brands,
    verify_emulation,
)
from .browser_use_frames import BrowserUseFrameRouter

__all__ = [
    "BrowserUseFrameRouter",
    "BRANDS_FROM_BROWSER_VERSION",
    "BRANDS_FROM_PAGE",
    "BRANDS_UNAVAILABLE",
    "EMULATION_PROBE",
    "USER_AGENT_BRANDS_PROBE",
    "chrome_full_version",
    "chrome_product",
    "fact_matches",
    "mobile_bundle_overrides",
    "observe_user_agent_metadata",
    "read_emulation_state",
    "read_user_agent_baseline",
    "read_user_agent_brands",
    "verify_emulation",
]
