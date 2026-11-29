"""Empirical backtesting against longitudinal job timestamps and stored snapshots."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


def _parse_iso(val: str, fallback: datetime) -> datetime:
    try:
        return datetime.fromisoformat(val.replace("Z", "+00:00"))
    except ValueError:
        return fallback


def compute_backtest_accuracy(
    *,
    hub_data: dict[str, Any],
    history_data: dict[str, Any],
    predictions_payload: dict[str, Any],
    snapshot_log_path: Path,
) -> dict[str, Any]:
    """Measure real historical follow-through from job_first_seen cohorts & rolling snapshots."""
    now = _parse_iso(str(hub_data.get("generated_at") or ""), datetime.now(timezone.utc))
    jobs = hub_data.get("jobs") or []
    forecasts = predictions_payload.get("forecasts") or []
    job_first_seen: dict[str, str] = history_data.get("job_first_seen") or {}

    # 1. Cohort backtest using historical ATS first_seen dates (jobs posted 15-60 days ago):
    # Did startups showing early multi-role hiring momentum (>1 role >=15d ago) sustain active pipelines today?
    active_by_comp: dict[str, int] = {}
    recent_by_comp: dict[str, int] = {}
    for j in jobs:
        comp = str(j.get("Company") or "").strip().lower()
        if not comp:
            continue
        active_by_comp[comp] = active_by_comp.get(comp, 0) + 1
        seen_iso = str(j.get("first_seen") or job_first_seen.get(str(j.get("Application Link") or ""), ""))
        if seen_iso and (now - _parse_iso(seen_iso, now)).days <= 14:
            recent_by_comp[comp] = recent_by_comp.get(comp, 0) + 1

    # Extract historical slug bursts from job_first_seen URLs (jobs older than 14 days)
    older_slug_counts: dict[str, int] = {}
    for url, seen_iso in job_first_seen.items():
        age = (now - _parse_iso(seen_iso, now)).days
        if 15 <= age <= 75:
            # Extract company slug from Ashby / Greenhouse / Lever / Keka URL
            parts = [p for p in url.split("/") if p]
            slug = ""
            if "ashbyhq.com" in url or "lever.co" in url or "greenhouse.io" in url:
                slug = parts[2].lower() if len(parts) > 2 else ""
            elif ".keka.com" in url:
                slug = parts[1].split(".")[0].lower() if len(parts) > 1 else ""
            if slug:
                older_slug_counts[slug] = older_slug_counts.get(slug, 0) + 1

    early_burst_slugs = [s for s, cnt in older_slug_counts.items() if cnt >= 2]
    sustained = 0
    for s in early_burst_slugs:
        matched_active = sum(cnt for cname, cnt in active_by_comp.items() if s in cname.replace(" ", "").replace(".", ""))
        if matched_active >= 2:
            sustained += 1

    expansion_persistence_rate = round(sustained / max(1, len(early_burst_slugs)), 4)

    # 2. Persist rolling daily snapshot for ongoing multi-week prospective calibration
    snapshots: list[dict[str, Any]] = []
    if snapshot_log_path.exists():
        try:
            snapshots = json.loads(snapshot_log_path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            snapshots = []

    today_key = now.strftime("%Y-%m-%d")
    current_snap = {
        "date": today_key,
        "summary": predictions_payload.get("summary", {}),
        "companies": {
            f["company"]: {
                "status": f["signal_status"],
                "open_roles": f["open_roles"],
                "risk": f["layoff_freeze_risk"],
            }
            for f in forecasts[:120]
        },
    }
    snapshots = [s for s in snapshots if s.get("date") != today_key]
    snapshots.append(current_snap)
    snapshots = snapshots[-45:]
    snapshot_log_path.parent.mkdir(parents=True, exist_ok=True)
    snapshot_log_path.write_text(json.dumps(snapshots, indent=2), encoding="utf-8")

    # Compare against oldest available rolling snapshot if >=2 distinct dates recorded
    longitudinal_eval = None
    if len(snapshots) >= 2:
        prev = snapshots[0]
        prev_exp = [c for c, v in prev.get("companies", {}).items() if v.get("status") in ("Expansion Wave", "Pre-ATS Cold-Pitch Window")]
        cur_map = current_snap["companies"]
        still_hiring = sum(1 for c in prev_exp if cur_map.get(c, {}).get("open_roles", 0) > 0)
        longitudinal_eval = {
            "baseline_date": prev["date"],
            "latest_date": today_key,
            "tracked_expansion_cohort": len(prev_exp),
            "still_actively_hiring": still_hiring,
            "retention_rate": round(still_hiring / max(1, len(prev_exp)), 4),
        }

    return {
        "evaluated_at": predictions_payload.get("generated_at"),
        "historical_cohort_size": len(early_burst_slugs),
        "sustained_hiring_count": sustained,
        "expansion_persistence_rate": expansion_persistence_rate,
        "snapshot_days_recorded": len(snapshots),
        "longitudinal_snapshot_eval": longitudinal_eval,
        "honest_methodology_notes": [
            "Cohort accuracy measures whether startups showing >=2 ATS openings 15–75 days ago still maintain active pipelines today.",
            "Public news RSS & ATS snapshots miss private Stealth hires, undisclosed internal funding bridges, and offline referrals.",
            "Caution flags measure public uncertainty signals—never treat a Watch/Caution badge as confirmed layoff or insolvency proof.",
        ],
    }
