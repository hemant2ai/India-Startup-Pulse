"""Peer-group predicted roles: data-driven, not template-based.

Builds peer cohorts by (sector, maturity, headcount_band) and looks up
which role families peers opened first after a funding event.

Falls back to insufficient-data message when cohort n < MIN_PEERS.
"""

from __future__ import annotations

from collections import Counter
from typing import Any

MIN_PEERS = 8  # minimum peer cohort size to surface a prediction


def _band_key(headcount_band: str) -> str:
    """Normalize headcount band for grouping."""
    hb = str(headcount_band or "unknown").lower()
    if any(k in hb for k in ("1-10", "1-9", "< 10", "<10", "1 -")):
        return "micro"
    if any(k in hb for k in ("11-50", "10-50", "11 -")):
        return "small"
    if any(k in hb for k in ("51-200", "50-200", "51 -")):
        return "mid"
    if any(k in hb for k in ("201-500", "200-500")):
        return "scale"
    if any(k in hb for k in ("501", "500+", "1000", "> 500")):
        return "large"
    return "unknown"


def build_peer_groups(companies_registry: list[dict[str, Any]]) -> dict[str, list[str]]:
    """Return mapping peer_key -> list of company slugs."""
    groups: dict[str, list[str]] = {}
    for c in companies_registry:
        slug = str(c.get("slug") or "")
        maturity = str(c.get("maturity") or "early")
        band = _band_key(str(c.get("headcount_band") or ""))
        sectors = c.get("sectors") or ["indian_tech"]
        if isinstance(sectors, str):
            sectors = [sectors]
        # A company can belong to multiple sector groups
        for sec in sectors:
            key = f"{sec}::{maturity}::{band}"
            groups.setdefault(key, []).append(slug)
    return groups


def get_peer_role_predictions(
    *,
    company_slug: str,
    companies_registry: list[dict[str, Any]],
    forecasts: list[dict[str, Any]],
) -> dict[str, Any]:
    """Return peer-group role prediction for a single company.

    Looks up the company in the registry, finds its peer group,
    then inspects forecasts for peers to tally popular predicted_next_roles.

    Returns:
        {
          "peer_key": str,
          "peer_count": int,
          "predicted_roles": list[str],  # up to 4
          "source": "peer_group" | "insufficient_data",
          "note": str
        }
    """
    # Find this company's registry entry
    comp_entry: dict[str, Any] | None = None
    for c in companies_registry:
        if str(c.get("slug") or "").lower() == company_slug.lower():
            comp_entry = c
            break

    if not comp_entry:
        return {
            "peer_key": "",
            "peer_count": 0,
            "predicted_roles": [],
            "source": "insufficient_data",
            "note": "Company not found in registry",
        }

    maturity = str(comp_entry.get("maturity") or "early")
    band = _band_key(str(comp_entry.get("headcount_band") or ""))
    sectors = comp_entry.get("sectors") or ["indian_tech"]
    if isinstance(sectors, str):
        sectors = [sectors]

    # Build a forecast lookup slug -> roles
    forecast_by_slug: dict[str, list[str]] = {}
    for f in forecasts:
        slug = str(f.get("company") or "").lower().replace(" ", "-")
        forecast_by_slug[slug] = f.get("predicted_next_roles") or []

    # Try each sector group, pick the largest
    best_key = ""
    best_peers: list[str] = []
    for sec in sectors:
        key = f"{sec}::{maturity}::{band}"
        peers = []
        for c in companies_registry:
            if str(c.get("slug") or "") == company_slug:
                continue  # exclude self
            c_maturity = str(c.get("maturity") or "early")
            c_band = _band_key(str(c.get("headcount_band") or ""))
            c_sectors = c.get("sectors") or ["indian_tech"]
            if isinstance(c_sectors, str):
                c_sectors = [c_sectors]
            if sec in c_sectors and c_maturity == maturity and c_band == band:
                peers.append(str(c.get("slug") or ""))
        if len(peers) > len(best_peers):
            best_key = key
            best_peers = peers

    n = len(best_peers)
    if n < MIN_PEERS:
        return {
            "peer_key": best_key,
            "peer_count": n,
            "predicted_roles": [],
            "source": "insufficient_data",
            "note": f"Insufficient peer data (n={n}, need {MIN_PEERS})",
        }

    # Count role frequency across peers that have forecasts
    role_counter: Counter[str] = Counter()
    matched = 0
    for peer_slug in best_peers:
        roles = forecast_by_slug.get(peer_slug) or []
        if roles:
            matched += 1
            for r in roles:
                role_counter[r] += 1

    if matched < MIN_PEERS:
        return {
            "peer_key": best_key,
            "peer_count": n,
            "predicted_roles": [],
            "source": "insufficient_data",
            "note": f"Insufficient peer data with active forecasts (n={matched}, need {MIN_PEERS})",
        }

    top_roles = [role for role, _ in role_counter.most_common(4)]
    return {
        "peer_key": best_key,
        "peer_count": n,
        "peer_matched": matched,
        "predicted_roles": top_roles,
        "source": "peer_group",
        "note": f"Based on {matched} peers in cohort: {best_key}",
    }
