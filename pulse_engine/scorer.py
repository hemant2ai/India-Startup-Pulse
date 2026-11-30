"""Append-only prediction log and scoring engine.

Predictions are written at signal-issue time to data/predictions.jsonl.
Scoring resolves each prediction at its horizon using snapshot data.
Scorecard is published to data/scorecard.json.

Usage
-----
    from pulse_engine.scorer import PredictionLog
    log = PredictionLog()
    log.append(signal, horizon_days=60, predicted_families=["AI / ML", "Systems & Infra"])
    log.score_due(store)   # resolves predictions at their horizon
    log.scorecard()        # returns precision/recall dict
"""

from __future__ import annotations

import json
import math
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, TYPE_CHECKING

if TYPE_CHECKING:
    from pulse_engine.snapshot_store import SnapshotStore

REPO_ROOT = Path(__file__).resolve().parent.parent
LOG_PATH = REPO_ROOT / "data" / "predictions.jsonl"
SCORECARD_PATH = REPO_ROOT / "data" / "scorecard.json"

MIN_N_FOR_SCORECARD = 30   # minimum resolved predictions before publishing rates


def _today() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d")


def _wilson_ci(hits: int, n: int, z: float = 1.96) -> tuple[float, float]:
    """Wilson score confidence interval for a proportion."""
    if n == 0:
        return 0.0, 0.0
    p = hits / n
    denom = 1 + z * z / n
    centre = (p + z * z / (2 * n)) / denom
    spread = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / denom
    return max(0.0, centre - spread), min(1.0, centre + spread)


class PredictionLog:
    def __init__(self, log_path: Path = LOG_PATH) -> None:
        self.log_path = log_path
        log_path.parent.mkdir(parents=True, exist_ok=True)

    # ── Write ─────────────────────────────────────────────────────────────

    def append(
        self,
        *,
        signal_id: str,
        company_slug: str,
        signal_type: str,
        rules_version: str,
        predicted_families: list[str],
        horizon_days: int = 60,
        issued_at: str | None = None,
    ) -> dict[str, Any]:
        """Append one prediction.  Idempotent: skips if signal_id already in log."""
        if self._exists(signal_id):
            return {}
        entry: dict[str, Any] = {
            "signal_id": signal_id,
            "company_slug": company_slug,
            "signal_type": signal_type,
            "rules_version": rules_version,
            "issued_at": issued_at or _today(),
            "horizon_days": horizon_days,
            "claim": f"at_least_3_net_new_roles_in_predicted_families_by_day_{horizon_days}",
            "predicted_families": predicted_families,
            "resolved": False,
            "outcome": None,
            "actual_new_roles": None,
            "resolved_at": None,
        }
        with self.log_path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(entry, ensure_ascii=False) + "\n")
        return entry

    # ── Read ──────────────────────────────────────────────────────────────

    def _exists(self, signal_id: str) -> bool:
        if not self.log_path.exists():
            return False
        with self.log_path.open(encoding="utf-8") as fh:
            for line in fh:
                try:
                    obj = json.loads(line)
                    if obj.get("signal_id") == signal_id:
                        return True
                except json.JSONDecodeError:
                    continue
        return False

    def all_entries(self) -> list[dict[str, Any]]:
        if not self.log_path.exists():
            return []
        entries: list[dict[str, Any]] = []
        with self.log_path.open(encoding="utf-8") as fh:
            for line in fh:
                try:
                    entries.append(json.loads(line))
                except json.JSONDecodeError:
                    continue
        return entries

    def pending_at_horizon(self) -> list[dict[str, Any]]:
        today = datetime.strptime(_today(), "%Y-%m-%d")
        out: list[dict[str, Any]] = []
        for e in self.all_entries():
            if e.get("resolved"):
                continue
            issued = datetime.strptime(e["issued_at"], "%Y-%m-%d")
            if today >= issued + timedelta(days=int(e["horizon_days"])):
                out.append(e)
        return out

    # ── Score ─────────────────────────────────────────────────────────────

    def score_due(self, store: "SnapshotStore") -> list[dict[str, Any]]:
        """Resolve predictions whose horizon has passed."""
        resolved: list[dict[str, Any]] = []
        due = self.pending_at_horizon()
        if not due:
            return []

        # Read all lines, patch resolved ones, rewrite file
        all_entries = self.all_entries()
        to_resolve = {e["signal_id"]: e for e in due}

        for e in all_entries:
            sid = e.get("signal_id", "")
            if sid not in to_resolve:
                continue
            delta = store.compute_delta(e["company_slug"], window_days=e["horizon_days"])
            actual = delta.get("net_new_14d", 0)   # proxy; could be extended
            families = e.get("predicted_families") or []
            new_families = delta.get("new_role_families") or []
            matched = any(f in new_families for f in families)
            outcome = "hit" if (actual >= 3 and matched) else "miss"
            e["resolved"] = True
            e["outcome"] = outcome
            e["actual_new_roles"] = actual
            e["resolved_at"] = _today()
            resolved.append(e)

        # Rewrite log (append-only semantics: we rewrite in place but never delete)
        lines = [json.dumps(e, ensure_ascii=False) for e in all_entries]
        self.log_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
        return resolved

    # ── Scorecard ─────────────────────────────────────────────────────────

    def scorecard(self) -> dict[str, Any]:
        entries = self.all_entries()
        resolved = [e for e in entries if e.get("resolved")]

        by_version: dict[str, list[dict]] = {}
        for e in resolved:
            rv = e.get("rules_version", "unknown")
            by_version.setdefault(rv, []).append(e)

        version_scores: list[dict[str, Any]] = []
        for rv, group in by_version.items():
            n = len(group)
            hits = sum(1 for e in group if e.get("outcome") == "hit")
            lo, hi = _wilson_ci(hits, n)
            version_scores.append({
                "rules_version": rv,
                "n": n,
                "hits": hits,
                "precision": round(hits / n, 3) if n else None,
                "wilson_ci_low": round(lo, 3),
                "wilson_ci_high": round(hi, 3),
                "note": "not_enough_data" if n < MIN_N_FOR_SCORECARD else "ok",
            })

        total_resolved = len(resolved)
        total_hits = sum(1 for e in resolved if e.get("outcome") == "hit")
        # Base rate: fraction of ALL startups that add 3+ roles in 60 days (rough)
        base_rate = round(total_hits / total_resolved, 3) if total_resolved else None

        return {
            "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "total_predictions": len(entries),
            "total_resolved": total_resolved,
            "total_pending": len(entries) - total_resolved,
            "overall_hit_rate": base_rate,
            "min_n_for_scorecard": MIN_N_FOR_SCORECARD,
            "note": "not_enough_data" if total_resolved < MIN_N_FOR_SCORECARD else "ok",
            "by_rules_version": version_scores,
            "disclaimer": (
                "Backtest based on open-source heuristic signals only. "
                "Rule changes create a new rules_version; old scores are never rewritten. "
                "Show confidence bands calibrated against this log, not invented percentages."
            ),
        }

    def write_scorecard(self) -> Path:
        sc = self.scorecard()
        SCORECARD_PATH.write_text(json.dumps(sc, indent=2, ensure_ascii=False), encoding="utf-8")
        return SCORECARD_PATH
