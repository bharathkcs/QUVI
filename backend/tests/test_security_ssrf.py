"""W8 / OWASP A10: every outbound fetch (A2 registries, A6 news/RSS/weather) goes through app.security.ssrf:
allowlisted hosts, http(s) only, no credentials in URLs, DNS answers checked for private/loopback/link-local/
metadata addresses, redirects re-checked hop by hop, timeouts and a response size cap. No real network: DNS is
stubbed and HTTP goes through respx."""
from __future__ import annotations

import httpx
import pytest
import respx

from app.agents.a2_vendor_trust import providers as a2p
from app.agents.a6_global_watch import providers as a6p
from app.security import ssrf

PUBLIC_IP = "151.101.1.1"


@pytest.fixture
def dns(monkeypatch: pytest.MonkeyPatch) -> dict[str, list[str]]:
    table: dict[str, list[str]] = {}

    def fake(host: str) -> list[str]:
        if host not in table:
            raise ssrf.BlockedURL(f"{host} does not resolve")
        return table[host]
    monkeypatch.setattr(ssrf, "resolve", fake)
    return table


@pytest.mark.parametrize("ip", ["127.0.0.1", "10.1.2.3", "172.16.0.9", "192.168.1.1", "169.254.169.254", "0.0.0.0", "::1",
                                "fe80::1", "fc00::1", "100.64.0.1", "224.0.0.1", "::ffff:127.0.0.1", "198.18.0.1"])
def test_non_public_addresses_are_refused(ip: str) -> None:
    assert not ssrf.is_public_ip(ip)


def test_public_addresses_are_allowed() -> None:
    assert ssrf.is_public_ip(PUBLIC_IP) and ssrf.is_public_ip("2606:4700::6810:84e5")


@pytest.mark.parametrize("url", ["file:///etc/passwd", "gopher://x.example/", "ftp://x.example/a", "https://user:pw@x.example/",
                                 "https://x.example:22/", "http://", "https:///nohost"])
def test_bad_urls_are_refused(url: str, dns: dict[str, list[str]]) -> None:
    dns["x.example"] = [PUBLIC_IP]
    with pytest.raises(ssrf.BlockedURL):
        ssrf.check_url(url, frozenset({"x.example"}))


def test_host_must_be_allowlisted(dns: dict[str, list[str]]) -> None:
    dns["evil.example"] = [PUBLIC_IP]
    with pytest.raises(ssrf.BlockedURL, match="not on the allowlist"):
        ssrf.check_url("https://evil.example/feed", frozenset({"good.example"}))


@pytest.mark.parametrize("answers", [["127.0.0.1"], [PUBLIC_IP, "10.0.0.5"], ["169.254.169.254"]])
def test_dns_answer_pointing_inside_is_refused(answers: list[str], dns: dict[str, list[str]]) -> None:
    dns["feeds.example"] = answers
    with pytest.raises(ssrf.BlockedURL, match="non-public"):
        ssrf.check_url("https://feeds.example/rss", frozenset({"feeds.example"}))


def test_ip_literal_hosts_are_checked_too(dns: dict[str, list[str]]) -> None:
    with pytest.raises(ssrf.BlockedURL):
        ssrf.check_url("http://169.254.169.254/latest/meta-data/", None)


def test_operator_can_allow_a_private_host(monkeypatch: pytest.MonkeyPatch, dns: dict[str, list[str]]) -> None:
    monkeypatch.setenv("OUTBOUND_ALLOW_PRIVATE_HOSTS", "news.internal.example")
    dns["news.internal.example"] = ["10.0.0.7"]
    ssrf.check_url("https://news.internal.example/v2", frozenset({"news.internal.example"}))


@respx.mock
def test_redirect_to_an_internal_address_is_refused(dns: dict[str, list[str]]) -> None:
    dns["feeds.example"] = [PUBLIC_IP]
    dns["localhost.attacker.example"] = ["127.0.0.1"]
    respx.get("https://feeds.example/rss").mock(return_value=httpx.Response(302, headers={"Location": "http://localhost.attacker.example/x"}))
    with pytest.raises(ssrf.BlockedURL):
        ssrf.safe_get("https://feeds.example/rss", allowed_hosts=frozenset({"feeds.example"}), redirect_any_public=True)


