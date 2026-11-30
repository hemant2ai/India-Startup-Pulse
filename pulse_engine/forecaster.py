"""Multi-signal startup forecasting: role demand, layoff/freeze caution, expansion hubs & offer Q&A."""

from __future__ import annotations

import re
import yaml
from pathlib import Path
from pulse_engine.signal_model import Signal, EvidenceItem, STATUS_TO_TYPE, RULES_VERSION
from pulse_engine.snapshot_store import SnapshotStore
from pulse_engine.scorer import PredictionLog
from pulse_engine.peer_roles import get_peer_role_predictions
from collections import Counter
from datetime import datetime, timezone
from typing import Any

from pulse_engine.signal_model import Signal, EvidenceItem, STATUS_TO_TYPE, RULES_VERSION

_FUNDING_WORDS = re.compile(
    r"\b(raises?|raised|secures?|secured|closes?|lands?|nabs?|bags?|seed|series\s+[a-e]|pre-series|funding|grant)\b",
    re.I,
)
_IPO_WORDS = re.compile(r"\b(ipo|drhp|sebi|public company|listed|buyback|esop liquidity|esop buyback)\b", re.I)
_CAUTION_WORDS = re.compile(
    r"(?:\b(?:layoff|layoffs|laid\s+off|downsize|downsizing|shut\s*down|shuts\s+down|halts\s+operations)\b|\bcuts?\s+\d+%)",
    re.I,
)
_EXPANSION_WORDS = re.compile(
    r"\b(expands?|expansion|launches|enters|new office|dark store|tier-2|tier 2|global|us market|mena|dubai|hiring spree|acquires?)\b",
    re.I,
)
_AMOUNT_RE = re.compile(r"([$€£]\s*\d+(?:\.\d+)?\s*(?:M|Mn|million|B|k)|(?:₹|Rs\.?|INR)\s*\d+(?:\.\d+)?\s*(?:Cr|Crore|L|Lakh)?)\b", re.I)
_STAGE_RE = re.compile(r"\b(Pre-Seed|Extended\s+Seed|Seed|Series\s+[A-E]|Pre-Series\s+[A-C]|Shark Tank|WTFund|IPO)\b", re.I)
_COMPANY_RE = re.compile(r"^(?:[A-Za-z&.\- ]{0,36}?\bstartup\s+)?([A-Z][A-Za-z0-9.&\- ]{1,28}?)\s+(?:raises?|secures?|closes?|lands?|nabs?|bags?|converts?|plans?|acquires?|expands?|cuts?|lays\s+off|shuts)\b")


def _parse_date(iso_str: str, fallback: datetime) -> datetime:
    s = (iso_str or "").strip()
    if not s:
        return fallback
    try:
        if len(s) == 10:
            return datetime.fromisoformat(s).replace(tzinfo=timezone.utc)
        return datetime.fromisoformat(s.replace("Z", "+00:00"))
    except ValueError:
        return fallback


def _classify_news_item(item: dict[str, Any]) -> dict[str, Any]:
    title = str(item.get("title") or "")
    summary = str(item.get("summary") or "")
    blob = f"{title} {summary}"

    if item.get("event_type"):
        ev = str(item["event_type"])
    elif _CAUTION_WORDS.search(blob):
        ev = "Layoff / Caution"
    elif _IPO_WORDS.search(blob):
        ev = "IPO / Public Track"
    elif _EXPANSION_WORDS.search(blob) and not _FUNDING_WORDS.search(blob):
        ev = "Expansion / M&A"
    elif _FUNDING_WORDS.search(blob):
        ev = "Funding Round"
    else:
        ev = "Ecosystem Signal"

    comp = str(item.get("company_hint") or "").strip()
    if not comp:
        m = _COMPANY_RE.match(title)
        if m:
            comp = m.group(1).strip()

    amt = str(item.get("amount_label") or "")
    if not amt:
        ma = _AMOUNT_RE.search(blob)
        if ma:
            amt = ma.group(1).strip()

    stg = str(item.get("round_stage") or "")
    if not stg:
        ms = _STAGE_RE.search(blob)
        if ms:
            stg = ms.group(1).strip()

    sector = str(item.get("sector") or _infer_sector(blob))
    return {
        **item,
        "company_hint": comp,
        "amount_label": amt,
        "round_stage": stg,
        "event_type": ev,
        "sector": sector,
    }


