"""CLI entrypoint for India-Startup-Pulse: generates predictions.json, backtest_accuracy.json, scorecard.json, trends.json & RSS/JSON feeds."""

from __future__ import annotations

import argparse
import json
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import yaml

from pulse_engine.backtester import compute_backtest_accuracy
from pulse_engine.forecaster import build_predictions_payload
from pulse_engine.funding_patterns import build_funding_overview_payload
from pulse_engine.ingest import fetch_rss_articles, load_hub_and_history
from pulse_engine.rss_alerts import write_alerts_rss
from pulse_engine.scorer import PredictionLog
from pulse_engine.snapshot_store import SnapshotStore
from pulse_engine.trends import build_trends_payload
from pulse_engine.validate import run_all_validations

REPO_ROOT = Path(__file__).resolve().parent


def _slug(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")


def _load_companies_registry(repo_root: Path) -> list[dict[str, Any]]:
    reg_path = repo_root / "data" / "companies.yaml"
    if not reg_path.exists():
        return []
    parsed = yaml.safe_load(reg_path.read_text(encoding="utf-8")) or {}
    return list(parsed.get("companies") or [])


def run_sync(*, repo_root: Path = REPO_ROOT, offline: bool = False) -> dict[str, object]:
    cfg_path = repo_root / "sources.json"
    cfg = json.loads(cfg_path.read_text(encoding="utf-8"))

    hub_data, hist_data, w1 = load_hub_and_history(cfg, repo_root=repo_root, offline=offline)
    rss_items, w2 = fetch_rss_articles(cfg.get("funding_rss") or [], offline=offline)

    # Maintain local upstream cache so offline CI/replays remain reproducible
    cache_dir = repo_root / "data" / "upstream_cache"
    cache_dir.mkdir(parents=True, exist_ok=True)
    if hub_data:
        (cache_dir / "india_startups_hub.json").write_text(json.dumps(hub_data, indent=2), encoding="utf-8")
    if hist_data:
        (cache_dir / "history.json").write_text(json.dumps(hist_data, indent=2), encoding="utf-8")

    supp_path = repo_root / "data" / "suppressions.json"
    suppressions = json.loads(supp_path.read_text(encoding="utf-8")) if supp_path.exists() else {}

    companies_registry = _load_companies_registry(repo_root)

    # Record daily SQLite snapshots (cold-start safe)
    store = SnapshotStore(repo_root / "data" / "snapshots.db")
    today_iso = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    jobs_by_slug: dict[str, list[dict[str, Any]]] = {}
    for j in hub_data.get("jobs") or []:
        cname = str(j.get("Company") or "").strip()
        if cname:
            jobs_by_slug.setdefault(_slug(cname), []).append(j)
    for c_slug, c_jobs in jobs_by_slug.items():
        store.record_snapshot(today_iso, c_slug, c_jobs)
    store.prune_old_snapshots(keep_days=90)

    predictions = build_predictions_payload(
        hub_data=hub_data,
        history_data=hist_data,
        live_rss=rss_items,
        sources_cfg=cfg,
        suppressions=suppressions,
        warnings=[*w1, *w2],
        snapshot_store=store,
        companies_registry=companies_registry,
    )

    # Append actionable signals to append-only prediction log & score due horizons
    pred_log = PredictionLog(repo_root / "data" / "predictions.jsonl")
    for f in predictions.get("forecasts", []):
        sig = f.get("signal") or {}
        if sig.get("type") in ("expansion_wave", "pre_ats_window", "pre_ipo"):
            sid = f"{sig.get('company')}:{sig.get('type')}:{sig.get('first_seen')}"
            pred_log.append(
                signal_id=sid,
                company_slug=str(sig.get("company") or f.get("slug") or ""),
                signal_type=str(sig.get("type") or ""),
                rules_version=str(sig.get("rules_version") or "2.1"),
                predicted_families=list(f.get("predicted_next_roles") or []),
                horizon_days=60,
                issued_at=str(sig.get("first_seen") or today_iso),
            )
    pred_log.score_due(store)
    scorecard = pred_log.scorecard()

    backtest = compute_backtest_accuracy(
        hub_data=hub_data,
        history_data=hist_data,
        predictions_payload=predictions,
        snapshot_log_path=repo_root / "data" / "ats_history_snapshots.json",
    )
    trends = build_trends_payload(
        hub_data=hub_data,
        history_data=hist_data,
        predictions_payload=predictions,
    )
    funding_overview = build_funding_overview_payload(
        predictions_payload=predictions,
        companies_registry=companies_registry,
    )

    polls_path = repo_root / "data" / "polls.json"
    polls = json.loads(polls_path.read_text(encoding="utf-8")) if polls_path.exists() else None

    val_results = run_all_validations(
        predictions=predictions,
        trends=trends,
        polls=polls,
        scorecard=scorecard,
        funding_overview=funding_overview,
    )
    all_errors = {k: v for k, v in val_results.items() if v}
    if all_errors:
        raise ValueError(f"Schema validation failed: {all_errors}")

    out_dir = repo_root / "data"
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "predictions.json").write_text(json.dumps(predictions, indent=2, ensure_ascii=False), encoding="utf-8")
    (out_dir / "backtest_accuracy.json").write_text(json.dumps(backtest, indent=2, ensure_ascii=False), encoding="utf-8")
    (out_dir / "scorecard.json").write_text(json.dumps(scorecard, indent=2, ensure_ascii=False), encoding="utf-8")
    (out_dir / "trends.json").write_text(json.dumps(trends, indent=2, ensure_ascii=False), encoding="utf-8")
    (out_dir / "funding_overview.json").write_text(json.dumps(funding_overview, indent=2, ensure_ascii=False), encoding="utf-8")
    rss_path = write_alerts_rss(predictions, repo_root / "assets" / "alerts.xml")

    return {
        "predictions": predictions,
        "backtest": backtest,
        "scorecard": scorecard,
        "trends": trends,
        "funding_overview": funding_overview,
        "rss_path": str(rss_path),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="run_pulse.py", description="Sync India-Startup-Pulse Intelligence & Backtests")
    parser.add_argument("--offline", action="store_true", help="Use local cached/sibling data without outbound network calls")
    args = parser.parse_args(argv)

    res = run_sync(offline=args.offline)
    summary = res["predictions"]["summary"]
    bt = res["backtest"]
    sc = res["scorecard"]
    print(f"Entities analyzed: {summary['total_entities_analyzed']} ({summary['total_live_open_roles']} open roles)")
    print(
        f"Signals -> Expansion={summary['expansion_wave_count']}, Pre-ATS={summary['pre_ats_window_count']}, "
        f"Pre-IPO={summary['pre_ipo_count']}, Caution={summary['caution_watchlist_count']}"
    )
    print(f"Backtest cohort persistence: {bt['sustained_hiring_count']}/{bt['historical_cohort_size']} ({bt['expansion_persistence_rate']*100:.1f}%)")
    print(f"Prediction log: {sc['total_predictions']} logged, {sc['total_resolved']} resolved ({sc['note']})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
