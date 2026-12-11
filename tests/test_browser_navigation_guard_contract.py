from __future__ import annotations

import pytest

from browser_contract.contracts.browser import (
    BrowserActionKind,
    BrowserActionRequest,
    BrowserPolicyContract,
    BrowserRuntimeMode,
    BrowserSessionContract,
    BrowserTransport,
    SurfaceAttachmentMode,
)
from browser_contract.services.browser.navigation_guard import (
    BrowserNavigationGuardViolation,
    assert_browser_navigation_allowed,
    assert_browser_navigation_final_url_allowed,
    assert_browser_navigation_route_allowed,
    evaluate_browser_navigation_route_request,
    resolve_browser_navigation_addresses,
)
from browser_contract.services.browser.policy import BrowserPolicyEvaluator


def _session() -> BrowserSessionContract:
    return BrowserSessionContract(
        browser_session_id="browser:test",
        surface_session_id="surface:test",
        runtime_mode=BrowserRuntimeMode.CHROMIUM_ATTACHED,
        transport=BrowserTransport.ELECTRON_WEBSOCKET,
        attachment=SurfaceAttachmentMode.VISIBLE,
        is_connected=True,
    )


@pytest.mark.parametrize(
    "url",
    [
        "https://example.com/path",
        "http://example.com/path",
        "about:blank",
        "data:text/html,%3Cbutton%3Eok%3C/button%3E",
        "data:text/html;base64,PGJ1dHRvbj5vazwvYnV0dG9uPg==",
        "data:text/plain,hello",
        "data:image/svg+xml,%3Csvg%3E%3C/svg%3E",
        "data:application/json,%7B%22ok%22%3Atrue%7D",
        "data:,hello",
        "file:///tmp/index.html",
        "file://localhost/tmp/index.html",
        "http://localhost:3000/app",
        "https://app.localhost/admin",
        "http://127.0.0.1:8000",
        "http://[::1]/",
        "http://10.20.30.40:8080/app",
        "http://172.25.224.1:18765/fixture",
        "http://192.168.1.10/"
    ],
)
def test_browser_navigation_guard_allows_safe_navigation_targets(url: str) -> None:
    assert_browser_navigation_allowed(url, BrowserPolicyContract())


@pytest.mark.parametrize(
    ("url", "reason"),
    [
        ("javascript:alert(1)", "unsupported_scheme"),
        ("data:text/html", "malformed_data_url"),
        ("file://fileserver/share/index.html", "remote_file_authority"),
        ("http://169.254.169.254/latest/meta-data", "private_or_local_ip"),
        ("http://192.0.2.1/", "private_or_local_ip"),
        ("http://metadata.google.internal/", "metadata_hostname"),
    ],
)
def test_browser_navigation_guard_blocks_unsafe_navigation_targets(url: str, reason: str) -> None:
    with pytest.raises(BrowserNavigationGuardViolation) as exc_info:
        assert_browser_navigation_allowed(url, BrowserPolicyContract())

    assert exc_info.value.error_code == "browser_navigation_guard_blocked"
    assert exc_info.value.reason == reason
    assert exc_info.value.to_payload()["url"] == url


def test_browser_navigation_guard_blocks_oversized_data_url() -> None:
    oversized = "data:text/html," + ("a" * (2 * 1024 * 1024))

    with pytest.raises(BrowserNavigationGuardViolation) as exc_info:
        assert_browser_navigation_allowed(oversized, BrowserPolicyContract())

    assert exc_info.value.reason == "data_url_too_large"
    assert exc_info.value.to_payload()["max_length"] == str(2 * 1024 * 1024)


def test_browser_navigation_guard_allows_data_route_request_without_mime_gate() -> None:
    decision = evaluate_browser_navigation_route_request(
        "data:image/svg+xml,%3Csvg%3E%3C/svg%3E",
        BrowserPolicyContract(),
        resource_type="document",
        is_main_frame=False,
        request_id="req-data",
        frame_id="frame-child",
    )

    assert decision.allowed is True
    assert decision.reason == "allowed"
    assert decision.to_payload()["request_id"] == "req-data"
    assert decision.to_payload()["frame_id"] == "frame-child"


