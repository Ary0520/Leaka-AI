"""
SSRF guard for server-side HTTP calls to user-supplied URLs.

The worker makes HTTP requests to URLs a tenant (or a prompt-injected web page,
via the LLM-callable `execute_api_request` action) controls: fixture setup /
teardown, auth-provisioning APIs. Without a guard those can reach the cloud
metadata service, Redis, the database or any internal admin panel.

`assert_public_url` resolves the hostname and rejects it if ANY resolved address
is private, loopback, link-local (includes 169.254.169.254 metadata), multicast,
reserved or unspecified. `safe_request` applies it to every redirect hop too.

Self-hosters who legitimately test localhost / LAN staging set
`LEAKA_ALLOW_PRIVATE_NETWORK=true`, which disables the address check (the scheme
check and the origin restriction still apply). To allow only specific internal hosts
(e.g. the bundled `demo-app` container) without opening the whole network, list their
hostnames in `LEAKA_SSRF_ALLOW_HOSTS` (comma-separated, exact hostnames, no wildcards).

Known limit: DNS is resolved once for the check and again by the HTTP client, so a
hostile DNS server could rebind between the two. Redirects are re-validated at each
hop; for full protection run the worker in a network namespace without access to
internal services.
"""

from __future__ import annotations

import ipaddress
import os
import socket
from typing import Any, Iterable, Optional
from urllib.parse import urljoin, urlsplit

_ALLOWED_SCHEMES = ("http", "https")
_MAX_REDIRECTS = 3


class UnsafeURLError(ValueError):
    """The URL points somewhere the worker must not call."""


def private_network_allowed() -> bool:
    return os.getenv("LEAKA_ALLOW_PRIVATE_NETWORK", "").strip().lower() in ("1", "true", "yes")


def allowed_hosts() -> set[str]:
    raw = os.getenv("LEAKA_SSRF_ALLOW_HOSTS", "")
    return {h.strip().lower() for h in raw.split(",") if h.strip()}


def _ip_is_blocked(ip: ipaddress._BaseAddress) -> bool:
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
        ip = ip.ipv4_mapped
    return (
        ip.is_private
        or ip.is_loopback
        or ip.is_link_local
        or ip.is_multicast
        or ip.is_reserved
        or ip.is_unspecified
        or not ip.is_global
    )


def _resolve(host: str, port: int) -> list[ipaddress._BaseAddress]:
    try:  # IP literal: judge it directly, never via DNS
        return [ipaddress.ip_address(host.split("%", 1)[0])]
    except ValueError:
        pass
    try:
        infos = socket.getaddrinfo(host, port, proto=socket.IPPROTO_TCP)
    except socket.gaierror as exc:
        raise UnsafeURLError(f"Could not resolve host '{host}'") from exc
    addrs = []
    for info in infos:
        addr = info[4][0].split("%", 1)[0]  # strip IPv6 zone id
        addrs.append(ipaddress.ip_address(addr))
    if not addrs:
        raise UnsafeURLError(f"Host '{host}' has no addresses")
    return addrs


def assert_public_url(url: str) -> str:
    """Return `url` if it is safe to call, else raise UnsafeURLError."""
    try:
        parts = urlsplit(url)
        port = parts.port
    except ValueError as exc:
        raise UnsafeURLError(f"Invalid URL: {exc}") from exc
    if parts.scheme not in _ALLOWED_SCHEMES:
        raise UnsafeURLError("Only http and https URLs are allowed")
    host = parts.hostname
    if not host:
        raise UnsafeURLError("URL has no host")
    if parts.username or parts.password:
        raise UnsafeURLError("URLs with embedded credentials are not allowed")
    if private_network_allowed() or host.lower() in allowed_hosts():
        return url
    for ip in _resolve(host, port or (443 if parts.scheme == "https" else 80)):
        if _ip_is_blocked(ip):
            raise UnsafeURLError(
                f"Refusing to call '{host}': it resolves to a private/internal address. "
                "Set LEAKA_ALLOW_PRIVATE_NETWORK=true if you intend to test internal hosts."
            )
    return url


def origin_of(url: str) -> Optional[str]:
    try:
        p = urlsplit(url)
    except ValueError:
        return None
    if p.scheme not in _ALLOWED_SCHEMES or not p.hostname:
        return None
    port = p.port
    default = 443 if p.scheme == "https" else 80
    netloc = p.hostname.lower() + (f":{port}" if port and port != default else "")
    return f"{p.scheme}://{netloc}"


def assert_allowed_origin(url: str, allowed_origins: Iterable[Optional[str]]) -> str:
    """The URL's origin (scheme+host+port) must equal one of `allowed_origins` (URLs)."""
    allowed = {o for o in (origin_of(a) for a in allowed_origins if a) if o}
    target = origin_of(url)
    if not allowed:
        raise UnsafeURLError("No target origin is configured for this test, so API requests are disabled")
    if target is None or target not in allowed:
        raise UnsafeURLError(
            f"API requests are restricted to the test's target origin ({', '.join(sorted(allowed))})"
        )
    return url


def safe_request(method: str, url: str, **kwargs: Any):
    """
    `requests.request` that validates the URL (and every redirect hop) with
    `assert_public_url` and never auto-follows redirects. A timeout is always set.
    """
    import requests

    kwargs.setdefault("timeout", 15)
    kwargs["allow_redirects"] = False
    current = url
    for _ in range(_MAX_REDIRECTS + 1):
        assert_public_url(current)
        resp = requests.request(method, current, **kwargs)
        if resp.is_redirect or resp.status_code in (301, 302, 303, 307, 308):
            location = resp.headers.get("Location")
            if not location:
                return resp
            nxt = urljoin(current, location)
            if origin_of(nxt) != origin_of(current):
                kwargs.pop("headers", None)  # never leak credentials cross-origin
            current = nxt
            if resp.status_code in (301, 302, 303):
                method = "GET"
                kwargs.pop("json", None)
                kwargs.pop("data", None)
            continue
        return resp
    raise UnsafeURLError("Too many redirects")
