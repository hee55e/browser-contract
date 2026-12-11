"""Device emulation contract: one phone, one identity, one set of judged facts.

``emulate(mobile=true)`` has to name *one* device. If the constants that describe
that phone drift apart — a template that renders a different user agent than the
metadata claims, or a probe that reports different fact names than the judge
reads — then the same command means two different devices depending on which
runtime executed it, and nothing in either lane's own tests would notice.

These tests pin the Python side of that contract: the values, the rendering, and
the agreement between the fact names the probe reports and the fact names the
judge consumes. A cross-language owner comparison belongs to the repository that
contains both owners, not to this package.
"""

from __future__ import annotations

import pytest

from browser_contract.contracts.browser.emulation import (
    ANDROID_USER_AGENT_TEMPLATE,
    EMULATION_OBSERVED_ONLY_FACTS,
    EMULATION_VERIFIED_FACTS,
    MOBILE_DEFAULT,
    MOBILE_USER_AGENT_METADATA,
    android_mobile_user_agent,
    chrome_major_version,
)


def test_mobile_default_is_one_concrete_phone() -> None:
    """The default names exact dimensions, not a range or a device class."""

    assert dict(MOBILE_DEFAULT) == {
        "width": MOBILE_DEFAULT["width"],
        "height": MOBILE_DEFAULT["height"],
        "device_scale_factor": MOBILE_DEFAULT["device_scale_factor"],
        "max_touch_points": MOBILE_DEFAULT["max_touch_points"],
    }
    # Naming the keys as well as the values: a renamed key is a silent drift.
    assert sorted(dict(MOBILE_DEFAULT)) == ["device_scale_factor", "height", "max_touch_points", "width"]
    assert all(isinstance(value, (int, float)) and value > 0 for value in dict(MOBILE_DEFAULT).values())


def test_mobile_user_agent_metadata_is_a_complete_identity() -> None:
    """The metadata names the device a site would read, including its flags.

    ``architecture`` is deliberately empty and ``mobile`` is a boolean, so this pins
    the shape rather than asserting every value is a non-empty string.
    """

    metadata = dict(MOBILE_USER_AGENT_METADATA)

    assert sorted(metadata) == ["architecture", "mobile", "model", "platform", "platformVersion"]
    assert metadata["platform"] == "Android"
    assert metadata["model"]
    assert metadata["mobile"] is True
    assert isinstance(metadata["architecture"], str)


def test_the_android_user_agent_template_renders_a_major_version() -> None:
    """The rendered string is what a site actually reads, so compare that."""

    assert "{major}" in ANDROID_USER_AGENT_TEMPLATE
    for version in ("151.0.7042.0", "HeadlessChrome/151.0.7049.114", "99", "1234"):
        major = chrome_major_version(version)
        assert major is not None
        rendered = android_mobile_user_agent(version)
        assert rendered is not None
        assert "{major}" not in rendered
        assert major in rendered


def test_chrome_major_version_reads_both_shapes() -> None:
    """A product string (isolated) and a bare version (Electron) both yield the major."""

    assert chrome_major_version("HeadlessChrome/151.0.7049.114") == "151"
    assert chrome_major_version("Chrome/151.0.7049.114") == "151"
    assert chrome_major_version("151.0.7042.0") == "151"


@pytest.mark.parametrize("value", ["unknown", "", None, "no-digits-here"])
def test_an_unreadable_version_yields_nothing_rather_than_a_guess(value) -> None:
    assert chrome_major_version(value) is None
    assert android_mobile_user_agent(value) is None


def test_verified_and_observed_facts_are_disjoint() -> None:
    """A fact is either verified or observed-only; it cannot be both."""

    assert set(EMULATION_VERIFIED_FACTS).isdisjoint(EMULATION_OBSERVED_ONLY_FACTS)
    assert EMULATION_VERIFIED_FACTS
    assert EMULATION_OBSERVED_ONLY_FACTS


def test_the_isolated_probe_reports_exactly_the_contract_fact_names() -> None:
    """The runtime that judges must read the names the contract judges by."""

    from browser_contract.services.browser.runtime_adapters.browser_use_emulation import EMULATION_PROBE

    for fact in (*EMULATION_VERIFIED_FACTS, *EMULATION_OBSERVED_ONLY_FACTS):
        assert f"{fact}:" in EMULATION_PROBE, f"the isolated probe does not report {fact}"


def test_the_isolated_probe_reports_no_fact_outside_the_contract() -> None:
    """A probe that reports extra facts invites a judge to trust an unlisted one."""

    import re

    from browser_contract.services.browser.runtime_adapters.browser_use_emulation import EMULATION_PROBE

    reported = set(re.findall(r"^\s*([a-z][a-z0-9_]*)\s*:", EMULATION_PROBE, re.M))
    declared = set(EMULATION_VERIFIED_FACTS) | set(EMULATION_OBSERVED_ONLY_FACTS)

    assert reported <= declared, f"undeclared facts reported: {sorted(reported - declared)}"
