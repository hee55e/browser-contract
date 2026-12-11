"""Device emulation work for the Browser-Use runtime, kept out of the feature shell.

The feature class owns one admitted CDP target and the observation buffers; how a
phone is assembled and how the result is verified is its own job, with the shared
constants in ``browser_contract/contracts/browser/emulation.py`` as the single owner.
"""

from __future__ import annotations

import json
import logging
import re
from collections.abc import Awaitable, Callable, Mapping

from browser_contract.contracts.browser.emulation import (
    EMULATION_OBSERVED_ONLY_FACTS,
    EMULATION_VERIFIED_FACTS,
    MOBILE_DEFAULT,
    android_mobile_user_agent,
    chrome_major_version,
    mobile_user_agent_metadata,
)

logger = logging.getLogger(__name__)

Send = Callable[[str, dict[str, object]], Awaitable[object]]

# Judged facts a page can measure exactly; inner_width/pointer_coarse are reported
# as observations, because a page without a viewport meta tag legitimately differs.
# The fact names are contract C5: Desktop's automationFeatures.ts reads the same
# six names out of its own probe, so one result shape crosses all three runtimes.
EMULATION_PROBE = (
    "JSON.stringify({device_pixel_ratio: window.devicePixelRatio, screen_width: screen.width,"
    " user_agent: navigator.userAgent, max_touch_points: navigator.maxTouchPoints,"
    " inner_width: window.innerWidth,"
    " pointer_coarse: (window.matchMedia && matchMedia('(pointer: coarse)').matches) || false})"
)
_OBSERVED_KEYS = (*EMULATION_VERIFIED_FACTS, *EMULATION_OBSERVED_ONLY_FACTS)


async def read_emulation_state(send: Send, target_id: str) -> dict[str, object] | None:
    """Ask the page what it actually is, after the override was acknowledged."""
    try:
        response = await send("Runtime.evaluate", {"expression": EMULATION_PROBE, "returnByValue": True})
    except Exception as exc:
        logger.debug("Emulation verification probe failed on %s: %s", target_id, exc)
        return None
    result = response.get("result") if isinstance(response, dict) else None
    value = result.get("value") if isinstance(result, dict) else None
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except ValueError as exc:
            logger.debug("Emulation verification probe returned unparsable JSON on %s: %s", target_id, exc)
            return None
    return value if isinstance(value, dict) else None


#: The browser's own UA-CH identity, read before an override replaces it. A modern site
#: reads ``navigator.userAgentData`` and not the string, so ``mobile: true`` that leaves
#: it empty is a phone no site believes in. The property exists in secure contexts only
#: (localhost counts, plain http does not), so "not readable" is a real answer here.
USER_AGENT_BRANDS_PROBE = (
    "JSON.stringify((() => { const data = navigator.userAgentData;"
    " if (!data || !Array.isArray(data.brands)) return {readable: false};"
    " return {readable: true, brands: data.brands.map((entry) => ({brand: String(entry.brand),"
    " version: String(entry.version)}))}; })())"
)

#: Where the brands in ``userAgentMetadata`` came from; never a table of our own.
BRANDS_FROM_PAGE = "page_user_agent_data"
BRANDS_FROM_BROWSER_VERSION = "browser_version"
BRANDS_UNAVAILABLE = "unavailable"

_FULL_VERSION_PATTERN = re.compile(r"(?:Chrome|HeadlessChrome)/(\d[\d.]*)")


def chrome_full_version(product: object) -> str | None:
    """The full version out of ``Browser.getVersion``'s product, e.g. ``151.0.7049.114``."""
    match = _FULL_VERSION_PATTERN.search(str(product or ""))
    return match.group(1) if match else None


def _brand_list(value: object) -> list[dict[str, str]]:
    """Only entries the browser actually named; anything half-formed is dropped."""
    if not isinstance(value, list):
        return []
    brands: list[dict[str, str]] = []
    for entry in value:
        if not isinstance(entry, Mapping):
            continue
        brand, version = entry.get("brand"), entry.get("version")
        if isinstance(brand, str) and brand.strip() and isinstance(version, str) and version.strip():
            brands.append({"brand": brand, "version": version})
    return brands


async def read_user_agent_brands(send: Send, target_id: str) -> list[dict[str, str]] | None:
    """What the page reports as its UA-CH brands, or None when it cannot report them."""
    try:
        response = await send("Runtime.evaluate", {"expression": USER_AGENT_BRANDS_PROBE, "returnByValue": True})
    except Exception as exc:
        logger.debug("UA-CH brands probe failed on %s: %s", target_id, exc)
        return None
    result = response.get("result") if isinstance(response, dict) else None
    value = result.get("value") if isinstance(result, dict) else None
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except ValueError as exc:
            logger.debug("UA-CH brands probe returned unparsable JSON on %s: %s", target_id, exc)
            return None
    if not isinstance(value, Mapping) or value.get("readable") is not True:
        return None
    return _brand_list(value.get("brands"))


