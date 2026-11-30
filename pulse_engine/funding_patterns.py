"""Funding-to-hiring pattern analyzer, Indian startup master overview & news-based role predictor."""

from __future__ import annotations

import re
from collections import Counter
from datetime import datetime, timezone
from typing import Any


STAGE_PATTERNS: list[dict[str, Any]] = [
    {
        "stage_key": "seed",
        "label": "Pre-Seed / Seed / Angel",
        "hiring_lag": "1–4 weeks post-round",
        "primary_focus": "MVP, initial 10–50 customers, founding team",
        "mindset": "High-agency generalists over narrow specialists",
        "base_roles": [
            "Founding Full-Stack Engineer",
            "Applied AI / ML Builder",
            "Founding Product / Growth Lead",
            "Founder's Office (Generalist)",
        ],
    },
    {
        "stage_key": "series_a",
        "label": "Series A",
        "hiring_lag": "3–8 weeks post-round",
        "primary_focus": "Repeatable PMF, first middle-management layer, scalable infra",
        "mindset": "Playbook builders & metric-driven execution",
        "base_roles": [
            "Senior Backend / Infra Engineer",
            "Product Manager (Core)",
            "Enterprise AE / Performance Marketing",
            "DevOps / Security Engineer",
        ],
    },
    {
        "stage_key": "series_b_plus",
        "label": "Series B / C+ (Growth & Scaleup)",
        "hiring_lag": "4–12 weeks post-round",
        "primary_focus": "Multi-city / global expansion, revenue leadership, compliance",
        "mindset": "Deep domain specialists, Directors & VPs",
        "base_roles": [
            "Staff Software / Data Platform Engineer",
            "VP / Head of Sales & Revenue",
            "Financial Controller / Compliance Lead",
            "City / Category Operations Lead",
        ],
    },
    {
        "stage_key": "pre_ipo",
        "label": "Pre-IPO / Public Track",
        "hiring_lag": "Ongoing / Quarterly headcount",
        "primary_focus": "SEBI DRHP readiness, SOC2/InfoSec, margin & governance",
        "mindset": "Audit-ready systems & enterprise governance",
        "base_roles": [
            "Principal Platform / SRE Engineer",
            "InfoSec & Compliance Manager",
            "FP&A / Investor Relations Lead",
            "Corporate Legal Counsel",
        ],
    },
]

_SECTOR_ROLE_BOOST: dict[str, list[str]] = {
    "AI / Agents & Infra": ["Founding AI / LLM Engineer", "MLOps / Inference Engineer"],
    "Fintech & Payments": ["Risk & Credit Underwriting Lead", "Compliance / RBI Regulatory Lead"],
    "D2C & Quick Commerce": ["Supply Chain & Dark Store Ops Lead", "Brand / Performance Marketer"],
    "EV, Climate & Deeptech": ["Embedded / Firmware Engineer", "Manufacturing & Supply Ops Lead"],
    "B2B SaaS & DevTools": ["Solutions Engineer", "Enterprise Account Executive"],
    "Healthtech & Bio": ["Clinical / Regulatory Ops Lead", "Data & Integrations Engineer"],
}


def _bucket_stage(stage_str: str) -> str:
    s = (stage_str or "").lower()
    if any(k in s for k in ("ipo", "public", "listed")):
        return "pre_ipo"
    if any(k in s for k in ("series b", "series c", "series d", "series e", "growth", "scaleup", "late", "unicorn")):
        return "series_b_plus"
    if "series a" in s or "pre-series b" in s:
        return "series_a"
    return "seed"


def _predict_roles_for_news(
    *,
    event_type: str,
    round_stage: str,
    sector: str,
    matched_forecast: dict[str, Any] | None,
) -> list[str]:
    if matched_forecast and matched_forecast.get("predicted_next_roles"):
        return list(matched_forecast["predicted_next_roles"])[:4]

    if event_type == "IPO / Public Track":
        sk = "pre_ipo"
    elif event_type == "Layoff / Caution":
        return [
            "Revenue-Critical AE / Retention Lead",
            "Core Systems Generalist (Verify Budget)",
            "Finance / Restructuring Ops",
        ]
    else:
        sk = _bucket_stage(round_stage)

    pattern = next((p for p in STAGE_PATTERNS if p["stage_key"] == sk), STAGE_PATTERNS[0])
    boost = _SECTOR_ROLE_BOOST.get(sector, [])
    return list(dict.fromkeys([*boost, *pattern["base_roles"]]))[:4]


