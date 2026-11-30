"""One-time generator: build data/companies.yaml from upstream hub JSON.

Run:  python scripts/gen_companies_yaml.py
Requires: pyyaml (pip install pyyaml)
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

try:
    import yaml
except ImportError:
    print("Install pyyaml first:  pip install pyyaml", file=sys.stderr)
    sys.exit(1)

REPO = Path(__file__).resolve().parent.parent
HUB_PATH = REPO / "data" / "upstream_cache" / "india_startups_hub.json"
OUT_PATH = REPO / "data" / "companies.yaml"


_SECTOR_MAP = {
    "ai": "ai_ml",
    "agent": "ai_ml",
    "llm": "ai_ml",
    "genai": "ai_ml",
    "voice": "voice_ai",
    "fintech": "fintech",
    "upi": "fintech",
    "pay": "fintech",
    "lending": "fintech",
    "credit": "fintech",
    "wealth": "fintech",
    "d2c": "d2c_commerce",
    "commerce": "d2c_commerce",
    "retail": "d2c_commerce",
    "food": "food_agri",
    "agri": "food_agri",
    "ev": "ev_climate",
    "climate": "ev_climate",
    "solar": "ev_climate",
    "drone": "deeptech",
    "space": "deeptech",
    "robotics": "deeptech",
    "saas": "b2b_saas",
    "b2b": "b2b_saas",
    "cloud": "b2b_saas",
    "security": "cybersecurity",
    "cyber": "cybersecurity",
    "health": "healthtech",
    "med": "healthtech",
    "pharma": "healthtech",
    "edtech": "edtech",
    "hr": "hrtech",
    "legal": "legaltech",
    "logistics": "logistics",
    "gaming": "gaming",
    "web3": "web3_crypto",
    "crypto": "web3_crypto",
    "blockchain": "web3_crypto",
}


def _infer_sectors(text: str) -> list[str]:
    low = text.lower()
    seen: list[str] = []
    for kw, label in _SECTOR_MAP.items():
        if kw in low and label not in seen:
            seen.append(label)
    return seen or ["indian_tech"]


def _infer_maturity(stage: str) -> str:
    s = stage.lower()
    if any(k in s for k in ("ipo", "public", "listed")):
        return "public"
    if any(k in s for k in ("series c", "series d", "series e", "late")):
        return "late_stage"
    if any(k in s for k in ("series a", "series b", "growth")):
        return "growth"
    return "early"


def _infer_ats(url: str) -> tuple[str, str]:
    if not url:
        return "unknown", ""
    if "ashbyhq" in url:
        m = re.search(r"ashbyhq\.com/([^/?#]+)", url)
        return "ashby", (m.group(1) if m else "")
    if "greenhouse" in url:
        m = re.search(r"greenhouse\.io/([^/?#]+)", url)
        return "greenhouse", (m.group(1) if m else "")
    if "lever.co" in url:
        m = re.search(r"lever\.co/([^/?#]+)", url)
        return "lever", (m.group(1) if m else "")
    if "workable" in url:
        return "workable", ""
    if "linkedin" in url:
        return "linkedin", ""
    return "other", ""


def _slug(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")


def main() -> None:
    hub = json.loads(HUB_PATH.read_text(encoding="utf-8"))
    startups = hub.get("startups") or []

    companies: list[dict] = []
    seen_slugs: set[str] = set()
    for st in startups:
        name = str(st.get("Company") or "").strip()
        if not name:
            continue
        sl = _slug(name)
        if sl in seen_slugs:
            continue
        seen_slugs.add(sl)

        career_link = str(st.get("Career Link") or "")
        website = str(st.get("Website") or "")
        ats_type, ats_board_id = _infer_ats(career_link)
        stage = str(st.get("Stage") or "")
        industry = str(st.get("Industry") or "") + " " + str(st.get("Ecosystem") or "")
        sectors = _infer_sectors(industry)
        maturity = _infer_maturity(stage)
        team_size = str(st.get("Team Size") or "")

        companies.append({
            "slug": sl,
            "name": name,
            "aliases": [name],
            "domain": re.sub(r"https?://", "", website).split("/")[0] if website else "",
            "ats_type": ats_type,
            "ats_board_id": ats_board_id,
            "career_url": career_link,
            "website": website,
            "founded_year": None,
            "headcount_band": team_size or "unknown",
            "last_funding_stage": stage or "unknown",
            "sectors": sectors,
            "maturity": maturity,
            "city": str(st.get("City Hub") or ""),
            "vc_backers": str(st.get("VC Backers") or ""),
        })

    doc = {"version": "1", "generated_note": "Auto-generated — edit to add/correct entries", "companies": companies}
    OUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    OUT_PATH.write_text(yaml.dump(doc, allow_unicode=True, sort_keys=False, default_flow_style=False), encoding="utf-8")
    print(f"Wrote {len(companies)} companies to {OUT_PATH}")


if __name__ == "__main__":
    main()
