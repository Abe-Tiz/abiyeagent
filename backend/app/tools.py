from html.parser import HTMLParser
import re
from typing import Any
from urllib.parse import parse_qs, quote_plus, unquote, urlparse

import feedparser
import httpx

from app.db import list_sources
from app.logging_config import get_logger

logger = get_logger("tools")

CISA_KEV_URL = (
    "https://www.cisa.gov/sites/default/files/feeds/"
    "known_exploited_vulnerabilities.json"
)
GOOGLE_NEWS_RSS = "https://news.google.com/rss/search?q={query}&hl=en-US&gl=US&ceid=US:en"
DDG_HTML_URL = "https://html.duckduckgo.com/html/"

TIMEOUT = httpx.Timeout(12.0, connect=6.0)
HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/125.0.0.0 Safari/537.36"
    )
}

_TAG_RE = re.compile(r"<[^>]+>")


def _is_safe_http_url(url: str) -> bool:
    parsed = urlparse(url)
    return parsed.scheme in {"http", "https"} and bool(parsed.netloc)


def _clean_text(text: str | None, max_chars: int = 1200) -> str:
    if not text:
        return ""
    stripped = _TAG_RE.sub(" ", text)
    clean = " ".join(stripped.split())
    return clean[:max_chars]


class _DDGParser(HTMLParser):
    """Lightweight parser for DuckDuckGo HTML search results."""

    def __init__(self) -> None:
        super().__init__()
        self.results: list[dict[str, str]] = []
        self._in_title = False
        self._in_snippet = False
        self._current: dict[str, str] = {}

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attr_map = dict(attrs)
        cls = attr_map.get("class") or ""
        if tag == "a" and "result__a" in cls:
            href = attr_map.get("href") or ""
            if "uddg=" in href:
                qs = parse_qs(urlparse(href).query)
                href = unquote(qs.get("uddg", [href])[0])
            self._current = {"title": "", "url": href, "snippet": ""}
            self._in_title = True
        elif tag in {"a", "div", "span"} and "result__snippet" in cls:
            self._in_snippet = True

    def handle_endtag(self, tag: str) -> None:
        if tag == "a" and self._in_title:
            self._in_title = False
        elif tag in {"a", "div", "span"} and self._in_snippet:
            self._in_snippet = False
            if self._current.get("url") and self._current.get("title"):
                self.results.append(self._current)
            self._current = {}

    def handle_data(self, data: str) -> None:
        if self._in_title:
            self._current["title"] += data
        elif self._in_snippet:
            self._current["snippet"] += data


def _parse_feed_entries(
    content: bytes,
    source_name: str,
    domain: str,
    max_items: int,
) -> list[dict[str, Any]]:
    parsed = feedparser.parse(content)
    items: list[dict[str, Any]] = []
    for entry in parsed.entries[:max_items]:
        link = getattr(entry, "link", "")
        if not _is_safe_http_url(link):
            continue
        raw_source = source_name
        entry_source = getattr(entry, "source", None)
        if isinstance(entry_source, dict) and entry_source.get("title"):
            raw_source = f"{source_name} ({entry_source['title']})"
        items.append(
            {
                "title": _clean_text(getattr(entry, "title", "Untitled"), 240),
                "url": link,
                "source": raw_source,
                "domain": domain,
                "published_at": getattr(entry, "published", None),
                "raw_text": _clean_text(
                    getattr(entry, "summary", "") or getattr(entry, "description", "")
                ),
            }
        )
    return items


def fetch_rss_feed(
    client: httpx.Client,
    url: str,
    source_name: str,
    domain: str,
    max_items: int = 6,
) -> list[dict[str, Any]]:
    if not _is_safe_http_url(url):
        return []
    try:
        resp = client.get(url)
        resp.raise_for_status()
        items = _parse_feed_entries(resp.content, source_name, domain, max_items)
        logger.debug("RSS fetched | source=%s | items=%d", source_name, len(items))
        return items
    except Exception as exc:
        logger.warning("RSS fetch failed | source=%s | error=%s", source_name, exc)
        return []