async def read_user_agent_baseline(send: Send, target_id: str) -> dict[str, object]:
    """Contract C5's baseline half of UA-CH: the brands and full version to carry over.

    The page is asked first, because those are the brands this browser really sends.
    A page that cannot answer (an insecure origin, a blank tab) falls back to the one
    brand ``Browser.getVersion`` proves - ``Chromium`` at the running major version -
    and never to a table of versions of our own.
    """
    baseline: dict[str, object] = {}
    brands = await read_user_agent_brands(send, target_id)
    product = await chrome_product(send, target_id)
    if brands:
        baseline["brands"] = brands
        baseline["brands_source"] = BRANDS_FROM_PAGE
    else:
        major = chrome_major_version(product)
        if major is not None:
            baseline["brands"] = [{"brand": "Chromium", "version": major}]
            baseline["brands_source"] = BRANDS_FROM_BROWSER_VERSION
    full_version = chrome_full_version(product)
    if full_version is not None:
        baseline["user_agent_full_version"] = full_version
    return baseline


async def observe_user_agent_metadata(
    send: Send, target_id: str, metadata: object, *, source: str,
) -> dict[str, object]:
    """Re-read the brands after the override, and say plainly what the page reports.

    This is an observation, not a pass/fail fact: ``navigator.userAgentData`` is absent
    on an insecure origin, and "the page never said so" is not "the page said no". The
    four judged facts in ``verify_emulation`` still decide whether the call succeeded.
    """
    sent = _brand_list(metadata.get("brands") if isinstance(metadata, Mapping) else None)
    observed = await read_user_agent_brands(send, target_id)
    report: dict[str, object] = {"brands_sent": sent, "brands_source": source}
    if observed is None:
        report["brands_observed"] = "unobservable"
        report["verification"] = "unobservable"
        return report
    report["brands_observed"] = observed
    seen = {(entry["brand"], entry["version"]) for entry in observed}
    wanted = {(entry["brand"], entry["version"]) for entry in sent}
    report["verification"] = "observed" if wanted and wanted <= seen else "unverified"
    return report


async def chrome_product(send: Send, target_id: str) -> str | None:
    """The running browser's own version, not a guessed table."""
    try:
        version = await send("Browser.getVersion", {})
    except Exception as exc:
        logger.debug("Browser.getVersion is unavailable on %s: %s", target_id, exc)
        return None
    if not isinstance(version, dict):
        return None
    product = version.get("product") or version.get("userAgent")
    return str(product) if product else None


async def mobile_bundle_overrides(
    send: Send,
    target_id: str,
    command: dict[str, object],
    baseline: dict[str, object],
) -> tuple[dict[str, object], list[str], dict[str, object] | None]:
    """Decision D7: in a disposable browser, ``mobile`` is the whole device.

    Explicit fields always win; the bundle only fills in what the caller did not
    name, so ``mobile=true`` with a size is still that size. The third return
    value is a failure to report instead of guessing a user agent.
    """

    bundle: dict[str, object] = {}
    effects: list[str] = []
    if "width" not in command:
        bundle["metrics"] = {
            "width": MOBILE_DEFAULT["width"],
            "height": MOBILE_DEFAULT["height"],
            "device_scale_factor": command.get("device_scale_factor", MOBILE_DEFAULT["device_scale_factor"]),
            "mobile": True,
        }
        effects.append("viewport_set_to_phone_default")
    if "touch" not in command:
        bundle["touch"] = True
        bundle["max_touch_points"] = MOBILE_DEFAULT["max_touch_points"]
        effects.append("touch_enabled")
    if command.get("user_agent") is None:
        user_agent = android_mobile_user_agent(await chrome_product(send, target_id))
        if user_agent is None:
            return {}, [], {
                "success": False,
                "error_code": "browser_emulation_version_unavailable",
                "error": (
                    "The browser did not report its Chrome version, so an Android user agent matching it "
                    "cannot be built; pass user_agent explicitly, or use mobile with a size only"
                ),
                "sideEffectStarted": False,
            }
        brands = baseline.get("brands")
        bundle["user_agent"] = user_agent
        bundle["user_agent_metadata"] = mobile_user_agent_metadata(
            brands=brands if isinstance(brands, list) else None,
            full_version=baseline.get("user_agent_full_version"),
        )
        effects.append("user_agent_set_to_android")
    return bundle, effects, None


def fact_matches(wanted: object, actual: object) -> bool:
    """Device pixel ratio is fractional (2.625), so numbers compare with a tolerance.

    Identical to Desktop ``factMatches``: a fact the probe did not report is not a
    match, because "the page never said so" is not "the page said yes".
    """
    if isinstance(wanted, (int, float)) and not isinstance(wanted, bool):
        return isinstance(actual, (int, float)) and not isinstance(actual, bool) and abs(float(wanted) - float(actual)) <= 0.01
    return actual == wanted


def verify_emulation(expected: dict[str, object], observed: dict[str, object] | None) -> dict[str, object]:
    """Judge on what a page can measure exactly; report the rest as observation.

    ``verified`` names what the page actually confirmed, so ``verification:
    "observed"`` never reads as "everything was checked". A probe that could not
    be read is only a failure when there was something to prove: turning touch or
    an override off hands the device's own values back, and those are not ours to
    predict.
    """
    reported = {key: (observed or {}).get(key, "unobservable") for key in _OBSERVED_KEYS}
    wanted = [key for key in EMULATION_VERIFIED_FACTS if key in expected]
    if observed is None:
        return {"verification": "unobservable", "observed": reported, "verified": [], "unverified": list(wanted)}
    unverified = [key for key in wanted if not fact_matches(expected[key], observed.get(key))]
    verified = [key for key in wanted if key not in unverified]
    if unverified:
        return {"verification": "unverified", "observed": reported, "verified": verified, "unverified": unverified}
    return {"verification": "observed", "observed": reported, "verified": verified, "unverified": []}


__all__ = [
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
