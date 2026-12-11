"""URL admission for browser navigation: decide before anything connects.

A browser navigation request is a request to make the process reach a host the
page chose. That makes the URL itself an attack surface: an ``http://`` URL
pointing at a loopback address, a link-local address, a cloud metadata endpoint,
or a hostname that resolves to any of those is a request to reach something the
caller was never granted.

This module answers one question and answers it without touching the network:
*given this URL, and given the addresses its host resolves to, may we proceed?*

The probe is injected
---------------------
Name resolution is the only part of the decision that needs the outside world,
so it is the only part that is injected. Every function here takes an optional
``resolver`` callable of shape ``(hostname, port) -> Iterable[address]``. The
default resolver is ``socket.getaddrinfo`` from the standard library, which
means this module has **no third-party dependencies at all** — not httpx, not
httpcore, not any HTTP client.

That is a deliberate boundary rather than a convenience. The admission logic is
pure: given a hostname and a set of answers, the verdict is a deterministic
function with no I/O. Tests exercise it by passing a resolver that returns a
literal address list, so the full matrix of blocked ranges, credential-bearing
URLs, bad schemes and unresolvable hosts is covered without a live socket and
without a network sandbox. A caller that wants connection-time pinning can
still supply its own resolver and act on ``resolved_addresses``.

What is deliberately not here
-----------------------------
The transport-level enforcement — a network backend that resolves once, checks
every answer, and then connects to the pinned address so a second lookup cannot
change the destination — is a property of a specific HTTP client. It is not part
of the admission decision and it is not in this package. This module gives a
caller the verified address set and a verdict; what the caller pins is the
caller's transport.
"""

from __future__ import annotations

import asyncio
import ipaddress
import socket
from collections.abc import Awaitable, Callable, Iterable
from dataclasses import dataclass
from urllib.parse import urlparse

__all__ = [
    "ALLOWED_HTTP_SCHEMES",
    "BLOCKED_HOSTNAMES",
    "AddressResolver",
    "NetworkUrlSafetyResult",
    "is_blocked_network_address",
    "resolve_public_host_addresses",
    "validate_public_http_url",
]

ALLOWED_HTTP_SCHEMES = frozenset({"http", "https"})

#: Hostnames that name the local machine or a cloud metadata service by name
#: rather than by address. They are refused before any resolution happens,
#: because resolving them is already the thing being refused.
BLOCKED_HOSTNAMES = frozenset({
    "localhost",
    "localhost.localdomain",
    "metadata.google.internal",
})

AddressResolver = Callable[[str, int], Awaitable[Iterable[object]]]


@dataclass(frozen=True, slots=True)
class NetworkUrlSafetyResult:
    """The verdict for one URL, plus the addresses it was based on.

    ``ok`` is the admission decision. ``resolved_addresses`` is the verified
    public address set, empty when nothing resolved or when the host was refused
    by name. ``error_code`` is a stable machine-readable reason; ``error`` is the
    sentence a caller may show.
    """

    ok: bool
    url: str
    error_code: str | None = None
    error: str | None = None
    detail: dict[str, object] | None = None
    resolved_addresses: tuple[str, ...] = ()


