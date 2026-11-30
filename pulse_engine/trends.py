"""Longitudinal hiring history, role-track demand, seniority mix, and skill extraction."""

from __future__ import annotations

import re
from collections import Counter
from datetime import datetime, timezone
from typing import Any

SKILL_RULES: list[tuple[str, str, re.Pattern[str]]] = [
    (
        "AI Agents, RAG & Applied ML",
        "AI / ML",
        re.compile(r"\b(ai|ml|llm|genai|agent|agents|rag|nlp|vision|machine\s+learning|applied\s+ml|inference)\b", re.I),
    ),
    (
        "Model Evals & Data Engineering",
        "Data / Evals",
        re.compile(r"\b(evals?|data|analytics|pipeline|etl|sql|warehouse|bi\b)\b", re.I),
    ),
    (
        "Voice AI & Speech Systems",
        "Voice AI",
        re.compile(r"\b(voice|speech|audio|asr|tts|conversational)\b", re.I),
    ),
    (
        "Backend, Systems, Cloud & Security",
        "Systems / Infra",
        re.compile(r"\b(backend|systems?|infra|infrastructure|distributed|platform|sre|devops|cloud|security|soc2|rust|golang|kernel)\b", re.I),
    ),
    (
        "Full-Stack, Frontend & Mobile",
        "Product Eng",
        re.compile(r"\b(full[\s-]?stack|frontend|react|next\.?js|typescript|mobile|ios|android|flutter|product\s+engineer)\b", re.I),
    ),
    (
        "Enterprise GTM, Growth & Sales",
        "GTM / Sales",
        re.compile(r"\b(gtm|sales|account\s+executive|ae\b|bdr|sdr|growth|marketing|partnerships?|brand|business\s+development|revenue)\b", re.I),
    ),
    (
        "Product Management & UI/UX Design",
        "Product / UX",
        re.compile(r"\b(product\s+manager|pm\b|apm|design|designer|ux|ui|research)\b", re.I),
    ),
    (
        "Supply Chain, Logistics & City Ops",
        "Ops / D2C",
        re.compile(r"\b(operations|ops\b|supply\s+chain|warehouse|procurement|merchandising|inventory|logistics|category|retail)\b", re.I),
    ),
    (
        "Finance, Legal, People & Hiring",
        "G&A / Legal",
        re.compile(r"\b(finance|fp&a|controller|accountant|accounting|legal|counsel|compliance|people|hr\b|recruiter|talent|chief\s+of\s+staff)\b", re.I),
    ),
]


def _classify_seniority(title: str) -> str:
    t = (title or "").lower()
    if any(k in t for k in ("intern", "trainee", "fresher", "junior", "jr.", "jr ", "graduate", "associate", "entry")):
        return "Entry / Associate / Intern"
    if any(k in t for k in ("founding", "staff", "principal", "head ", "head of", "director", "vp ", "chief", "architect", "lead")):
        return "Founding / Staff / Lead"
    if any(k in t for k in ("senior", "sr.", "sr ", "iii", "manager")):
        return "Senior / Manager"
    return "Mid-Level / Core IC"


def _bucket_stage(stage: str) -> str:
    low = (stage or "").lower()
    if any(k in low for k in ("seed", "early", "pre-seed", "shark tank")):
        return "Seed / Early Stage"
    if "series a" in low or "series b" in low:
        return "Series A / B"
    return "Growth / Scaleup / Late"


