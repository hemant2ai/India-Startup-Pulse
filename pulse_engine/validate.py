"""JSON schema validators for India-Startup-Pulse data outputs.

Usage
-----
    from pulse_engine.validate import validate_predictions, validate_trends, validate_polls
    errors = validate_predictions(predictions_dict)
    if errors: raise ValueError(errors)
"""

from __future__ import annotations

from typing import Any


def _require_keys(obj: Any, keys: list[str], ctx: str) -> list[str]:
    if not isinstance(obj, dict):
        return [f"{ctx}: expected dict, got {type(obj).__name__}"]
    return [f"{ctx}: missing key '{k}'" for k in keys if k not in obj]


def validate_predictions(payload: dict[str, Any]) -> list[str]:
    errors: list[str] = []
    errors += _require_keys(payload, ["generated_at", "disclaimer", "summary", "forecasts"], "predictions")
    if "summary" in payload:
        errors += _require_keys(payload["summary"], ["total_entities_analyzed", "total_live_open_roles"], "summary")
    if "forecasts" in payload and isinstance(payload["forecasts"], list):
        for i, f in enumerate(payload["forecasts"][:5]):  # sample first 5
            errors += _require_keys(f, ["company", "signal_status", "confidence", "disclaimer"], f"forecasts[{i}]")
            # Must NOT contain "Risk: Low" as a bare phrase
            risk = str(f.get("layoff_freeze_risk") or "")
            if risk.strip().lower() == "low":
                errors.append(f"forecasts[{i}] ({f.get('company')}): layoff_freeze_risk='Low' is prohibited — use descriptive phrase")
    return errors


def validate_trends(payload: dict[str, Any]) -> list[str]:
    errors: list[str] = []
    errors += _require_keys(payload, ["generated_at", "disclaimer", "monthly_history", "role_demand", "skill_demand"], "trends")
    return errors


def validate_polls(payload: dict[str, Any]) -> list[str]:
    errors: list[str] = []
    errors += _require_keys(payload, ["polls"], "polls")
    if "polls" in payload and isinstance(payload["polls"], list):
        for i, p in enumerate(payload["polls"][:3]):
            errors += _require_keys(p, ["id", "question"], f"polls[{i}]")
    return errors


def validate_scorecard(payload: dict[str, Any]) -> list[str]:
    errors: list[str] = []
    errors += _require_keys(payload, ["generated_at", "total_predictions", "total_resolved", "disclaimer"], "scorecard")
    return errors


def validate_funding_overview(payload: dict[str, Any]) -> list[str]:
    errors: list[str] = []
    errors += _require_keys(payload, ["generated_at", "disclaimer", "master_overview", "funding_patterns", "funding_role_predictions"], "funding_overview")
    return errors


def run_all_validations(
    *,
    predictions: dict[str, Any] | None = None,
    trends: dict[str, Any] | None = None,
    polls: dict[str, Any] | None = None,
    scorecard: dict[str, Any] | None = None,
    funding_overview: dict[str, Any] | None = None,
) -> dict[str, list[str]]:
    results: dict[str, list[str]] = {}
    if predictions is not None:
        results["predictions"] = validate_predictions(predictions)
    if trends is not None:
        results["trends"] = validate_trends(trends)
    if polls is not None:
        results["polls"] = validate_polls(polls)
    if scorecard is not None:
        results["scorecard"] = validate_scorecard(scorecard)
    if funding_overview is not None:
        results["funding_overview"] = validate_funding_overview(funding_overview)
    return results
