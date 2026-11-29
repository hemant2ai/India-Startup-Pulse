"""Generate RSS 2.0 alerts feed for India-Startup-Pulse."""

from __future__ import annotations

from email.utils import format_datetime
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from xml.sax.saxutils import escape


def write_alerts_rss(
    predictions_payload: dict[str, Any],
    output_path: Path,
    *,
    max_items: int = 30,
) -> Path:
    now_rfc = format_datetime(datetime.now(timezone.utc))
    forecasts = [
        f for f in predictions_payload.get("forecasts", [])
        if f["signal_status"] in ("Expansion Wave", "Pre-ATS Cold-Pitch Window", "Pre-IPO / Liquidity Track", "Verify Runway / Caution")
    ][:max_items]

    items_xml: list[str] = []
    for f in forecasts:
        title = f"[{f['signal_status']}] {f['company']} ({f['sector']}) — {f['open_roles']} open roles"
        link = f.get("career_url") or f.get("jobs_portal_url") or "https://hemant2ai.github.io/India-Startup-Pulse/"
        desc = (
            f"{f['layman_summary']} | Risk: {f['layoff_freeze_risk']} | "
            f"Predicted roles: {', '.join(f['predicted_next_roles'][:3])}. "
            f"Note: Open-source heuristic signal; verify independently."
        )
        items_xml.append(
            "    <item>\n"
            f"      <title>{escape(title)}</title>\n"
            f"      <link>{escape(str(link))}</link>\n"
            f"      <guid isPermaLink=\"false\">{escape(f['company'])}::{escape(f['signal_status'])}</guid>\n"
            f"      <pubDate>{now_rfc}</pubDate>\n"
            f"      <description>{escape(desc)}</description>\n"
            "    </item>"
        )

    rss_doc = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<rss version="2.0">\n'
        "  <channel>\n"
        "    <title>India-Startup-Pulse — Hiring, Expansion &amp; Caution Radar</title>\n"
        "    <link>https://hemant2ai.github.io/India-Startup-Pulse/</link>\n"
        "    <description>Open-source predictive signals for Indian startups. Heuristic estimates only — verify independently.</description>\n"
        f"    <lastBuildDate>{now_rfc}</lastBuildDate>\n"
        + "\n".join(items_xml)
        + "\n  </channel>\n</rss>\n"
    )
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(rss_doc, encoding="utf-8")
    return output_path
