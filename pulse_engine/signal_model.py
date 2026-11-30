"""Evidence-first signal schema for India-Startup-Pulse.

Every signal carries structured proof so consumers can verify claims independently.
"""

from __future__ import annotations

from dataclasses import dataclass, field, asdict
from typing import Any


RULES_VERSION = "2.1"


@dataclass
class EvidenceItem:
    kind: str  # "ats_diff" | "news" | "regulatory" | "snapshot"
    # ats_diff fields
    net_new_30d: int | None = None
    baseline_open: int | None = None
    source: str | None = None
    # news / regulatory fields
    url: str | None = None
    title: str | None = None
    published_at: str | None = None
    outlet: str | None = None
    # snapshot delta
    roles_before: int | None = None
    roles_after: int | None = None

    def to_dict(self) -> dict[str, Any]:
        return {k: v for k, v in asdict(self).items() if v is not None}


@dataclass
class Signal:
    company: str           # slug from companies registry
    type: str              # expansion_wave | pre_ats_window | pre_ipo | caution_news | ats_unverified | steady | quiet
    state: str             # active | cooling | expired
    first_seen: str        # ISO date string
    rule_id: str
    rules_version: str
    evidence: list[EvidenceItem] = field(default_factory=list)
    confidence: str = "low"   # low | medium | high
    caveats: list[str] = field(default_factory=list)
    expires_at: str | None = None

    def to_dict(self) -> dict[str, Any]:
        d: dict[str, Any] = {
            "company": self.company,
            "type": self.type,
            "state": self.state,
            "first_seen": self.first_seen,
            "rule_id": self.rule_id,
            "rules_version": self.rules_version,
            "evidence": [e.to_dict() for e in self.evidence],
            "confidence": self.confidence,
            "caveats": self.caveats,
        }
        if self.expires_at:
            d["expires_at"] = self.expires_at
        return d


# ── Status → signal type mapping ───────────────────────────────────────────
STATUS_TO_TYPE: dict[str, str] = {
    "Expansion Wave": "expansion_wave",
    "Pre-ATS Cold-Pitch Window": "pre_ats_window",
    "Pre-IPO / Liquidity Track": "pre_ipo",
    "Reported Caution News": "caution_news",
    "ATS Link Unverified": "ats_unverified",
    "Steady Selective Hiring": "steady",
    "Steady / Evergreen Reqs": "steady_evergreen",
    "Quiet / Unconfirmed ATS": "quiet",
}