def _infer_sector(text: str) -> str:
    low = text.lower()
    if any(k in low for k in ("ai", "agent", "llm", "genai", "voice", "ml")):
        return "AI / Agents & Infra"
    if any(k in low for k in ("fintech", "upi", "pay", "lending", "credit", "bank", "wealth")):
        return "Fintech & Payments"
    if any(k in low for k in ("d2c", "quick commerce", "commerce", "retail", "fashion", "consumer", "food")):
        return "D2C & Quick Commerce"
    if any(k in low for k in ("ev", "battery", "climate", "solar", "space", "drone", "manufacturing")):
        return "EV, Climate & Deeptech"
    if any(k in low for k in ("saas", "cloud", "devtools", "security", "b2b")):
        return "B2B SaaS & DevTools"
    if any(k in low for k in ("health", "med", "bio", "pharma")):
        return "Healthtech & Bio"
    return "Indian Tech Startup"


def _predict_roles_for_startup(
    *,
    stage: str,
    sector: str,
    signal_status: str,
    existing_tracks: dict[str, int],
    open_roles: int,
) -> list[str]:
    low_stg = stage.lower()
    low_sec = sector.lower()
    if signal_status == "Pre-IPO / Liquidity Track" or "ipo" in low_stg:
        base = ["Staff Platform / SRE Engineer", "Financial Controller / FP&A", "InfoSec & SOC2 Compliance", "Corporate Legal Counsel"]
    elif signal_status == "Reported Caution News":
        base = ["Revenue-Critical AE / Key Accounts", "Retention & Support Lead", "Core Systems Generalist (Ask HR Scope)"]
    elif "early" in low_stg or "seed" in low_stg or open_roles <= 3:
        base = ["Founding Full-Stack Engineer", "Applied AI / ML Builder", "First GTM / Founder's Office", "Product Engineer"]
    elif "series a" in low_stg or "series b" in low_stg:
        base = ["Senior Backend / Distributed Systems", "Product Manager (Core)", "Enterprise AE / Solutions Engineer", "Growth / Lifecycle Lead"]
    else:
        base = ["Staff Software Engineer", "ML / Data Platform Engineer", "Category / Regional Ops Lead", "Enterprise GTM Manager"]

    if "d2c" in low_sec or "commerce" in low_sec or "ev" in low_sec:
        base = [r if "Enterprise AE" not in r else "Supply Chain & City Ops Lead" for r in base]
        if "Brand / Performance Marketer" not in base:
            base.append("Brand / Performance Marketer")

    # Prioritize roles NOT currently saturated on their ATS if open roles exist
    missing_bonus = []
    if existing_tracks.get("AI / ML & Agents", 0) == 0 and "AI" in sector:
        missing_bonus.append("Founding AI Engineer")
    if existing_tracks.get("Product Management", 0) == 0 and open_roles >= 5:
        missing_bonus.append("Technical Product Manager")
    return list(dict.fromkeys([*missing_bonus, *base]))[:4]


