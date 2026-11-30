"""Generate RSS 2.0 and JSON Feed alerts for India-Startup-Pulse.

Improvements (Phase 6):
- Stable guid = slug:signal_type:state_start_date  (new guid when tier changes)
- pubDate = signal's first_seen date, not build time
- Evidence delta in description ("open roles 52 -> 63")
- Per-company feeds: assets/feeds/company/{slug}.xml
- Per-sector feeds:  assets/feeds/sector/{sector_slug}.xml
- JSON Feed 1.1:     assets/feed.json
"""

from __future__ import annotations

import json
import re
from email.utils import format_datetime, parsedate_to_datetime
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from xml.sax.saxutils import escape


PORTAL_URL = "https://hemant2ai.github.io/India-Startup-Pulse/"
_SIGNAL_ACTIONABLE = frozenset(
    ["Expansion Wave", "Pre-ATS Cold-Pitch Window", "Pre-IPO / Liquidity Track", "Reported Caution News"]
)


def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", str(text).lower()).strip("-") or "unknown"


def _rfc2822(iso_or_fallback: str, fallback_dt: datetime | None = None) -> str:
    """Convert ISO date/datetime string to RFC-2822 format for RSS pubDate."""
    fb = fallback_dt or datetime.now(timezone.utc)
    if not iso_or_fallback:
        return format_datetime(fb)
    try:
        if len(iso_or_fallback) == 10:
            dt = datetime.strptime(iso_or_fallback, "%Y-%m-%d").replace(tzinfo=timezone.utc)
        else:
            dt = datetime.fromisoformat(iso_or_fallback.replace("Z", "+00:00"))
        return format_datetime(dt)
    except (ValueError, TypeError):
        return format_datetime(fb)


def _stable_guid(company: str, signal_status: str, first_seen: str) -> str:
    """slug:signal_type:state_start_date — stable across rebuilds."""
    return f"{_slug(company)}:{_slug(signal_status)}:{first_seen or 'unknown'}"


def _build_description(f: dict[str, Any]) -> str:
    delta = ""
    before = f.get("open_roles_before")
    after = f.get("open_roles")
    if before is not None and after is not None and before != after:
        delta = f" (open roles {before} → {after})"
    risk_phrase = f.get("layoff_freeze_risk") or "see portal"
    desc = (
        f"{f.get('layman_summary', '')}. "
        f"Status: {f.get('signal_status')}{delta}. "
        f"Caution note: {risk_phrase}. "
        f"Predicted roles: {', '.join((f.get('predicted_next_roles') or [])[:3])}. "
        "Open-source heuristic signal — verify independently."
    )
    return desc


def _item_xml(f: dict[str, Any], now_dt: datetime) -> str:
    title = f"[{f['signal_status']}] {f['company']} ({f.get('sector','')}) — {f.get('open_roles',0)} open roles"
    link = f.get("career_url") or f.get("jobs_portal_url") or PORTAL_URL
    guid = _stable_guid(f["company"], f["signal_status"], f.get("first_seen", ""))
    pub_date = _rfc2822(f.get("first_seen", ""), now_dt)
    desc = _build_description(f)
    # Source evidence link (first source)
    source_xml = ""
    sources = f.get("sources") or []
    if sources and sources[0].get("url"):
        ev_url = escape(str(sources[0]["url"]))
        ev_label = escape(str(sources[0].get("label") or "Evidence"))
        source_xml = f"      <source url=\"{ev_url}\">{ev_label}</source>\n"
    return (
        "    <item>\n"
        f"      <title>{escape(title)}</title>\n"
        f"      <link>{escape(str(link))}</link>\n"
        f"      <guid isPermaLink=\"false\">{escape(guid)}</guid>\n"
        f"      <pubDate>{pub_date}</pubDate>\n"
        f"      <description>{escape(desc)}</description>\n"
        f"{source_xml}"
        "    </item>"
    )


def _channel_xml(title: str, link: str, desc: str, build_date_rfc: str, items_xml: list[str]) -> str:
    return (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<rss version="2.0">\n'
        "  <channel>\n"
        f"    <title>{escape(title)}</title>\n"
        f"    <link>{link}</link>\n"
        f"    <description>{escape(desc)}</description>\n"
        f"    <lastBuildDate>{build_date_rfc}</lastBuildDate>\n"
        + "\n".join(items_xml)
        + "\n  </channel>\n</rss>\n"
    )


# ── Main feed ─────────────────────────────────────────────────────────────

