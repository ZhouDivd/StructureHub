"""Offline-testable HTTP web search and webpage text extraction tools for AI Copilot."""

from __future__ import annotations

import base64
import ipaddress
import re
from html import unescape
from html.parser import HTMLParser
from typing import Any
from urllib.parse import parse_qs, urlparse

import httpx

_BROWSER_HEADERS: dict[str, str] = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
}

_TAG_RE = re.compile(r"<[^>]+>")
_BING_ITEM_RE = re.compile(r'<li class="b_algo"[^>]*>(.*?)</li>', re.S)
_BING_H2_RE = re.compile(r'<h2[^>]*>.*?<a[^>]+href="([^"]+)"[^>]*>(.*?)</a>', re.S)
_BING_SNIP_RE = re.compile(r"<p[^>]*>(.*?)</p>", re.S)
_DDG_LINK_RE = re.compile(
    r'<a[^>]*class="result__a"[^>]*href="([^"]+)"[^>]*>(.*?)</a>.*?'
    r'(?:<a[^>]*class="result__snippet"[^>]*>(.*?)</a>|<div[^>]*class="result__snippet"[^>]*>(.*?)</div>)',
    re.S,
)


def _strip_tags(fragment: str) -> str:
    txt = unescape(_TAG_RE.sub(" ", fragment or ""))
    return " ".join(txt.split())


def _decode_bing_url(raw_href: str) -> str:
    """Decode Bing click-tracking redirect URLs (``&u=a1<base64>``) to final target URLs."""
    href = unescape(raw_href or "").strip()
    if not href:
        return ""
    parsed = urlparse(href)
    if parsed.netloc.endswith("bing.com") and parsed.path.startswith("/ck/a"):
        qs = parse_qs(parsed.query)
        u_vals = qs.get("u") or []
        if u_vals and u_vals[0].startswith("a1"):
            token = u_vals[0][2:]
            pad = "=" * (-len(token) % 4)
            try:
                decoded = base64.urlsafe_b64decode(token + pad).decode("utf-8", "ignore").strip()
                if decoded.startswith(("http://", "https://")):
                    return decoded
            except Exception:
                pass
    return href


def _parse_bing_results(html_text: str, *, max_results: int) -> list[dict[str, str]]:
    results: list[dict[str, str]] = []
    for block in _BING_ITEM_RE.findall(html_text):
        h2 = _BING_H2_RE.search(block)
        if not h2:
            continue
        url = _decode_bing_url(h2.group(1))
        title = _strip_tags(h2.group(2))
        sn_match = _BING_SNIP_RE.search(block)
        snippet = _strip_tags(sn_match.group(1)) if sn_match else ""
        if title and url.startswith(("http://", "https://")):
            results.append({"title": title, "url": url, "snippet": snippet})
            if len(results) >= max_results:
                break
    return results


def _parse_ddg_results(html_text: str, *, max_results: int) -> list[dict[str, str]]:
    results: list[dict[str, str]] = []
    for m in _DDG_LINK_RE.finditer(html_text):
        url = unescape(m.group(1)).strip()
        title = _strip_tags(m.group(2))
        snippet = _strip_tags(m.group(3) or m.group(4) or "")
        if title and url.startswith(("http://", "https://")):
            results.append({"title": title, "url": url, "snippet": snippet})
            if len(results) >= max_results:
                break
    return results


