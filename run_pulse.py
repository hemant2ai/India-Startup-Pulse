"""CLI entrypoint for India-Startup-Pulse: generates predictions.json, backtest_accuracy.json & alerts.xml."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from pulse_engine.backtester import compute_backtest_accuracy
from pulse_engine.forecaster import build_predictions_payload
from pulse_engine.ingest import fetch_rss_articles, load_hub_and_history
from pulse_engine.rss_alerts import write_alerts_rss
from pulse_engine.trends import build_trends_payload

REPO_ROOT = Path(__file__).resolve().parent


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

    predictions = build_predictions_payload(
        hub_data=hub_data,
        history_data=hist_data,
        live_rss=rss_items,
        sources_cfg=cfg,
        suppressions=suppressions,
        warnings=[*w1, *w2],
    )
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

    out_dir = repo_root / "data"
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "predictions.json").write_text(json.dumps(predictions, indent=2, ensure_ascii=False), encoding="utf-8")
    (out_dir / "backtest_accuracy.json").write_text(json.dumps(backtest, indent=2, ensure_ascii=False), encoding="utf-8")
    (out_dir / "trends.json").write_text(json.dumps(trends, indent=2, ensure_ascii=False), encoding="utf-8")
    rss_path = write_alerts_rss(predictions, repo_root / "assets" / "alerts.xml")

    return {"predictions": predictions, "backtest": backtest, "trends": trends, "rss_path": str(rss_path)}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="run_pulse.py", description="Sync India-Startup-Pulse Intelligence & Backtests")
    parser.add_argument("--offline", action="store_true", help="Use local cached/sibling data without outbound network calls")
    args = parser.parse_args(argv)

    res = run_sync(offline=args.offline)
    summary = res["predictions"]["summary"]
    bt = res["backtest"]
    print(f"Entities analyzed: {summary['total_entities_analyzed']} ({summary['total_live_open_roles']} open roles)")
    print(
        f"Signals -> Expansion={summary['expansion_wave_count']}, Pre-ATS={summary['pre_ats_window_count']}, "
        f"Pre-IPO={summary['pre_ipo_count']}, Caution={summary['caution_watchlist_count']}"
    )
    print(f"Backtest cohort persistence: {bt['sustained_hiring_count']}/{bt['historical_cohort_size']} ({bt['expansion_persistence_rate']*100:.1f}%)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
