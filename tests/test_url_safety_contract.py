"""URL admission contracts, exercised without a socket.

Every test here injects a resolver. That is the point of the module's design: the
admission decision is a pure function of the URL and the addresses its host
resolves to, so the entire matrix — blocked ranges, credential-bearing URLs, bad
schemes, unresolvable hosts, rebinding — is covered without a live network and
without a sandbox.

The one test that does not inject a resolver uses a literal IP, which never
reaches a resolver at all.
"""

from __future__ import annotations

import ipaddress

import pytest

from browser_contract.url_safety import (
    ALLOWED_HTTP_SCHEMES,
    BLOCKED_HOSTNAMES,
    is_blocked_network_address,
    resolve_public_host_addresses,
    validate_public_http_url,
)

PUBLIC = "93.184.216.34"


def _resolver(*addresses: str):
    """A resolver that always answers with the given addresses."""

    async def resolve(hostname: str, port: int):
        return list(addresses)

    return resolve


def _raising_resolver(exc: BaseException):
    async def resolve(hostname: str, port: int):
        raise exc

    return resolve


# --------------------------------------------------------------------------
# Address classification
# --------------------------------------------------------------------------


@pytest.mark.parametrize(
    "address",
    [
        "127.0.0.1",
        "10.0.0.5",
        "172.16.3.4",
        "192.168.1.1",
        "169.254.169.254",
        "0.0.0.0",
        "255.255.255.255",
        "224.0.0.1",
        "::1",
        "fe80::1",
        "fc00::1",
        "::",
    ],
)
def test_non_public_addresses_are_blocked(address: str) -> None:
    assert is_blocked_network_address(ipaddress.ip_address(address)) is True


@pytest.mark.parametrize("address", [PUBLIC, "8.8.8.8", "1.1.1.1", "2606:4700:4700::1111"])
def test_public_addresses_are_allowed(address: str) -> None:
    assert is_blocked_network_address(ipaddress.ip_address(address)) is False


def test_an_ipv4_mapped_ipv6_loopback_is_blocked() -> None:
    """``::ffff:127.0.0.1`` is loopback wearing an IPv6 costume.

    Checking only the IPv6 properties would let it through, which is why the
    mapped address is unwrapped before the test.
    """

    assert is_blocked_network_address(ipaddress.ip_address("::ffff:127.0.0.1")) is True
    assert is_blocked_network_address(ipaddress.ip_address("::ffff:10.0.0.1")) is True


def test_an_ipv4_mapped_ipv6_public_address_is_allowed() -> None:
    assert is_blocked_network_address(ipaddress.ip_address("::ffff:93.184.216.34")) is False


# --------------------------------------------------------------------------
# Host resolution
# --------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_a_public_resolution_is_admitted_and_reports_its_addresses() -> None:
    result = await resolve_public_host_addresses("example.test", 443, resolver=_resolver(PUBLIC))

    assert result.ok is True
    assert result.resolved_addresses == (PUBLIC,)
    assert result.error_code is None


@pytest.mark.asyncio
async def test_a_private_resolution_is_refused_and_names_the_blocked_address() -> None:
    result = await resolve_public_host_addresses("example.test", 443, resolver=_resolver("127.0.0.1"))

    assert result.ok is False
    assert result.error_code == "blocked_private_url"
    assert result.detail is not None
    assert result.detail["blocked_addresses"] == ["127.0.0.1"]


@pytest.mark.asyncio
async def test_one_private_answer_among_public_ones_is_refused() -> None:
    """Every answer must be public; accepting the public half is how rebinding wins.

    A host that answers with both a public and a loopback address gives the caller
    no way to choose which one a connection will use.
    """

    result = await resolve_public_host_addresses("example.test", 443, resolver=_resolver(PUBLIC, "10.0.0.5"))

    assert result.ok is False
    assert result.error_code == "blocked_private_url"


@pytest.mark.asyncio
async def test_duplicate_answers_are_collapsed() -> None:
    result = await resolve_public_host_addresses("example.test", 443, resolver=_resolver(PUBLIC, PUBLIC))

    assert result.resolved_addresses == (PUBLIC,)


@pytest.mark.asyncio
async def test_getaddrinfo_shaped_records_are_understood() -> None:
    """A resolver may return real ``getaddrinfo`` tuples, not just strings."""

    async def resolve(hostname: str, port: int):
        return [(2, 1, 6, "", (PUBLIC, 443))]

    result = await resolve_public_host_addresses("example.test", 443, resolver=resolve)

    assert result.ok is True
    assert result.resolved_addresses == (PUBLIC,)


@pytest.mark.asyncio
async def test_a_resolver_returning_junk_is_refused_rather_than_crashing() -> None:
    async def resolve(hostname: str, port: int):
        return ["not-an-ip", None, ""]

    result = await resolve_public_host_addresses("example.test", 443, resolver=resolve)

    assert result.ok is False
    assert result.error_code == "url_dns_resolution_failed"


@pytest.mark.asyncio
async def test_an_empty_answer_is_a_resolution_failure() -> None:
    result = await resolve_public_host_addresses("example.test", 443, resolver=_resolver())

    assert result.ok is False
    assert result.error_code == "url_dns_resolution_failed"


@pytest.mark.asyncio
async def test_a_raising_resolver_is_a_resolution_failure_naming_the_exception_type() -> None:
    result = await resolve_public_host_addresses("example.test", 443, resolver=_raising_resolver(OSError("down")))

    assert result.ok is False
    assert result.error_code == "url_dns_resolution_failed"
    assert result.detail is not None
    assert result.detail["exception_type"] == "OSError"


