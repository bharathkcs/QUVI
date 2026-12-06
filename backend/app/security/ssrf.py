"""SSRF-safe outbound GET for the provider layer (W8, OWASP A10).

Every hop is checked before it is requested:
- scheme http/https only, no user:password@ in the URL, port 80/443 (OUTBOUND_ALLOWED_PORTS adds more);
- the host must be on the caller's allowlist (redirect hops may go to any host when the caller allows it, e.g.
  rdap.org's bootstrap redirect to a registry), plus OUTBOUND_EXTRA_HOSTS;
- every DNS answer must be a public address: loopback, private, link-local (cloud metadata 169.254.169.254),
  CGNAT, multicast, reserved and unspecified are refused, also when written as an IP literal or IPv4-mapped IPv6.
  OUTBOUND_ALLOW_PRIVATE_HOSTS lists operator-approved internal hosts (e.g. an on-prem news proxy);
- redirects are followed by hand (at most MAX_REDIRECTS), each one re-checked;
- connect/read timeouts and a response size cap (streamed, never buffered past the cap).

Residual risk, documented in reports/security.md: the connection resolves the name again after the check (DNS
rebinding). The host allowlist limits that to hosts the operator chose."""
from __future__ import annotations
from typing import Any

import ipaddress
import os
import socket
from collections.abc import Mapping
from urllib.parse import urljoin, urlsplit

import httpx

DEFAULT_TIMEOUT_S = 10.0
DEFAULT_MAX_BYTES = 5 * 1024 * 1024
MAX_REDIRECTS = 3
DEFAULT_PORTS = frozenset({80, 443})
_SCHEMES = {"http": 80, "https": 443}
_REDIRECTS = {301, 302, 303, 307, 308}
_DROP_ON_REBUILD = ("content-encoding", "content-length", "transfer-encoding")


class BlockedURL(ValueError):
    """The URL (or a redirect hop) is not allowed."""


class ResponseTooLarge(ValueError):
    """The response body passed the size cap."""


def _env_set(name: str) -> frozenset[str]:
    return frozenset(h.strip().lower() for h in os.getenv(name, "").split(",") if h.strip())


def is_public_ip(value: str) -> bool:
    ip = ipaddress.ip_address(value.split("%", 1)[0])
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
        ip = ip.ipv4_mapped
    bad = (ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_multicast or ip.is_reserved or ip.is_unspecified)
    return ip.is_global and not bad


def resolve(host: str) -> list[str]:
    """Every address the name resolves to (A and AAAA)."""
    try:
        infos = socket.getaddrinfo(host, None, proto=socket.IPPROTO_TCP)
    except (socket.gaierror, UnicodeError) as e:
        raise BlockedURL(f"{host} does not resolve") from e
    return sorted({str(info[4][0]) for info in infos})


def _allowed_ports() -> frozenset[int]:
    return DEFAULT_PORTS | frozenset(int(p) for p in _env_set("OUTBOUND_ALLOWED_PORTS") if p.isdigit())


def _check_addresses(host: str) -> None:
    if host in _env_set("OUTBOUND_ALLOW_PRIVATE_HOSTS"):
        return
    try:
        answers = [str(ipaddress.ip_address(host.strip("[]")))]
    except ValueError:
        answers = resolve(host)
    bad = [a for a in answers if not is_public_ip(a)]
    if bad or not answers:
        raise BlockedURL(f"{host} resolves to a non-public address ({', '.join(bad) or 'none'})")


def ensure_public_host(host: str) -> None:
    """For non-HTTP outbound connections to a user-supplied host (IMAP): refuse internal addresses."""
    if not host or any(ch in host for ch in "/@ "):
        raise BlockedURL("bad host name")
    _check_addresses(host.lower())


def check_url(url: str, allowed_hosts: frozenset[str] | None) -> str:
    """Validate one URL; returns the lower-cased host. `allowed_hosts=None` means any public host."""
    parts = urlsplit(url)
    if parts.scheme not in _SCHEMES:
        raise BlockedURL(f"scheme {parts.scheme or '(none)'} is not allowed")
    if parts.username is not None or parts.password is not None:
        raise BlockedURL("credentials in URLs are not allowed")
    host = (parts.hostname or "").lower()
    if not host:
        raise BlockedURL("URL has no host")
    try:
        port = parts.port or _SCHEMES[parts.scheme]
    except ValueError as e:
        raise BlockedURL("bad port") from e
    if port not in _allowed_ports():
        raise BlockedURL(f"port {port} is not allowed")
    if allowed_hosts is not None and host not in allowed_hosts | _env_set("OUTBOUND_EXTRA_HOSTS"):
        raise BlockedURL(f"{host} is not on the allowlist")
    _check_addresses(host)
    return host


def _read_capped(resp: httpx.Response, max_bytes: int) -> bytes:
    declared = resp.headers.get("content-length", "")
    if declared.isdigit() and int(declared) > max_bytes:
        raise ResponseTooLarge(f"response is {declared} bytes (cap {max_bytes})")
    buf = bytearray()
    for chunk in resp.iter_bytes():
        buf.extend(chunk)
        if len(buf) > max_bytes:
            raise ResponseTooLarge(f"response passed the {max_bytes}-byte cap")
    return bytes(buf)


def _rebuild(resp: httpx.Response, body: bytes) -> httpx.Response:
    headers = [(k, v) for k, v in resp.headers.multi_items() if k.lower() not in _DROP_ON_REBUILD]
    return httpx.Response(resp.status_code, headers=headers, content=body, request=resp.request)


def safe_get(url: str, *, allowed_hosts: frozenset[str] | None, params: Mapping[str, Any] | None = None,
             headers: Mapping[str, str] | None = None, client: httpx.Client | None = None, timeout: float = DEFAULT_TIMEOUT_S,
             max_bytes: int = DEFAULT_MAX_BYTES, redirect_any_public: bool = False) -> httpx.Response:
    """GET with the checks above. Returns a fully read httpx.Response (status not raised, like httpx.get)."""
    own = client is None
    c = client or httpx.Client()
    try:
        current, query, hop_hosts = url, params, allowed_hosts
        for _ in range(MAX_REDIRECTS + 1):
            check_url(current, hop_hosts)
            with c.stream("GET", current, params=query, headers=dict(headers or {}), timeout=timeout,
                          follow_redirects=False) as resp:
                location = resp.headers.get("location")
                if resp.status_code not in _REDIRECTS or not location:
                    return _rebuild(resp, _read_capped(resp, max_bytes))
            current, query = urljoin(str(resp.request.url), location), None
            hop_hosts = None if redirect_any_public else allowed_hosts
        raise BlockedURL(f"more than {MAX_REDIRECTS} redirects")
    finally:
        if own:
            c.close()


def host_of(url: str) -> str | None:
    host = urlsplit(url).hostname
    return host.lower() if host else None