class _ReadableHtmlExtractor(HTMLParser):
    """Lightweight stdlib HTML text extractor ignoring script/style/noscript blocks."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self._skip_depth = 0
        self._in_title = False
        self._title_parts: list[str] = []
        self._text_parts: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        _ = attrs
        lower = tag.lower()
        if lower in ("script", "style", "noscript", "svg"):
            self._skip_depth += 1
        elif lower == "title":
            self._in_title = True

    def handle_endtag(self, tag: str) -> None:
        lower = tag.lower()
        if lower in ("script", "style", "noscript", "svg") and self._skip_depth > 0:
            self._skip_depth -= 1
        elif lower == "title":
            self._in_title = False
        elif lower in ("p", "div", "li", "tr", "br", "h1", "h2", "h3", "h4"):
            self._text_parts.append("\n")

    def handle_data(self, data: str) -> None:
        if self._skip_depth > 0:
            return
        if self._in_title:
            self._title_parts.append(data)
        self._text_parts.append(data)

    def extract(self) -> tuple[str, str]:
        title = " ".join("".join(self._title_parts).split())
        raw = "".join(self._text_parts)
        lines = [" ".join(ln.split()) for ln in raw.splitlines()]
        clean = "\n".join(ln for ln in lines if ln)
        return title, clean


def _validate_public_http_url(url: str) -> str:
    parsed = urlparse((url or "").strip())
    if parsed.scheme.lower() not in ("http", "https") or not parsed.netloc:
        raise ValueError("Only public http:// or https:// URLs are allowed.")
    host = (parsed.hostname or "").strip().lower()
    if host in ("localhost", "0.0.0.0") or host.endswith(".local"):
        raise ValueError(f"Refusing request to local/internal host '{host}'.")
    try:
        ip = ipaddress.ip_address(host)
        if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved:
            raise ValueError(f"Refusing request to non-public IP '{host}'.")
    except ValueError as exc:
        if "Refusing request" in str(exc):
            raise
    return url.strip()


def perform_web_search(
    query: str,
    *,
    max_results: int = 5,
    region: str = "auto",
    timeout_s: float = 10.0,
    transport: httpx.BaseTransport | None = None,
) -> dict[str, Any]:
    """Run a live web search via public Bing/DuckDuckGo endpoints and return structured results."""
    cleaned_query = " ".join((query or "").split())
    if not cleaned_query:
        raise ValueError("Search query must not be empty.")
    limit = max(1, min(10, int(max_results)))
    reg = (region or "auto").strip().lower()

    endpoints: list[tuple[str, str, dict[str, str], Any]] = []
    if reg == "global":
        endpoints.append(
            ("bing_global", "https://www.bing.com/search", {"q": cleaned_query}, _parse_bing_results)
        )
        endpoints.append(("bing_cn", "https://cn.bing.com/search", {"q": cleaned_query}, _parse_bing_results))
    else:
        endpoints.append(("bing_cn", "https://cn.bing.com/search", {"q": cleaned_query}, _parse_bing_results))
        endpoints.append(
            ("bing_global", "https://www.bing.com/search", {"q": cleaned_query}, _parse_bing_results)
        )
    endpoints.append(
        ("duckduckgo_html", "https://html.duckduckgo.com/html/", {"q": cleaned_query}, _parse_ddg_results)
    )

    errors: list[str] = []
    with httpx.Client(
        timeout=timeout_s,
        headers=_BROWSER_HEADERS,
        follow_redirects=True,
        transport=transport,
    ) as client:
        for engine_name, url, params, parser in endpoints:
            try:
                resp = client.get(url, params=params)
                if resp.status_code >= 400:
                    errors.append(f"{engine_name}: HTTP {resp.status_code}")
                    continue
                parsed = parser(resp.text, max_results=limit)
                if parsed:
                    return {
                        "query": cleaned_query,
                        "engine": engine_name,
                        "count": len(parsed),
                        "results": parsed,
                    }
            except httpx.HTTPError as exc:
                errors.append(f"{engine_name}: {exc}")

    return {
        "query": cleaned_query,
        "engine": "none",
        "count": 0,
        "results": [],
        "errors": errors,
    }


def perform_web_fetch(
    url: str,
    *,
    max_chars: int = 6000,
    timeout_s: float = 12.0,
    transport: httpx.BaseTransport | None = None,
) -> dict[str, Any]:
    """Fetch a public webpage and return cleaned plain text truncated to ``max_chars``."""
    safe_url = _validate_public_http_url(url)
    char_limit = max(300, min(20000, int(max_chars)))

    with httpx.Client(
        timeout=timeout_s,
        headers=_BROWSER_HEADERS,
        follow_redirects=True,
        transport=transport,
    ) as client:
        resp = client.get(safe_url)
        if resp.status_code >= 400:
            raise RuntimeError(f"HTTP {resp.status_code} fetching '{safe_url}'.")
        ctype = resp.headers.get("content-type", "").lower()
        body = resp.text
        if "html" in ctype or "<html" in body[:500].lower():
            extractor = _ReadableHtmlExtractor()
            extractor.feed(body)
            title, text = extractor.extract()
        else:
            title, text = "", body.strip()

    truncated = len(text) > char_limit
    if truncated:
        text = text[:char_limit].rstrip() + "\n... [truncated]"
    return {
        "url": str(resp.url),
        "title": title,
        "char_count": len(text),
        "truncated": truncated,
        "text": text,
    }


__all__ = ["perform_web_fetch", "perform_web_search"]