def write_alerts_rss(
    predictions_payload: dict[str, Any],
    output_path: Path,
    *,
    max_items: int = 30,
) -> Path:
    """Write main RSS feed + per-company + per-sector feeds + JSON Feed."""
    now_dt = datetime.now(timezone.utc)
    build_date = format_datetime(now_dt)

    forecasts = [
        f for f in predictions_payload.get("forecasts", [])
        if f.get("signal_status") in _SIGNAL_ACTIONABLE
    ][:max_items]

    # Main feed
    items_xml = [_item_xml(f, now_dt) for f in forecasts]
    rss_doc = _channel_xml(
        title="India-Startup-Pulse — Hiring, Expansion & Caution Radar",
        link=PORTAL_URL,
        desc="Open-source predictive signals for Indian startups. Heuristic estimates only — verify independently.",
        build_date_rfc=build_date,
        items_xml=items_xml,
    )
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(rss_doc, encoding="utf-8")

    # Per-company feeds
    _write_per_company_feeds(forecasts, output_path.parent, now_dt, build_date)

    # Per-sector feeds
    _write_per_sector_feeds(forecasts, output_path.parent, now_dt, build_date)

    # JSON Feed 1.1
    _write_json_feed(forecasts, output_path.parent / "feed.json", now_dt)

    return output_path


def _write_per_company_feeds(
    forecasts: list[dict[str, Any]],
    assets_dir: Path,
    now_dt: datetime,
    build_date: str,
) -> None:
    company_dir = assets_dir / "feeds" / "company"
    company_dir.mkdir(parents=True, exist_ok=True)
    for f in forecasts:
        sl = _slug(f["company"])
        items_xml = [_item_xml(f, now_dt)]
        rss = _channel_xml(
            title=f"India-Startup-Pulse — {f['company']}",
            link=f.get("career_url") or PORTAL_URL,
            desc=f"Hiring signal feed for {f['company']}. Open-source heuristic — verify independently.",
            build_date_rfc=build_date,
            items_xml=items_xml,
        )
        (company_dir / f"{sl}.xml").write_text(rss, encoding="utf-8")


def _write_per_sector_feeds(
    forecasts: list[dict[str, Any]],
    assets_dir: Path,
    now_dt: datetime,
    build_date: str,
) -> None:
    sector_dir = assets_dir / "feeds" / "sector"
    sector_dir.mkdir(parents=True, exist_ok=True)
    by_sector: dict[str, list[dict[str, Any]]] = {}
    for f in forecasts:
        sec = str(f.get("sector") or "other")
        by_sector.setdefault(sec, []).append(f)
    for sec, sec_forecasts in by_sector.items():
        sl = _slug(sec)
        items_xml = [_item_xml(f, now_dt) for f in sec_forecasts]
        rss = _channel_xml(
            title=f"India-Startup-Pulse — {sec} Sector Signals",
            link=PORTAL_URL,
            desc=f"Hiring signals for {sec} startups. Open-source heuristic — verify independently.",
            build_date_rfc=build_date,
            items_xml=items_xml,
        )
        (sector_dir / f"{sl}.xml").write_text(rss, encoding="utf-8")


def _write_json_feed(
    forecasts: list[dict[str, Any]],
    output_path: Path,
    now_dt: datetime,
) -> None:
    """JSON Feed 1.1 — https://www.jsonfeed.org/version/1.1/"""
    items: list[dict[str, Any]] = []
    for f in forecasts:
        pub = f.get("first_seen") or now_dt.strftime("%Y-%m-%dT%H:%M:%SZ")
        # Normalise to full ISO-8601
        if len(pub) == 10:
            pub = pub + "T00:00:00Z"
        evidence_links = [
            {"url": s["url"], "title": s.get("label", "")}
            for s in (f.get("sources") or [])
            if s.get("url")
        ]
        items.append({
            "id": _stable_guid(f["company"], f["signal_status"], f.get("first_seen", "")),
            "url": f.get("career_url") or PORTAL_URL,
            "title": f"[{f['signal_status']}] {f['company']} — {f.get('open_roles', 0)} open roles",
            "content_text": _build_description(f),
            "date_published": pub,
            "tags": [f.get("sector", ""), f["signal_status"]],
            "_evidence": evidence_links,
        })
    feed = {
        "version": "https://jsonfeed.org/version/1.1",
        "title": "India-Startup-Pulse — Hiring & Expansion Signals",
        "home_page_url": PORTAL_URL,
        "feed_url": PORTAL_URL.rstrip("/") + "/assets/feed.json",
        "description": "Open-source predictive hiring signals for Indian startups. Heuristic estimates only.",
        "items": items,
    }
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(json.dumps(feed, indent=2, ensure_ascii=False), encoding="utf-8")