@pytest.mark.asyncio
async def test_a_missing_hostname_is_refused() -> None:
    result = await resolve_public_host_addresses("", 443, resolver=_resolver(PUBLIC))

    assert result.ok is False
    assert result.error_code == "missing_url_host"


@pytest.mark.parametrize("hostname", ["localhost", "localhost.localdomain", "metadata.google.internal", "app.localhost"])
@pytest.mark.asyncio
async def test_local_and_metadata_hostnames_are_refused_by_name(hostname: str) -> None:
    """These are refused before resolution: resolving them is the thing being refused."""

    result = await resolve_public_host_addresses(hostname, 80, resolver=_resolver(PUBLIC))

    assert result.ok is False
    assert result.error_code == "blocked_private_url"


def test_the_blocked_hostname_set_is_the_documented_one() -> None:
    assert BLOCKED_HOSTNAMES == {"localhost", "localhost.localdomain", "metadata.google.internal"}


@pytest.mark.asyncio
async def test_a_literal_loopback_address_never_reaches_the_resolver() -> None:
    """A literal IP is classified directly, so no resolver is consulted."""

    async def must_not_run(hostname: str, port: int):
        raise AssertionError("resolver must not be consulted for a literal address")

    result = await resolve_public_host_addresses("127.0.0.1", 80, resolver=must_not_run)

    assert result.ok is False
    assert result.error_code == "blocked_private_url"


@pytest.mark.asyncio
async def test_a_literal_public_address_is_admitted_without_resolution() -> None:
    async def must_not_run(hostname: str, port: int):
        raise AssertionError("resolver must not be consulted for a literal address")

    result = await resolve_public_host_addresses(PUBLIC, 80, resolver=must_not_run)

    assert result.ok is True
    assert result.resolved_addresses == (PUBLIC,)


@pytest.mark.asyncio
async def test_a_scoped_ipv6_literal_is_still_classified() -> None:
    """The zone selects an interface, not a different destination."""

    result = await resolve_public_host_addresses("fe80::1%eth0", 80)

    assert result.ok is False
    assert result.error_code == "blocked_private_url"


@pytest.mark.asyncio
async def test_hostname_normalization_is_case_and_trailing_dot_insensitive() -> None:
    result = await resolve_public_host_addresses("LocalHost.", 80, resolver=_resolver(PUBLIC))

    assert result.ok is False
    assert result.error_code == "blocked_private_url"


# --------------------------------------------------------------------------
# Full URL validation
# --------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_a_public_https_url_is_admitted() -> None:
    result = await validate_public_http_url("https://example.test/path?q=1", resolver=_resolver(PUBLIC))

    assert result.ok is True
    assert result.url == "https://example.test/path?q=1"


@pytest.mark.asyncio
async def test_scheme_matching_is_case_insensitive() -> None:
    result = await validate_public_http_url("HTTP://Example.TEST/", resolver=_resolver(PUBLIC))

    assert result.ok is True


def test_the_allowed_scheme_set_is_http_and_https_only() -> None:
    assert ALLOWED_HTTP_SCHEMES == frozenset({"http", "https"})


@pytest.mark.parametrize(
    "url",
    ["file:///etc/passwd", "ftp://example.test/", "javascript:alert(1)", "data:text/html,<h1>x</h1>", "ws://example.test/"],
)
@pytest.mark.asyncio
async def test_non_http_schemes_are_refused(url: str) -> None:
    result = await validate_public_http_url(url, resolver=_resolver(PUBLIC))

    assert result.ok is False
    assert result.error_code == "blocked_url_scheme"


@pytest.mark.asyncio
async def test_embedded_credentials_are_refused() -> None:
    """A secret in a URL has already leaked to every layer that logs the URL."""

    result = await validate_public_http_url("http://user:pass@example.test/", resolver=_resolver(PUBLIC))

    assert result.ok is False
    assert result.error_code == "blocked_url_credentials"


@pytest.mark.asyncio
async def test_a_username_without_a_password_is_still_refused() -> None:
    result = await validate_public_http_url("http://user@example.test/", resolver=_resolver(PUBLIC))

    assert result.ok is False
    assert result.error_code == "blocked_url_credentials"


@pytest.mark.asyncio
async def test_an_empty_url_is_refused() -> None:
    result = await validate_public_http_url("")

    assert result.ok is False
    assert result.error_code == "missing_url"


@pytest.mark.asyncio
async def test_an_ipv6_loopback_url_is_refused() -> None:
    result = await validate_public_http_url("http://[::1]/")

    assert result.ok is False
    assert result.error_code == "blocked_private_url"


@pytest.mark.asyncio
async def test_a_private_host_url_is_refused_after_resolution() -> None:
    result = await validate_public_http_url("http://internal.test/", resolver=_resolver("192.168.0.10"))

    assert result.ok is False
    assert result.error_code == "blocked_private_url"


@pytest.mark.asyncio
async def test_the_default_port_follows_the_scheme() -> None:
    """An absent port resolves as 443 for https and 80 for http."""

    seen = []

    async def resolve(hostname: str, port: int):
        seen.append(port)
        return [PUBLIC]

    await validate_public_http_url("https://example.test/", resolver=resolve)
    await validate_public_http_url("http://example.test/", resolver=resolve)

    assert seen == [443, 80]


@pytest.mark.asyncio
async def test_an_explicit_port_is_preserved() -> None:
    seen = []

    async def resolve(hostname: str, port: int):
        seen.append(port)
        return [PUBLIC]

    await validate_public_http_url("https://example.test:8443/", resolver=resolve)

    assert seen == [8443]


@pytest.mark.asyncio
async def test_the_result_carries_the_original_url_for_the_error_report() -> None:
    result = await validate_public_http_url("http://internal.test/x", resolver=_resolver("10.1.2.3"))

    assert result.url == "http://internal.test/x"