def build_trends_payload(
    *,
    hub_data: dict[str, Any],
    history_data: dict[str, Any],
    predictions_payload: dict[str, Any],
) -> dict[str, Any]:
    """Compute longitudinal hiring history, role tracks, seniority & skill demand."""
    job_first_seen: dict[str, str] = history_data.get("job_first_seen") or {}
    jobs: list[dict[str, Any]] = hub_data.get("jobs") or []
    career_map = {
        f["company"].lower(): f.get("career_url") or f.get("jobs_portal_url")
        for f in predictions_payload.get("forecasts", [])
    }

    # 1. Monthly ATS job discovery timeline (from job_first_seen + job Posted Date fallback)
    month_counts: Counter[str] = Counter()
    for _, iso_str in job_first_seen.items():
        ym = str(iso_str or "")[:7]
        if len(ym) == 7 and ym[4] == "-" and ym[:4].isdigit():
            month_counts[ym] += 1

    # Ensure recent jobs without first_seen in history still count accurately if history sparse
    if not month_counts and jobs:
        for j in jobs:
            ym = str(j.get("first_seen") or j.get("Posted Date") or "")[:7]
            if len(ym) == 7 and ym[4] == "-":
                month_counts[ym] += 1

    sorted_months = sorted(month_counts.items())[-14:]
    monthly_history: list[dict[str, Any]] = []
    prev_cnt = None
    for ym, cnt in sorted_months:
        mom = round(((cnt - prev_cnt) / prev_cnt) * 100.0, 1) if prev_cnt and prev_cnt > 0 else None
        monthly_history.append({"month": ym, "new_jobs": cnt, "mom_pct": mom})
        prev_cnt = cnt

    # 2. Role track demand + top companies hiring per track
    track_counts: Counter[str] = Counter()
    track_companies: dict[str, list[str]] = {}
    seniority_counts: Counter[str] = Counter()
    city_counts: Counter[str] = Counter()
    work_mode_counts: Counter[str] = Counter()
    stage_tracks: dict[str, Counter[str]] = {}

    for j in jobs:
        comp = str(j.get("Company") or "").strip()
        title = str(j.get("Role/Title") or "").strip()
        track = str(j.get("Role Track") or "Generalist / Ops").strip()
        stage_b = _bucket_stage(str(j.get("Stage") or ""))
        city = str(j.get("City Hub") or "Bengaluru").strip()
        mode = str(j.get("Work Mode") or "Onsite").strip()

        track_counts[track] += 1
        if comp and comp not in track_companies.setdefault(track, []):
            track_companies[track].append(comp)
        seniority_counts[_classify_seniority(title)] += 1
        city_counts[city] += 1
        work_mode_counts[mode] += 1
        stage_tracks.setdefault(stage_b, Counter())[track] += 1

    # Fallback if hub_data provides aggregate track_counts without individual jobs
    if not jobs and hub_data.get("track_counts"):
        for k, v in hub_data["track_counts"].items():
            track_counts[k] = int(v)

    total_jobs = max(1, sum(track_counts.values()))
    role_demand = [
        {
            "role_track": tr,
            "count": cnt,
            "share_pct": round((cnt / total_jobs) * 100.0, 1),
            "sample_companies": track_companies.get(tr, [])[:5],
        }
        for tr, cnt in track_counts.most_common()
    ]

    # 3. Skill taxonomy extraction across live roles
    skill_matches: dict[str, list[dict[str, str]]] = {name: [] for name, _, _ in SKILL_RULES}
    skill_stages: dict[str, Counter[str]] = {name: Counter() for name, _, _ in SKILL_RULES}

    for j in jobs:
        comp = str(j.get("Company") or "").strip()
        title = str(j.get("Role/Title") or "").strip()
        stage_b = _bucket_stage(str(j.get("Stage") or ""))
        blob = f"{title} {j.get('Role Track', '')}"
        for skill_name, _, pat in SKILL_RULES:
            if pat.search(blob):
                skill_stages[skill_name][stage_b] += 1
                skill_matches[skill_name].append(
                    {
                        "company": comp,
                        "title": title,
                        "url": str(j.get("Application Link") or career_map.get(comp.lower(), "")),
                        "city": str(j.get("City Hub") or ""),
                    }
                )

    skill_demand: list[dict[str, Any]] = []
    for skill_name, short_tag, _ in SKILL_RULES:
        rows = skill_matches[skill_name]
        uniq_comps = list(dict.fromkeys(r["company"] for r in rows if r["company"]))
        top_stage = skill_stages[skill_name].most_common(1)
        skill_demand.append(
            {
                "skill": skill_name,
                "short_tag": short_tag,
                "role_count": len(rows),
                "share_pct": round((len(rows) / max(1, len(jobs))) * 100.0, 1) if jobs else 0.0,
                "dominant_stage": top_stage[0][0] if top_stage else "All Stages",
                "companies": uniq_comps[:6],
                "sample_roles": rows[:6],
            }
        )
    skill_demand.sort(key=lambda x: x["role_count"], reverse=True)

    # 4. Stage-to-role pattern summary
    stage_patterns = []
    for st_name in ("Seed / Early Stage", "Series A / B", "Growth / Scaleup / Late"):
        c = stage_tracks.get(st_name, Counter())
        st_total = sum(c.values())
        stage_patterns.append(
            {
                "stage": st_name,
                "total_roles": st_total,
                "top_tracks": [{"track": k, "count": v} for k, v in c.most_common(4)],
            }
        )

    total_sen = max(1, sum(seniority_counts.values()))
    seniority_mix = [
        {"tier": k, "count": v, "share_pct": round((v / total_sen) * 100.0, 1)}
        for k, v in seniority_counts.most_common()
    ]

    city_mix = [
        {"city": k, "count": v, "share_pct": round((v / max(1, len(jobs))) * 100.0, 1)}
        for k, v in city_counts.most_common()
    ]

    return {
        "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "disclaimer": predictions_payload.get("disclaimer") or "Open-Source Heuristic Signal Estimate Only — Verify independently.",
        "total_live_jobs": len(jobs) or sum(track_counts.values()),
        "history_events_tracked": len(job_first_seen),
        "monthly_history": monthly_history,
        "role_demand": role_demand,
        "skill_demand": skill_demand,
        "seniority_mix": seniority_mix,
        "stage_patterns": stage_patterns,
        "city_mix": city_mix,
        "work_mode_mix": dict(work_mode_counts),
    }