def build_predictions_payload(
    *,
    hub_data: dict[str, Any],
    history_data: dict[str, Any],
    live_rss: list[dict[str, Any]],
    sources_cfg: dict[str, Any],
    suppressions: dict[str, Any] | None = None,
    warnings: list[str] | None = None,
    snapshot_store: SnapshotStore | None = None,
    companies_registry: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Combine ATS longitudinal state + funding/regulatory/caution RSS into forecasts."""
    supp = suppressions or {}
    excluded = {str(c).strip().lower() for c in (supp.get("excluded_companies") or []) if str(c).strip()}
    verified_map = {str(k).strip().lower(): v for k, v in (supp.get("verified_overrides") or {}).items() if isinstance(v, dict)}
    now = _parse_date(str(hub_data.get("generated_at") or ""), datetime.now(timezone.utc))
    job_first_seen: dict[str, str] = history_data.get("job_first_seen") or {}
    jobs: list[dict[str, Any]] = hub_data.get("jobs") or []
    startups: list[dict[str, Any]] = hub_data.get("startups") or []
    jobs_portal_url = sources_cfg.get("jobs_portal_url", "https://hemant2ai.github.io/India-Startups-Hiring/")

    # Merge upstream funding_news with freshly fetched RSS, deduplicated by title
    raw_news = [*live_rss, *(hub_data.get("funding_news") or [])]
    seen_titles: set[str] = set()
    news_items: list[dict[str, Any]] = []
    for raw in raw_news:
        t_key = re.sub(r"\W+", "", str(raw.get("title") or "").lower())
        if not t_key or t_key in seen_titles:
            continue
        seen_titles.add(t_key)
        news_items.append(_classify_news_item(raw))

    # Index jobs per company (normalizing lowercase keys)
    jobs_by_comp: dict[str, list[dict[str, Any]]] = {}
    for j in jobs:
        cname = str(j.get("Company") or "").strip().lower()
        if cname:
            jobs_by_comp.setdefault(cname, []).append(j)

    # Index news mentions per company keyword
    news_by_comp: dict[str, list[dict[str, Any]]] = {}
    for n in news_items:
        chint = str(n.get("company_hint") or "").strip().lower()
        if chint:
            news_by_comp.setdefault(chint, []).append(n)

    forecasts: list[dict[str, Any]] = []
    tracked_names: set[str] = set()

    def _slug(name: str) -> str:
        return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")

    reg_by_slug: dict[str, dict[str, Any]] = {
        str(c.get("slug") or ""): c for c in (companies_registry or []) if c.get("slug")
    }

    def _evaluate_entity(
        *,
        company: str,
        ecosystem: str,
        stage: str,
        vc_backers: str,
        city_hub: str,
        industry: str,
        career_link: str,
        website: str,
        open_roles_hint: int,
        hiring_delta: int,
        link_status: str,
        matched_news: list[dict[str, Any]],
        ats_source: str = "",
    ) -> dict[str, Any]:
        from datetime import timedelta
        c_slug = _slug(company)
        reg_entry = reg_by_slug.get(c_slug, {})
        c_low = company.lower()
        c_jobs = jobs_by_comp.get(c_low, [])
        open_roles = len(c_jobs) if c_jobs else open_roles_hint
        track_counts = dict(Counter(j.get("Role Track") or "Generalist / Ops" for j in c_jobs))
        cities_active = sorted({str(j.get("City Hub") or city_hub) for j in c_jobs} or {city_hub})
        work_modes = dict(Counter(j.get("Work Mode") or "Onsite" for j in c_jobs))

        fresh_14d = 0
        stale_45d = 0
        earliest_job_seen = ""
        for j in c_jobs:
            link = str(j.get("Application Link") or "")
            seen_iso = str(j.get("first_seen") or job_first_seen.get(link) or "")
            if seen_iso:
                if not earliest_job_seen or seen_iso < earliest_job_seen:
                    earliest_job_seen = seen_iso
                age_days = max(0, (now - _parse_date(seen_iso, now)).days)
                if age_days <= 14:
                    fresh_14d += 1
                elif age_days >= 45:
                    stale_45d += 1

        snap_delta: dict[str, Any] = {}
        if snapshot_store is not None:
            snap_delta = snapshot_store.compute_delta(c_slug, as_of_date=now.strftime("%Y-%m-%d"))

        # Filter caution news for 90-day expiry
        active_caution_news = []
        for n in matched_news:
            if n["event_type"] == "Layoff / Caution":
                pub_dt = _parse_date(str(n.get("published") or ""), now)
                if (now - pub_dt).days <= 90:
                    active_caution_news.append(n)

        has_caution_news = len(active_caution_news) > 0
        caution_sources = {str(n.get("source") or "").strip().lower() for n in active_caution_news if n.get("source")}
        has_ipo_news = any(n["event_type"] == "IPO / Public Track" for n in matched_news) or "ipo" in stage.lower()
        has_funding_news = any(n["event_type"] == "Funding Round" for n in matched_news)
        has_exp_news = any(n["event_type"] == "Expansion / M&A" for n in matched_news)

        # Determine primary signal status safely: Caution applies ONLY to cited restructuring/layoff press reports
        reasons: list[str] = []
        caveats: list[str] = []
        if reg_entry.get("maturity") in ("late_stage", "public"):
            caveats.append(f"{reg_entry['maturity']}_company")
        if snap_delta and snap_delta.get("evergreen_job_ids"):
            caveats.append("evergreen_role")

        risk = "No cited caution news found (coverage is limited)"
        rule_id = "steady_v2"
        expires_at: str | None = None

        if has_caution_news:
            status = "Reported Caution News"
            risk = "Check Cited Press Report"
            rule_id = "caution_press_v2"
            latest_caution_dt = max(_parse_date(str(n.get("published") or ""), now) for n in active_caution_news)
            expires_at = (latest_caution_dt + timedelta(days=90)).strftime("%Y-%m-%d")
            if len(caution_sources) < 2:
                caveats.append("single_source_press_report")
            reasons.append("Matched layoff/restructuring news coverage in public RSS feeds (see clickable source below).")
        elif has_ipo_news:
            status = "Pre-IPO / Liquidity Track"
            risk = "No cited caution news found (coverage is limited)"
            rule_id = "pre_ipo_v2"
            reasons.append("Public conversion / SEBI DRHP / ESOP liquidity track detected in open filings & press.")
        elif has_funding_news and open_roles == 0:
            status = "Pre-ATS Cold-Pitch Window"
            risk = "No cited caution news found (coverage is limited)"
            rule_id = "pre_ats_v2"
            reasons.append("Recent funding/announcement without live ATS job reqs yet (ideal 2–6 week direct founder pitch window).")
        elif (
            (snap_delta and snap_delta.get("is_expansion_eligible"))
            or has_funding_news
            or has_exp_news
            or hiring_delta > 0
            or fresh_14d >= 3
        ):
            status = "Expansion Wave"
            risk = "No cited caution news found (coverage is limited)"
            rule_id = "expansion_v2"
            if fresh_14d > 0:
                reasons.append(f"{fresh_14d} fresh role(s) added in last 14 days across {len(cities_active)} hub(s).")
            if has_funding_news or has_exp_news:
                reasons.append("Backed by recent capital inflow or market expansion coverage.")
        elif open_roles > 0 and stale_45d == open_roles and fresh_14d == 0:
            status = "Steady / Evergreen Reqs"
            risk = "Insufficient data"
            rule_id = "evergreen_v2"
            caveats.append("evergreen_role")
            reasons.append(f"{open_roles} open role(s) have stayed posted >=45 days (common for ongoing talent pipelines; verify timeline with HR).")
        elif open_roles > 0:
            status = "Steady Selective Hiring"
            risk = "No cited caution news found (coverage is limited)"
            rule_id = "steady_v2"
            reasons.append(f"{open_roles} active ATS posting(s) sustained cleanly.")
        elif link_status in ("broken", "unreachable"):
            status = "ATS Link Unverified"
            risk = "Insufficient data"
            rule_id = "link_unverified_v2"
            reasons.append(f"Automated link check returned '{link_status}' (sites often block bots or host jobs elsewhere; check official website directly).")
        else:
            status = "Quiet / Unconfirmed ATS"
            risk = "Insufficient data"
            rule_id = "quiet_v2"
            reasons.append("No active ATS job postings matched on tracked boards (may hire via referrals, LinkedIn, or direct outreach).")

        # Confidence reflects evidence corroboration across independent layers
        evidence_layers = int(open_roles > 0) + int(bool(matched_news)) + int(fresh_14d > 0 or stale_45d > 0)
        confidence = "High" if evidence_layers >= 3 else ("Medium" if evidence_layers == 2 else "Low")

        # Predict expansion hub & next roles
        predicted_roles = _predict_roles_for_startup(
            stage=stage,
            sector=industry,
            signal_status=status,
            existing_tracks=track_counts,
            open_roles=open_roles,
        )
        predicted_hubs = list(dict.fromkeys([*cities_active, "Remote / Hybrid India" if work_modes.get("Remote", 0) > 0 else city_hub]))[:3]

        # Interview / offer sanity check questions tailored to exact state
        questions = [
            "What is your current cash runway in months and target path to break-even?",
        ]
        if status == "Pre-IPO / Liquidity Track":
            questions.append("With public-listing preparations underway, what is the expected ESOP exercise/liquidity timeline?")
        elif status == "Reported Caution News":
            questions.append("Public news reported team changes recently—is this team net-new growth or unaffected core operations?")
            questions.append("Have hiring budgets for this department been signed off for the next 2 quarters?")
        elif status == "Pre-ATS Cold-Pitch Window":
            questions.append("Given the recent funding announcement, which 1–2 hires unlock your next 6-month milestone fastest?")
        else:
            questions.append(f"How will success for a {predicted_roles[0]} be measured in the first 90 days?")
        if stale_45d > 0 and open_roles > 0:
            questions.append(f"I noticed {stale_45d} opening(s) listed for 45+ days—is the team actively interviewing right now?")

        # Plain-English layman summary
        if status == "Expansion Wave":
            layman_summary = f"Actively expanding ({fresh_14d} recent roles). Good window to apply or pitch directly."
        elif status == "Pre-ATS Cold-Pitch Window":
            layman_summary = "Just in the news for capital/growth, careers page not populated yet—reach founders directly this week."
        elif status == "Pre-IPO / Liquidity Track":
            layman_summary = "Preparing toward public markets; tends to bring mature systems/compliance roles and clearer equity value."
        elif status == "Reported Caution News":
            layman_summary = "Public press recently reported restructuring/layoff news (cited below)—verify current team scope before switching."
        elif status == "Steady / Evergreen Reqs":
            layman_summary = f"{open_roles} role(s) open >=45 days (typical evergreen pipeline); ask HR about active interview timelines."
        elif status == "ATS Link Unverified":
            layman_summary = "Automated script couldn't fetch this careers URL directly (often anti-bot protection); check their official site directly."
        elif status == "Steady Selective Hiring":
            layman_summary = f"Healthy steady hiring ({open_roles} open roles); no restructuring flags spotted in open data."
        else:
            layman_summary = "Tracked startup currently showing 0 automated ATS roles (may hire via referrals or unindexed portals)."

        sample_jobs = [
            {
                "title": j.get("Role/Title"),
                "track": j.get("Role Track"),
                "city": j.get("City Hub"),
                "url": j.get("Application Link"),
                "posted": j.get("Posted Date"),
            }
            for j in c_jobs[:5]
        ]

        source_links = [
            {"label": f"{n.get('source')} ({n.get('published', '')})", "url": n.get("link"), "headline": n.get("title")}
            for n in matched_news[:3] if n.get("link")
        ]
        if career_link:
            source_links.append({"label": f"Careers ({ecosystem})", "url": career_link, "headline": f"{open_roles} public openings"})

        override = verified_map.get(c_low)
        founder_verified = bool(override)
        right_of_reply_url = ""
        if override:
            status = str(override.get("signal_status") or ("Steady Selective Hiring" if open_roles > 0 else "Bootstrapped / Profitable Verified"))
            risk = str(override.get("layoff_freeze_risk") or "No cited caution news found (Founder Verified)")
            layman_summary = str(override.get("note") or layman_summary)
            right_of_reply_url = str(override.get("reply_url") or override.get("proof_url") or "")
            reasons.insert(0, f"Founder / official correction recorded: {override.get('note', 'Verified status')}")
            if override.get("proof_url"):
                source_links.insert(0, {"label": "Official Founder Verification", "url": override["proof_url"], "headline": status})

        first_seen_date = (earliest_job_seen[:10] if earliest_job_seen else now.strftime("%Y-%m-%d"))
        ev_items: list[EvidenceItem] = []
        if open_roles > 0 or hiring_delta != 0:
            ev_items.append(
                EvidenceItem(
                    kind="ats_diff",
                    net_new_30d=fresh_14d,
                    baseline_open=max(0, open_roles - fresh_14d),
                    source=ats_source or reg_entry.get("ats_type") or ecosystem,
                )
            )
        for n in matched_news[:3]:
            ev_items.append(
                EvidenceItem(
                    kind="news",
                    url=n.get("link"),
                    title=n.get("title"),
                    published_at=n.get("published"),
                    outlet=n.get("source"),
                )
            )

        sig_obj = Signal(
            company=c_slug,
            type=STATUS_TO_TYPE.get(status, "quiet"),
            state="active",
            first_seen=first_seen_date,
            rule_id=rule_id,
            rules_version=RULES_VERSION,
            evidence=ev_items,
            confidence=confidence.lower(),
            caveats=list(dict.fromkeys(caveats)),
            expires_at=expires_at,
        )

        return {
            "company": company,
            "slug": c_slug,
            "ecosystem": ecosystem,
            "stage": stage,
            "maturity": reg_entry.get("maturity", ""),
            "sectors": reg_entry.get("sectors", []),
            "sector": industry,
            "vc_backers": vc_backers,
            "city_hub": city_hub,
            "signal_status": status,
            "first_seen": first_seen_date,
            "confidence": confidence,
            "layoff_freeze_risk": risk,
            "founder_verified": founder_verified,
            "right_of_reply_url": right_of_reply_url,
            "layman_summary": layman_summary,
            "reasons": reasons,
            "open_roles": open_roles,
            "fresh_roles_14d": fresh_14d,
            "stale_roles_45d": stale_45d,
            "hiring_delta": hiring_delta,
            "predicted_next_roles": predicted_roles,
            "predicted_hubs": predicted_hubs,
            "due_diligence_questions": questions,
            "direct_jobs_available": len(c_jobs) > 0 or open_roles > 0,
            "career_url": career_link or website,
            "jobs_portal_url": jobs_portal_url,
            "sample_open_jobs": sample_jobs,
            "sources": source_links,
            "signal": sig_obj.to_dict(),
            "disclaimer": sources_cfg.get("disclaimer", ""),
        }

    # 1. Evaluate every tracked startup from India-Startups-Hiring
    for st in startups:
        comp = str(st.get("Company") or "").strip()
        if not comp or comp.lower() in excluded:
            continue
        c_low = comp.lower()
        tracked_names.add(c_low)
        # Match news where company_hint appears inside startup name or vice versa
        matched = []
        for ch_key, ch_items in news_by_comp.items():
            if len(ch_key) >= 3 and (ch_key in c_low or c_low.startswith(ch_key)):
                matched.extend(ch_items)
        forecasts.append(
            _evaluate_entity(
                company=comp,
                ecosystem=str(st.get("Ecosystem") or "Indian Startup"),
                stage=str(st.get("Stage") or "Seed / Growth"),
                vc_backers=str(st.get("VC Backers") or "Indian VC"),
                city_hub=str(st.get("City Hub") or "Bengaluru"),
                industry=str(st.get("Industry") or "Tech Startup"),
                career_link=str(st.get("Career Link") or ""),
                website=str(st.get("Website") or ""),
                open_roles_hint=int(st.get("Open Roles") or 0),
                hiring_delta=int(st.get("hiring_delta") or 0),
                link_status=str(st.get("link_status") or "unknown"),
                matched_news=matched,
                ats_source=str(st.get("ATS Source") or ""),
            )
        )

    # 2. Add news-only companies not yet in tracked directory (Pre-ATS & Caution watchlist)
    for ch_key, ch_items in news_by_comp.items():
        if any(ch_key in tn or tn.startswith(ch_key) for tn in tracked_names):
            continue
        top_n = ch_items[0]
        comp = str(top_n["company_hint"]).strip()
        if len(comp) < 3 or comp.lower() in ("india", "weekly", "startup", "report") or comp.lower() in excluded:
            continue
        forecasts.append(
            _evaluate_entity(
                company=comp,
                ecosystem=f"News Radar ({top_n.get('source', 'RSS')})",
                stage=top_n.get("round_stage") or "Reported in News",
                vc_backers=top_n.get("amount_label") or "Reported Signal",
                city_hub="Bengaluru / Pan-India",
                industry=top_n.get("sector") or "Indian Tech Startup",
                career_link="",
                website="",
                open_roles_hint=0,
                hiring_delta=0,
                link_status="untracked",
                matched_news=ch_items,
            )
        )

    # Rank actionable signals first (Expansion -> Pre-IPO -> Pre-ATS -> Caution -> Steady -> Quiet)
    priority = {
        "Expansion Wave": 0,
        "Pre-IPO / Liquidity Track": 1,
        "Pre-ATS Cold-Pitch Window": 2,
        "Steady Selective Hiring": 3,
        "Steady / Evergreen Reqs": 4,
        "Reported Caution News": 5,
        "ATS Link Unverified": 6,
        "Quiet / Unconfirmed ATS": 7,
    }
    if companies_registry:
        for f in forecasts:
            peer_pred = get_peer_role_predictions(
                company_slug=f["slug"],
                companies_registry=companies_registry,
                forecasts=forecasts,
            )
            f["peer_role_prediction"] = peer_pred
            if peer_pred.get("source") == "peer_group" and peer_pred.get("predicted_roles"):
                f["predicted_next_roles"] = peer_pred["predicted_roles"]

    forecasts.sort(key=lambda f: (priority.get(f["signal_status"], 9), -f["open_roles"], f["company"].lower()))

    status_counts = dict(Counter(f["signal_status"] for f in forecasts))
    sector_counts: dict[str, dict[str, Any]] = {}
    for f in forecasts:
        sec = f["sector"]
        entry = sector_counts.setdefault(
            sec,
            {"sector": sec, "startups": 0, "open_roles": 0, "expansion_count": 0, "caution_count": 0, "top_roles": []},
        )
        entry["startups"] += 1
        entry["open_roles"] += f["open_roles"]
        if f["signal_status"] in ("Expansion Wave", "Pre-ATS Cold-Pitch Window", "Pre-IPO / Liquidity Track"):
            entry["expansion_count"] += 1
        elif f["signal_status"] == "Reported Caution News":
            entry["caution_count"] += 1
        for r in f["predicted_next_roles"]:
            if r not in entry["top_roles"] and len(entry["top_roles"]) < 4:
                entry["top_roles"].append(r)

    sector_summary = sorted(sector_counts.values(), key=lambda x: (x["expansion_count"], x["open_roles"]), reverse=True)

    return {
        "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "upstream_hub_generated_at": hub_data.get("generated_at", ""),
        "jobs_portal_url": jobs_portal_url,
        "disclaimer": sources_cfg.get("disclaimer", ""),
        "summary": {
            "total_entities_analyzed": len(forecasts),
            "total_live_open_roles": sum(f["open_roles"] for f in forecasts),
            "expansion_wave_count": status_counts.get("Expansion Wave", 0),
            "pre_ats_window_count": status_counts.get("Pre-ATS Cold-Pitch Window", 0),
            "pre_ipo_count": status_counts.get("Pre-IPO / Liquidity Track", 0),
            "caution_watchlist_count": status_counts.get("Reported Caution News", 0),
            "unverified_link_count": status_counts.get("ATS Link Unverified", 0),
            "status_counts": status_counts,
        },
        "sector_macro": sector_summary[:8],
        "forecasts": forecasts,
        "news_digest": news_items[:35],
        "warnings": warnings or [],
    }
