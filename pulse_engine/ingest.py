"""Open-source signal ingestion from India-Startups-Hiring snapshots and live Indian funding RSS feeds."""

from __future__ import annotations

import html
import json
import re
import time
import urllib.error
import urllib.parse
import urllib.request
import urllib.robotparser
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any

USER_AGENT = "India-Startup-Pulse/2.1 (+https://github.com/hemant2ai/India-Startup-Pulse)"
DEFAULT_TIMEOUT = 10
MIN_HOST_INTERVAL_SEC = 1.5

_LAST_HOST_FETCH: dict[str, float] = {}
_ETAG_CACHE: dict[str, str] = {}
_ROBOTS_CACHE: dict[str, urllib.robotparser.RobotFileParser | None] = {}


def _respect_rate_limit(host: str) -> None:
    now = time.monotonic()
    last = _LAST_HOST_FETCH.get(host, 0.0)
    wait = MIN_HOST_INTERVAL_SEC - (now - last)
    if wait > 0:
        time.sleep(wait)
    _LAST_HOST_FETCH[host] = time.monotonic()


def _allowed_by_robots(url: str) -> bool:
    parsed = urllib.parse.urlparse(url)
    origin = f"{parsed.scheme}://{parsed.netloc}"
    if origin not in _ROBOTS_CACHE:
        rp = urllib.robotparser.RobotFileParser()
        rp.set_url(f"{origin}/robots.txt")
        try:
            rp.read()
            _ROBOTS_CACHE[origin] = rp
        except Exception:
            _ROBOTS_CACHE[origin] = None
    rp = _ROBOTS_CACHE[origin]
    if rp is None:
        return True
    return rp.can_fetch(USER_AGENT, url)


def _fetch_text(url: str, timeout: int = DEFAULT_TIMEOUT) -> str:
    parsed = urllib.parse.urlparse(url)
    if not _allowed_by_robots(url):
        raise urllib.error.URLError(f"Disallowed by robots.txt: {url}")
    _respect_rate_limit(parsed.netloc)
    headers = {"User-Agent": USER_AGENT}
    if url in _ETAG_CACHE:
        headers["If-None-Match"] = _ETAG_CACHE[url]
    req = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        etag = resp.headers.get("ETag")
        if etag:
            _ETAG_CACHE[url] = etag
        return resp.read().decode("utf-8", errors="replace")


def _strip_html(raw: str) -> str:
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", raw or ""))).strip()


def load_hub_and_history(
    sources_cfg: dict[str, Any],
    *,
    repo_root: Path,
    offline: bool = False,
) -> tuple[dict[str, Any], dict[str, Any], list[str]]:
    """Load hub JSON + job history JSON from local sibling repo or remote GitHub raw URLs."""
    warnings: list[str] = []
    sibling_data = repo_root.parent / "India-Startups-Hiring" / "data"
    cached_data = repo_root / "data" / "upstream_cache"

    hub_data: dict[str, Any] = {}
    hist_data: dict[str, Any] = {}

    if not offline:
        for key, url_key in (("hub", "hub_json_url"), ("hist", "history_json_url")):
            url = sources_cfg.get(url_key, "")
            if not url:
                continue
            try:
                parsed = json.loads(_fetch_text(url))
                if key == "hub":
                    hub_data = parsed
                else:
                    hist_data = parsed
            except (urllib.error.URLError, TimeoutError, json.JSONDecodeError, OSError) as exc:
                warnings.append(f"Remote {url_key} fetch fell back cleanly ({exc})")

    if not hub_data:
        local_hub = sibling_data / "india_startups_hub.json"
        if not local_hub.exists():
            local_hub = cached_data / "india_startups_hub.json"
        if local_hub.exists():
            hub_data = json.loads(local_hub.read_text(encoding="utf-8"))
        else:
            warnings.append("No hub snapshot found locally or remotely.")

    if not hist_data:
        local_hist = sibling_data / "history.json"
        if not local_hist.exists():
            local_hist = cached_data / "history.json"
        if local_hist.exists():
            hist_data = json.loads(local_hist.read_text(encoding="utf-8"))
        else:
            warnings.append("No job history snapshot found locally or remotely.")

    return hub_data, hist_data, warnings


def fetch_rss_articles(
    feeds: list[dict[str, str]],
    *,
    offline: bool = False,
) -> tuple[list[dict[str, Any]], list[str]]:
    """Fetch public startup news RSS feeds cleanly without bypassing paywalls or auth."""
    if offline:
        return [], []
    items: list[dict[str, Any]] = []
    warnings: list[str] = []
    for feed in feeds:
        url = feed.get("url", "")
        name = feed.get("name", "RSS")
        if not url:
            continue
        try:
            raw = _fetch_text(url, timeout=8)
            root = ET.fromstring(raw)
            for node in root.findall(".//item")[:20]:
                title = _strip_html(node.findtext("title") or "")
                link = (node.findtext("link") or "").strip()
                pub = _strip_html(node.findtext("pubDate") or "")
                desc = _strip_html(node.findtext("description") or "")
                cats = [_strip_html(c.text or "") for c in node.findall("category") if c.text]
                if title:
                    items.append(
                        {
                            "source": name,
                            "title": title,
                            "link": link,
                            "published": pub[:25],
                            "summary": desc[:260],
                            "categories": cats,
                        }
                    )
        except (urllib.error.URLError, TimeoutError, ET.ParseError, OSError) as exc:
            warnings.append(f"RSS {name} skipped cleanly ({exc})")
    return items, warnings