def test_browser_navigation_guard_blocks_private_resolved_dns_result() -> None:
    with pytest.raises(BrowserNavigationGuardViolation) as exc_info:
        assert_browser_navigation_allowed(
            "https://internal.example.test/app",
            BrowserPolicyContract(),
            resolved_ips=["10.0.0.5"],
        )

    assert exc_info.value.reason == "dns_private_or_local_ip"
    assert exc_info.value.to_payload()["resolved_ip"] == "10.0.0.5"


@pytest.mark.asyncio
@pytest.mark.parametrize("address", ["169.254.169.254", "::1", "fc00::1", "fe80::1"])
async def test_browser_navigation_dns_preflight_blocks_private_link_local_and_ipv6_answers(address: str) -> None:
    async def resolver(_hostname: str, _port: int):
        return [address]

    with pytest.raises(BrowserNavigationGuardViolation) as exc_info:
        await resolve_browser_navigation_addresses(
            "https://public-looking.example.test/app",
            resolver=resolver,
        )

    assert exc_info.value.reason == "dns_private_or_local_ip"


@pytest.mark.asyncio
async def test_browser_navigation_dns_preflight_fails_closed_on_resolution_error() -> None:
    async def resolver(_hostname: str, _port: int):
        raise OSError("dns unavailable")

    with pytest.raises(BrowserNavigationGuardViolation) as exc_info:
        await resolve_browser_navigation_addresses(
            "https://unresolved.example.test/app",
            resolver=resolver,
        )

    assert exc_info.value.reason == "dns_resolution_failed"


def test_browser_navigation_guard_allows_loopback_dns_result_for_localhost() -> None:
    assert_browser_navigation_allowed(
        "https://localhost:3000/app",
        BrowserPolicyContract(),
        resolved_ips=["127.0.0.1"],
    )


@pytest.mark.asyncio
async def test_browser_navigation_guard_recognizes_decimal_ipv4_shorthand_loopback_without_dns() -> None:
    async def unexpected_resolver(_hostname: str, _port: int):
        raise AssertionError("127.1 must be parsed as a loopback literal before DNS")

    resolved = await resolve_browser_navigation_addresses(
        "http://127.1:18765/fixture",
        resolver=unexpected_resolver,
        allow_local_targets=True,
    )

    assert resolved == ("127.0.0.1",)
    assert_browser_navigation_allowed(
        "http://127.1:18765/fixture",
        BrowserPolicyContract(),
        resolved_ips=resolved,
    )


@pytest.mark.asyncio
async def test_browser_navigation_guard_decimal_ipv4_shorthand_allows_explicit_rfc1918_top_level_target() -> None:
    async def unexpected_resolver(_hostname: str, _port: int):
        raise AssertionError("172.25.224 must be parsed as an IPv4 literal before DNS")

    resolved = await resolve_browser_navigation_addresses(
        "http://172.25.224/",
        resolver=unexpected_resolver,
        allow_local_targets=True,
    )

    assert resolved == ("172.25.0.224",)
    assert_browser_navigation_allowed(
        "http://172.25.224/",
        BrowserPolicyContract(),
        resolved_ips=resolved,
    )


def test_browser_navigation_guard_blocks_local_targets_when_context_disallows_them() -> None:
    with pytest.raises(BrowserNavigationGuardViolation) as file_exc:
        assert_browser_navigation_allowed(
            "file:///tmp/index.html",
            BrowserPolicyContract(),
            allow_local_targets=False,
        )
    with pytest.raises(BrowserNavigationGuardViolation) as host_exc:
        assert_browser_navigation_allowed(
            "http://localhost:3000/app",
            BrowserPolicyContract(),
            allow_local_targets=False,
        )
    with pytest.raises(BrowserNavigationGuardViolation) as ip_exc:
        assert_browser_navigation_allowed(
            "http://127.0.0.1:8000",
            BrowserPolicyContract(),
            allow_local_targets=False,
        )

    assert file_exc.value.reason == "local_file_url"
    assert host_exc.value.reason == "localhost_hostname"
    assert ip_exc.value.reason == "private_or_local_ip"



def test_browser_navigation_guard_blocks_rfc1918_literal_outside_trusted_top_level_context() -> None:
    with pytest.raises(BrowserNavigationGuardViolation) as exc_info:
        assert_browser_navigation_allowed(
            "http://172.25.224.1:18765/fixture",
            BrowserPolicyContract(),
            resolved_ips=["172.25.224.1"],
            allow_local_targets=False,
        )

    assert exc_info.value.reason == "private_or_local_ip"