def fetch_google_news_search(
    client: httpx.Client,
    query: str,
    source_name: str,
    domain: str,
    max_items: int = 6,
) -> list[dict[str, Any]]:
    url = GOOGLE_NEWS_RSS.format(query=quote_plus(query))
    try:
        resp = client.get(url)
        resp.raise_for_status()
        items = _parse_feed_entries(resp.content, source_name, domain, max_items)
        logger.debug("Google News fetched | source=%s | query=%r | items=%d", source_name, query, len(items))
        return items
    except Exception as exc:
        logger.warning("Google News search failed | query=%r | error=%s", query, exc)
        return []


def fetch_duckduckgo_search(
    client: httpx.Client,
    query: str,
    domain: str = "general_tech",
    max_items: int = 6,
) -> list[dict[str, Any]]:
    try:
        resp = client.post(DDG_HTML_URL, data={"q": query})
        resp.raise_for_status()
        parser = _DDGParser()
        parser.feed(resp.text)
    except Exception as exc:
        logger.warning("DuckDuckGo search failed | query=%r | error=%s", query, exc)
        return []

    items: list[dict[str, Any]] = []
    for r in parser.results[:max_items]:
        url = r.get("url", "")
        if not _is_safe_http_url(url):
            continue
        host = urlparse(url).netloc.replace("www.", "")
        items.append(
            {
                "title": _clean_text(r.get("title"), 240),
                "url": url,
                "source": host or "Web Search",
                "domain": domain,
                "published_at": None,
                "raw_text": _clean_text(r.get("snippet"), 1200),
            }
        )
    return items


def fetch_cisa_kev(limit: int = 6) -> list[dict[str, Any]]:
    try:
        with httpx.Client(timeout=TIMEOUT, headers=HEADERS) as client:
            resp = client.get(CISA_KEV_URL)
            resp.raise_for_status()
            data = resp.json()
    except Exception as exc:
        logger.warning("CISA KEV fetch failed | error=%s", exc)
        return []

    vulns = sorted(
        data.get("vulnerabilities", []),
        key=lambda v: v.get("dateAdded", ""),
        reverse=True,
    )[:limit]

    items: list[dict[str, Any]] = []
    for v in vulns:
        cve = v.get("cveID", "UNKNOWN")
        items.append(
            {
                "title": (
                    f"{cve}: {v.get('vendorProject', '')} {v.get('product', '')} "
                    f"- {v.get('vulnerabilityName', '')}"
                ).strip(),
                "url": f"https://nvd.nist.gov/vuln/detail/{cve}",
                "source": "CISA KEV",
                "domain": "cybersecurity",
                "published_at": v.get("dateAdded"),
                "raw_text": _clean_text(
                    f"{v.get('shortDescription', '')} "
                    f"Required action: {v.get('requiredAction', '')} "
                    f"Ransomware use: {v.get('knownRansomwareCampaignUse', 'Unknown')}."
                ),
            }
        )
    return items


def fetch_all_sources(user_id: int | None = None) -> list[dict[str, Any]]:
    sources = list_sources(user_id=user_id, enabled_only=True)
    collected: list[dict[str, Any]] = []
    with httpx.Client(timeout=TIMEOUT, headers=HEADERS, follow_redirects=True) as client:
        for src in sources:
            if src["source_type"] == "rss":
                collected.extend(
                    fetch_rss_feed(client, src["value"], src["name"], src["domain"], max_items=6)
                )
            elif src["source_type"] == "search_query":
                collected.extend(
                    fetch_google_news_search(
                        client, src["value"], src["name"], src["domain"], max_items=5
                    )
                )
    collected.extend(fetch_cisa_kev(limit=6))
    logger.info("Fetched all sources | enabled_sources=%d | total_items=%d", len(sources), len(collected))
    return collected


def search_internet(
    query: str,
    domain_hint: str = "general_tech",
    max_results: int = 10,
) -> list[dict[str, Any]]:
    """Search live internet news + web results for a user query."""
    results: list[dict[str, Any]] = []
    seen_urls: set[str] = set()

    with httpx.Client(timeout=TIMEOUT, headers=HEADERS, follow_redirects=True) as client:
        news_items = fetch_google_news_search(
            client, query, "Web News", domain_hint, max_items=max_results
        )
        web_items = fetch_duckduckgo_search(
            client, query, domain=domain_hint, max_items=max_results
        )

    for item in news_items + web_items:
        if item["url"] in seen_urls:
            continue
        seen_urls.add(item["url"])
        results.append(item)
        if len(results) >= max_results:
            break

    logger.info("Web search complete | query=%r | results=%d", query, len(results))
    return results