def is_blocked_network_address(address: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    """True when an address is not a public destination.

    The test is written as a union of the properties that make an address
    unreachable-from-outside on purpose, rather than as a list of CIDRs, so a
    range that is reserved by a future RFC is still caught by ``is_reserved``.

    IPv4-mapped IPv6 addresses are unwrapped first. ``::ffff:127.0.0.1`` is
    loopback wearing an IPv6 costume, and checking only the IPv6 properties
    would let it through.
    """

    mapped_ipv4 = getattr(address, "ipv4_mapped", None)
    if mapped_ipv4 is not None and is_blocked_network_address(mapped_ipv4):
        return True
    return bool(
        not address.is_global
        or address.is_private
        or address.is_loopback
        or address.is_link_local
        or address.is_reserved
        or address.is_multicast
        or address.is_unspecified
    )


def _normalize_hostname(raw_hostname: str | None) -> str:
    return str(raw_hostname or "").strip().lower().rstrip(".")


def _literal_addresses(hostname: str) -> tuple[str, ...] | None:
    """Return the address a literal IP hostname denotes, or None if it is a name.

    A scope suffix (``fe80::1%eth0``) is stripped: the zone selects an interface,
    not a different destination, and leaving it in makes ``ip_address`` raise.
    """

    try:
        return (str(ipaddress.ip_address(hostname.split("%", 1)[0])),)
    except ValueError:
        return None


async def _default_address_resolver(hostname: str, port: int) -> Iterable[object]:
    loop = asyncio.get_running_loop()
    return await loop.getaddrinfo(hostname, port, type=socket.SOCK_STREAM)


def _coerce_resolved_addresses(records: Iterable[object]) -> tuple[str, ...]:
    """Flatten resolver output into a de-duplicated tuple of IP strings.

    Accepts the shapes a resolver realistically returns — a bare string, a
    getaddrinfo 5-tuple whose last element is the ``(address, port)`` pair, or a
    plain sequence whose first element is the address. Anything that is not an
    IP is dropped rather than raising, because a resolver that returns junk
    should produce a refusal, not a crash.
    """

    addresses: list[str] = []
    for record in records:
        candidate: object | None = None
        if isinstance(record, str):
            candidate = record
        elif isinstance(record, (tuple, list)):
            if len(record) >= 5 and isinstance(record[4], (tuple, list)) and record[4]:
                candidate = record[4][0]
            elif record:
                candidate = record[0]
        if candidate in (None, ""):
            continue
        try:
            normalized = str(ipaddress.ip_address(str(candidate).split("%", 1)[0]))
        except ValueError:
            continue
        if normalized not in addresses:
            addresses.append(normalized)
    return tuple(addresses)


def _resolved_address_result(
    url: str,
    hostname: str,
    addresses: tuple[str, ...],
) -> NetworkUrlSafetyResult:
    if not addresses:
        return NetworkUrlSafetyResult(
            False,
            url,
            "url_dns_resolution_failed",
            "url host did not resolve to a usable IP address",
            {"host": hostname},
        )
    blocked = tuple(address for address in addresses if is_blocked_network_address(ipaddress.ip_address(address)))
    if blocked:
        return NetworkUrlSafetyResult(
            False,
            url,
            "blocked_private_url",
            "private, local, or reserved network URLs are blocked",
            {"host": hostname, "blocked_addresses": list(blocked)},
            addresses,
        )
    return NetworkUrlSafetyResult(True, url, resolved_addresses=addresses)


async def resolve_public_host_addresses(
    hostname: str,
    port: int,
    *,
    resolver: AddressResolver | None = None,
    url: str | None = None,
) -> NetworkUrlSafetyResult:
    """Resolve a hostname and decide whether every answer is a public address.

    *Every* answer must be public. A host that resolves to one public address and
    one loopback address is refused, because the caller cannot choose which one
    the connection will use — that is the classic rebinding shape, and accepting
    the public half is how it succeeds.
    """

    normalized_hostname = _normalize_hostname(hostname)
    result_url = str(url or hostname or "").strip()
    if not normalized_hostname:
        return NetworkUrlSafetyResult(False, result_url, "missing_url_host", "url host is required")
    if normalized_hostname in BLOCKED_HOSTNAMES or normalized_hostname.endswith(".localhost"):
        return NetworkUrlSafetyResult(
            False,
            result_url,
            "blocked_private_url",
            "localhost or metadata host URLs are blocked",
            {"host": normalized_hostname},
        )

    addresses = _literal_addresses(normalized_hostname)
    if addresses is None:
        resolve = resolver or _default_address_resolver
        try:
            records = await resolve(normalized_hostname, port)
        except Exception as exc:
            return NetworkUrlSafetyResult(
                False,
                result_url,
                "url_dns_resolution_failed",
                "url host DNS resolution failed",
                {"host": normalized_hostname, "exception_type": type(exc).__name__},
            )
        addresses = _coerce_resolved_addresses(records)
    return _resolved_address_result(result_url, normalized_hostname, addresses)


async def validate_public_http_url(
    url: str,
    *,
    resolver: AddressResolver | None = None,
) -> NetworkUrlSafetyResult:
    """Validate a full URL: scheme, credentials, then host resolution.

    The order matters and is not incidental. Scheme is checked before the host is
    read, so ``file:///etc/passwd`` is refused as a scheme violation without ever
    being treated as a hostname. Credentials are refused before resolution,
    because ``http://user:pass@host`` leaks the secret to every layer that logs a
    URL, and a caller who embedded one has already lost control of it.
    """

    normalized = str(url or "").strip()
    if not normalized:
        return NetworkUrlSafetyResult(False, normalized, "missing_url", "url is required")

    try:
        parsed = urlparse(normalized)
        port = parsed.port
    except ValueError:
        return NetworkUrlSafetyResult(False, normalized, "invalid_url", "url is invalid")

    scheme = parsed.scheme.lower()
    if scheme not in ALLOWED_HTTP_SCHEMES:
        return NetworkUrlSafetyResult(
            False,
            normalized,
            "blocked_url_scheme",
            f"only http/https URLs are allowed, got: {parsed.scheme or '<empty>'}",
            {"scheme": parsed.scheme},
        )
    if parsed.username is not None or parsed.password is not None:
        return NetworkUrlSafetyResult(
            False,
            normalized,
            "blocked_url_credentials",
            "URLs containing embedded credentials are blocked",
        )

    hostname = _normalize_hostname(parsed.hostname)
    return await resolve_public_host_addresses(
        hostname,
        port or (443 if scheme == "https" else 80),
        resolver=resolver,
        url=normalized,
    )