def build_funding_overview_payload(
    *,
    predictions_payload: dict[str, Any],
    companies_registry: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Build master overview of Indian startups, stage funding patterns, and news->role predictions."""
    forecasts: list[dict[str, Any]] = predictions_payload.get("forecasts") or []
    news_digest: list[dict[str, Any]] = predictions_payload.get("news_digest") or []

    # Index forecasts by lowercase company name for fast lookup
    forecast_by_name: dict[str, dict[str, Any]] = {
        str(f.get("company") or "").strip().lower(): f for f in forecasts
    }

    # 1. Master Overview breakdowns
    maturity_counts: Counter[str] = Counter()
    maturity_roles: Counter[str] = Counter()
    city_counts: Counter[str] = Counter()
    city_roles: Counter[str] = Counter()
    sector_counts: Counter[str] = Counter()
    sector_roles: Counter[str] = Counter()
    ats_counts: Counter[str] = Counter()
    stage_entity_counts: Counter[str] = Counter()
    stage_open_roles: Counter[str] = Counter()

    for f in forecasts:
        mat = str(f.get("maturity") or _bucket_stage(str(f.get("stage") or "")))
        open_r = int(f.get("open_roles") or 0)
        maturity_counts[mat] += 1
        maturity_roles[mat] += open_r

        city = str(f.get("city_hub") or "Unknown").split("/")[0].strip()
        city_counts[city] += 1
        city_roles[city] += open_r

        sec = str(f.get("sector") or "Indian Tech Startup")
        sector_counts[sec] += 1
        sector_roles[sec] += open_r

        sk = _bucket_stage(str(f.get("stage") or ""))
        stage_entity_counts[sk] += 1
        stage_open_roles[sk] += open_r

    for c in companies_registry or []:
        ats_counts[str(c.get("ats_type") or "unknown")] += 1

    master_overview = {
        "total_startups": len(forecasts),
        "total_open_roles": sum(int(f.get("open_roles") or 0) for f in forecasts),
        "by_maturity": [
            {"maturity": k, "startups": v, "open_roles": maturity_roles[k]}
            for k, v in maturity_counts.most_common()
        ],
        "by_city": [
            {"city": k, "startups": v, "open_roles": city_roles[k]}
            for k, v in city_counts.most_common(10)
        ],
        "by_sector": [
            {"sector": k, "startups": v, "open_roles": sector_roles[k]}
            for k, v in sector_counts.most_common()
        ],
        "by_ats": [
            {"ats_type": k, "startups": v}
            for k, v in ats_counts.most_common()
        ],
        "macro_context_notes": [
            "Bengaluru remains the primary AI & DeepTech hub (~43-47% of national VC funding in 2025-2026).",
            "Mumbai anchors Fintech (Lending/WealthTech) and D2C/Consumer consolidation.",
            "Delhi-NCR (Gurugram/Noida) leads Quick Commerce, B2B Enterprise & Consumer Tech.",
            "2025-2026 capital pattern: fewer total deals with larger, unit-economics-focused cheques.",
        ],
    }

    # 2. Enriched Funding Stage Patterns
    funding_patterns: list[dict[str, Any]] = []
    for p in STAGE_PATTERNS:
        sk = p["stage_key"]
        st_cnt = stage_entity_counts[sk]
        rl_cnt = stage_open_roles[sk]
        funding_patterns.append({
            **p,
            "tracked_startups": st_cnt,
            "live_open_roles": rl_cnt,
            "avg_open_roles": round(rl_cnt / st_cnt, 1) if st_cnt else 0.0,
        })

    # 3. Funding-News -> Role Predictor
    funding_role_predictions: list[dict[str, Any]] = []
    actionable_events = {"Funding Round", "Expansion / M&A", "IPO / Public Track", "Acquisition", "Layoff / Caution"}
    for item in news_digest:
        ev = str(item.get("event_type") or "")
        if ev not in actionable_events:
            continue
        comp_hint = str(item.get("company_hint") or "").strip()
        matched_f = forecast_by_name.get(comp_hint.lower()) if comp_hint else None
        if not matched_f and comp_hint:
            # fuzzy prefix match
            for k, v in forecast_by_name.items():
                if len(comp_hint) >= 3 and (comp_hint.lower() in k or k.startswith(comp_hint.lower())):
                    matched_f = v
                    break

        round_stage = str(item.get("round_stage") or (matched_f.get("stage") if matched_f else "") or "Growth / Unspecified")
        sector = str(item.get("sector") or (matched_f.get("sector") if matched_f else "") or "Indian Tech Startup")
        predicted_roles = _predict_roles_for_news(
            event_type=ev,
            round_stage=round_stage,
            sector=sector,
            matched_forecast=matched_f,
        )
        open_r = int(matched_f.get("open_roles") or 0) if matched_f else 0
        if ev == "Layoff / Caution":
            hiring_window = "Verify Team Scope / Freeze Watch"
        elif open_r > 0:
            hiring_window = f"Active Now ({open_r} live ATS roles)"
        else:
            hiring_window = "Pre-ATS Window (Est. 2–6 weeks post-announcement)"

        funding_role_predictions.append({
            "company": comp_hint or "Ecosystem / Multi-Startup",
            "event_type": ev,
            "round_stage": round_stage,
            "amount_label": str(item.get("amount_label") or ""),
            "sector": sector,
            "source": str(item.get("source") or "RSS"),
            "published": str(item.get("published") or ""),
            "title": str(item.get("title") or ""),
            "link": str(item.get("link") or ""),
            "hiring_window": hiring_window,
            "predicted_roles": predicted_roles,
            "tracked_in_ats": matched_f is not None,
            "career_url": (matched_f.get("career_url") if matched_f else "") or "",
        })

    return {
        "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "disclaimer": predictions_payload.get("disclaimer") or "Open-Source Heuristic Signal Estimate Only — Verify independently.",
        "master_overview": master_overview,
        "funding_patterns": funding_patterns,
        "funding_role_predictions": funding_role_predictions,
    }