def test_browser_navigation_guard_blocks_unsafe_final_url_after_redirect() -> None:
    with pytest.raises(BrowserNavigationGuardViolation) as exc_info:
        assert_browser_navigation_final_url_allowed(
            "https://example.com/start",
            "http://169.254.169.254/latest/meta-data",
            BrowserPolicyContract(),
        )

    assert exc_info.value.reason == "final_url_private_or_local_ip"
    assert exc_info.value.to_payload()["requested_url"] == "https://example.com/start"
    assert exc_info.value.to_payload()["url"] == "http://169.254.169.254/latest/meta-data"


def test_browser_navigation_guard_blocks_unsafe_redirect_chain_target() -> None:
    with pytest.raises(BrowserNavigationGuardViolation) as exc_info:
        assert_browser_navigation_final_url_allowed(
            "https://example.com/start",
            "https://example.com/final",
            BrowserPolicyContract(),
            redirect_chain=["http://127.0.0.1:8000/intermediate"],
        )

    assert exc_info.value.reason == "redirect_chain_private_or_local_ip"
    assert exc_info.value.to_payload()["redirect_index"] == "1"
    assert exc_info.value.to_payload()["requested_url"] == "https://example.com/start"


def test_browser_navigation_guard_allows_safe_final_url_after_redirect() -> None:
    assert_browser_navigation_final_url_allowed(
        "https://example.com/start",
        "https://example.org/final",
        BrowserPolicyContract(),
        redirect_chain=["https://example.net/intermediate"],
    )


def test_browser_navigation_guard_blocks_unsafe_route_subframe_request() -> None:
    decision = evaluate_browser_navigation_route_request(
        "http://127.0.0.1:8000/frame",
        BrowserPolicyContract(),
        resource_type="document",
        is_main_frame=False,
        request_id="req-1",
        frame_id="frame-2",
    )

    assert decision.allowed is False
    assert decision.reason == "route_private_or_local_ip"
    assert decision.to_payload()["resource_type"] == "document"
    assert decision.to_payload()["is_main_frame"] == "false"
    assert decision.to_payload()["request_id"] == "req-1"
    assert decision.to_payload()["frame_id"] == "frame-2"


def test_browser_navigation_guard_route_assertion_raises_canonical_violation() -> None:
    with pytest.raises(BrowserNavigationGuardViolation) as exc_info:
        assert_browser_navigation_route_allowed(
            "https://metadata.google.internal/computeMetadata/v1/",
            BrowserPolicyContract(),
            resource_type="document",
            is_main_frame=True,
        )

    assert exc_info.value.reason == "route_metadata_hostname"
    assert exc_info.value.to_payload()["resource_type"] == "document"
    assert exc_info.value.to_payload()["is_main_frame"] == "true"


def test_browser_navigation_guard_route_allows_safe_subresource_request() -> None:
    decision = evaluate_browser_navigation_route_request(
        "https://static.example.com/app.js",
        BrowserPolicyContract(),
        resource_type="script",
        is_main_frame=False,
    )

    assert decision.allowed is True
    assert decision.reason == "allowed"
    assert decision.to_payload()["resource_type"] == "script"
    assert decision.to_payload()["is_main_frame"] == "false"


def test_browser_navigation_guard_route_allows_local_subresource_only_for_explicit_local_navigation_context() -> None:
    blocked = evaluate_browser_navigation_route_request(
        "file:///tmp/app.css",
        BrowserPolicyContract(),
        resource_type="stylesheet",
        is_main_frame=False,
        allow_local_targets=False,
    )
    allowed = evaluate_browser_navigation_route_request(
        "file:///tmp/app.css",
        BrowserPolicyContract(),
        resource_type="stylesheet",
        is_main_frame=False,
        allow_local_targets=True,
    )

    assert blocked.allowed is False
    assert blocked.reason == "route_local_file_url"
    assert allowed.allowed is True
    assert allowed.reason == "allowed"


def test_browser_navigation_guard_route_blocks_loopback_subresource_without_local_navigation_context() -> None:
    decision = evaluate_browser_navigation_route_request(
        "http://127.0.0.1:3000/app.js",
        BrowserPolicyContract(),
        resource_type="script",
        is_main_frame=False,
        allow_local_targets=False,
    )

    assert decision.allowed is False
    assert decision.reason == "route_private_or_local_ip"