@respx.mock
def test_redirect_to_another_allowed_host_is_followed(dns: dict[str, list[str]]) -> None:
    dns["rdap.org"] = [PUBLIC_IP]
    dns["rdap.registry.example"] = [PUBLIC_IP]
    respx.get("https://rdap.org/domain/a.example").mock(return_value=httpx.Response(302, headers={
        "Location": "https://rdap.registry.example/domain/a.example"}))
    respx.get("https://rdap.registry.example/domain/a.example").mock(return_value=httpx.Response(200, json={"ok": 1}))
    r = ssrf.safe_get("https://rdap.org/domain/a.example", allowed_hosts=frozenset({"rdap.org"}), redirect_any_public=True)
    assert r.status_code == 200 and r.json() == {"ok": 1}


@respx.mock
def test_redirect_loops_stop(dns: dict[str, list[str]]) -> None:
    dns["a.example"] = [PUBLIC_IP]
    respx.get("https://a.example/x").mock(return_value=httpx.Response(302, headers={"Location": "https://a.example/x"}))
    with pytest.raises(ssrf.BlockedURL, match="redirects"):
        ssrf.safe_get("https://a.example/x", allowed_hosts=frozenset({"a.example"}))


@respx.mock
def test_response_size_is_capped(dns: dict[str, list[str]]) -> None:
    dns["a.example"] = [PUBLIC_IP]
    respx.get("https://a.example/big").mock(return_value=httpx.Response(200, content=b"x" * 5000))
    with pytest.raises(ssrf.ResponseTooLarge):
        ssrf.safe_get("https://a.example/big", allowed_hosts=frozenset({"a.example"}), max_bytes=4096)
    assert ssrf.safe_get("https://a.example/big", allowed_hosts=frozenset({"a.example"}), max_bytes=5000).content == b"x" * 5000


@respx.mock
def test_params_headers_and_timeout_are_passed(dns: dict[str, list[str]]) -> None:
    dns["a.example"] = [PUBLIC_IP]
    route = respx.get("https://a.example/q").mock(return_value=httpx.Response(200, text="ok"))
    r = ssrf.safe_get("https://a.example/q", allowed_hosts=frozenset({"a.example"}), params={"x": "1"}, headers={"X-Api-Key": "k"})
    req = route.calls[0].request
    assert r.text == "ok" and req.url.params["x"] == "1" and req.headers["x-api-key"] == "k"
    assert req.extensions["timeout"]["connect"] == ssrf.DEFAULT_TIMEOUT_S


# ------------------------------------------------------------------ the providers use the guard
@respx.mock
def test_rss_feed_on_a_private_address_is_never_fetched(dns: dict[str, list[str]]) -> None:
    dns["intranet.example"] = ["10.0.0.9"]
    route = respx.get("https://intranet.example/rss").mock(return_value=httpx.Response(200, text="<rss/>"))
    with pytest.raises(ssrf.BlockedURL):
        a6p.RSSProvider(["https://intranet.example/rss"]).fetch(["Chennai"], None)
    assert not route.called


@respx.mock
def test_rdap_domain_from_vendor_input_cannot_escape_rdap_org(dns: dict[str, list[str]]) -> None:
    dns["rdap.org"] = [PUBLIC_IP]
    respx.get(url__startswith="https://rdap.org/").mock(return_value=httpx.Response(302, headers={"Location": "http://10.0.0.1/admin"}))
    with pytest.raises(ssrf.BlockedURL):
        a2p.rdap_domain_age_days("victim.example", httpx.Client())


def test_newsapi_host_comes_from_the_configured_base(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("NEWSAPI_BASE_URL", "https://newsapi.org/v2")
    assert "newsapi.org" in a6p.allowed_hosts()
    assert {"api.gdeltproject.org", "api.open-meteo.com"} <= a6p.allowed_hosts()


def test_imap_host_from_user_input_cannot_be_internal(dns: dict[str, list[str]]) -> None:
    from app.agents.a1_intake.mail_providers import IMAPProvider
    dns["mail.corp.example"] = ["192.168.0.10"]
    with pytest.raises(ssrf.BlockedURL):
        IMAPProvider("mail.corp.example", "u", "p").fetch_since(0)
    with pytest.raises(ssrf.BlockedURL):
        IMAPProvider("127.0.0.1", "u", "p").fetch_since(0)