def test_browser_navigation_guard_route_allows_rfc1918_only_for_explicit_top_level_navigation_context() -> None:
    blocked = evaluate_browser_navigation_route_request(
        "http://172.25.224.1:18765/app.js",
        BrowserPolicyContract(),
        resource_type="script",
        is_main_frame=False,
        resolved_ips=["172.25.224.1"],
        allow_local_targets=False,
    )
    allowed = evaluate_browser_navigation_route_request(
        "http://172.25.224.1:18765/app.js",
        BrowserPolicyContract(),
        resource_type="script",
        is_main_frame=True,
        resolved_ips=["172.25.224.1"],
        allow_local_targets=True,
    )

    assert blocked.allowed is False
    assert blocked.reason == "route_private_or_local_ip"
    assert allowed.allowed is True
    assert allowed.reason == "allowed"


def test_browser_navigation_guard_preserves_policy_disabled_error_code() -> None:
    with pytest.raises(BrowserNavigationGuardViolation) as exc_info:
        assert_browser_navigation_allowed("https://example.com", BrowserPolicyContract(allows_navigation=False))

    assert exc_info.value.reason == "policy_navigation_disabled"
    assert str(exc_info.value) == "Browser navigation is disabled by policy"


def test_browser_navigation_guard_blocks_local_file_only_when_policy_explicitly_disables_it() -> None:
    assert_browser_navigation_allowed("file:///tmp/index.html", BrowserPolicyContract())

    with pytest.raises(BrowserNavigationGuardViolation) as exc_info:
        assert_browser_navigation_allowed(
            "file:///tmp/index.html",
            BrowserPolicyContract(allows_file_url_navigation=False),
        )

    assert exc_info.value.reason == "policy_file_url_navigation_disabled"
    assert str(exc_info.value) == "Browser navigation blocked file URL by policy"


def test_browser_navigation_guard_route_uses_file_url_policy_gate() -> None:
    default_decision = evaluate_browser_navigation_route_request(
        "file:///tmp/app.css",
        BrowserPolicyContract(),
        resource_type="stylesheet",
        is_main_frame=False,
        allow_local_targets=True,
    )
    blocked_decision = evaluate_browser_navigation_route_request(
        "file:///tmp/app.css",
        BrowserPolicyContract(allows_file_url_navigation=False),
        resource_type="stylesheet",
        is_main_frame=False,
        allow_local_targets=True,
    )

    assert default_decision.allowed is True
    assert blocked_decision.allowed is False
    assert blocked_decision.reason == "route_policy_file_url_navigation_disabled"


def test_browser_policy_evaluator_allows_local_development_action_requests() -> None:
    request = BrowserActionRequest(kind=BrowserActionKind.NAVIGATE, url="http://127.0.0.1:8000")

    BrowserPolicyEvaluator.assert_action_allowed(BrowserPolicyContract(), request, _session())


def test_browser_policy_evaluator_applies_navigation_guard_to_tab_new_url() -> None:
    request = BrowserActionRequest(kind=BrowserActionKind.TAB_NEW, url="http://169.254.169.254/latest/meta-data")

    with pytest.raises(BrowserNavigationGuardViolation) as exc_info:
        BrowserPolicyEvaluator.assert_action_allowed(BrowserPolicyContract(), request, _session())

    assert exc_info.value.reason == "private_or_local_ip"


def test_browser_policy_evaluator_allows_native_open_local_file_command() -> None:
    BrowserPolicyEvaluator.assert_native_command_allowed(
        "open",
        {"url": "file:///tmp/index.html"},
        BrowserPolicyContract(),
        _session(),
    )


def test_browser_policy_evaluator_blocks_native_open_local_file_when_policy_disables_it() -> None:
    with pytest.raises(BrowserNavigationGuardViolation) as exc_info:
        BrowserPolicyEvaluator.assert_native_command_allowed(
            "open",
            {"url": "file:///tmp/index.html"},
            BrowserPolicyContract(allows_file_url_navigation=False),
            _session(),
        )

    assert exc_info.value.reason == "policy_file_url_navigation_disabled"
