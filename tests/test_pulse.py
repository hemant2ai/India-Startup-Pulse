"""Unit tests for India-Startup-Pulse forecasting, backtesting, disclaimers, and RSS alerts."""

from __future__ import annotations

import json
import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

from pulse_engine.backtester import compute_backtest_accuracy
from pulse_engine.forecaster import build_predictions_payload
from pulse_engine.rss_alerts import write_alerts_rss


class IndiaStartupPulseTests(unittest.TestCase):
    def _sample_inputs(self) -> tuple[dict, dict, list, dict]:
        cfg = {
            "jobs_portal_url": "https://hemant2ai.github.io/India-Startups-Hiring/",
            "disclaimer": "Open-Source Heuristic Signal Estimate Only — Verify independently.",
        }
        hub = {
            "generated_at": "2026-11-29T15:20:43Z",
            "startups": [
                {
                    "Company": "Sarvam AI",
                    "Ecosystem": "AI Flagship",
                    "Stage": "Series A",
                    "VC Backers": "Peak XV / Lightspeed",
                    "City Hub": "Bengaluru",
                    "Industry": "AI / Agents & Infra",
                    "Career Link": "https://jobs.ashbyhq.com/sarvam",
                    "Open Roles": "2",
                    "hiring_delta": 2,
                    "link_status": "ok",
                },
                {
                    "Company": "StalePay",
                    "Ecosystem": "Fintech Watch",
                    "Stage": "Series B",
                    "VC Backers": "Alpha VC",
                    "City Hub": "Mumbai",
                    "Industry": "Fintech & Payments",
                    "Career Link": "https://stalepay.example/jobs",
                    "Open Roles": "1",
                    "hiring_delta": 0,
                    "link_status": "ok",
                },
            ],
            "jobs": [
                {
                    "Company": "Sarvam AI",
                    "Role/Title": "Founding Systems Engineer",
                    "Role Track": "Systems & Infra",
                    "City Hub": "Bengaluru",
                    "Work Mode": "Onsite",
                    "Posted Date": "2026-11-24",
                    "Application Link": "https://jobs.ashbyhq.com/sarvam/111",
                    "first_seen": "2026-11-24T00:00:00Z",
                },
                {
                    "Company": "StalePay",
                    "Role/Title": "Operations Analyst",
                    "Role Track": "Operations & People",
                    "City Hub": "Mumbai",
                    "Work Mode": "Onsite",
                    "Posted Date": "2026-09-01",
                    "Application Link": "https://stalepay.example/jobs/old",
                    "first_seen": "2026-09-01T00:00:00Z",
                },
            ],
            "funding_news": [
                {
                    "source": "Entrackr",
                    "title": "NewWave Robotics raises $8M Series A for warehouse automation",
                    "summary": "Bengaluru robotics firm plans new hubs.",
                    "link": "https://entrackr.com/newwave",
                    "published": "2026-11-28",
                },
                {
                    "source": "Inc42",
                    "title": "VoltGrid converts into public company ahead of SEBI DRHP IPO filing",
                    "summary": "EV battery network prepares for listing.",
                    "link": "https://inc42.com/voltgrid",
                    "published": "2026-11-28",
                },
                {
                    "source": "Entrackr",
                    "title": "StalePay cuts 20% staff amid compliance probe",
                    "summary": "Restructuring across teams.",
                    "link": "https://entrackr.com/stalepay",
                    "published": "2026-11-27",
                },
            ],
        }
        hist = {
            "job_first_seen": {
                "https://jobs.ashbyhq.com/sarvam/111": "2026-11-24T00:00:00Z",
                "https://jobs.ashbyhq.com/sarvam/old1": "2026-10-20T00:00:00Z",
                "https://jobs.ashbyhq.com/sarvam/old2": "2026-10-18T00:00:00Z",
            }
        }
        return cfg, hub, hist, []

    def test_01_predictions_classification_and_disclaimers(self) -> None:
        cfg, hub, hist, rss = self._sample_inputs()
        payload = build_predictions_payload(hub_data=hub, history_data=hist, live_rss=rss, sources_cfg=cfg)
        self.assertIn("Verify independently", payload["disclaimer"])
        by_name = {f["company"]: f for f in payload["forecasts"]}

        self.assertEqual(by_name["Sarvam AI"]["signal_status"], "Expansion Wave")
        self.assertTrue(by_name["Sarvam AI"]["direct_jobs_available"])
        self.assertEqual(by_name["StalePay"]["signal_status"], "Reported Caution News")
        self.assertIn("Press Report", by_name["StalePay"]["layoff_freeze_risk"])
        self.assertEqual(by_name["NewWave Robotics"]["signal_status"], "Pre-ATS Cold-Pitch Window")
        self.assertEqual(by_name["VoltGrid"]["signal_status"], "Pre-IPO / Liquidity Track")

        # Broken / unreachable link alone MUST NOT trigger Caution false positives
        hub["startups"].append({
            "Company": "BotBlocked Unicorn",
            "Ecosystem": "Tech",
            "Stage": "Scaleup",
            "City Hub": "Bengaluru",
            "Industry": "Retail Tech",
            "Career Link": "https://blocked.example/careers",
            "Open Roles": "0",
            "hiring_delta": 0,
            "link_status": "broken",
        })
        p2 = build_predictions_payload(hub_data=hub, history_data=hist, live_rss=rss, sources_cfg=cfg)
        b2 = {f["company"]: f for f in p2["forecasts"]}
        self.assertEqual(b2["BotBlocked Unicorn"]["signal_status"], "ATS Link Unverified")

    def test_02_backtester_and_rss_generation(self) -> None:
        cfg, hub, hist, rss = self._sample_inputs()
        payload = build_predictions_payload(hub_data=hub, history_data=hist, live_rss=rss, sources_cfg=cfg)
        with tempfile.TemporaryDirectory() as tmp:
            bt = compute_backtest_accuracy(
                hub_data=hub,
                history_data=hist,
                predictions_payload=payload,
                snapshot_log_path=Path(tmp) / "snaps.json",
            )
            self.assertGreaterEqual(bt["historical_cohort_size"], 1)
            self.assertGreaterEqual(len(bt["honest_methodology_notes"]), 2)

            rss_file = write_alerts_rss(payload, Path(tmp) / "alerts.xml")
            root = ET.fromstring(rss_file.read_text(encoding="utf-8"))
            self.assertEqual(root.tag, "rss")
            self.assertGreaterEqual(len(root.findall(".//item")), 3)

    def test_03_suppressions_opt_out_and_polls_schema(self) -> None:
        cfg, hub, hist, rss = self._sample_inputs()
        payload = build_predictions_payload(
            hub_data=hub,
            history_data=hist,
            live_rss=rss,
            sources_cfg=cfg,
            suppressions={"excluded_companies": ["StalePay"]},
        )
        names = {f["company"] for f in payload["forecasts"]}
        self.assertNotIn("StalePay", names)
        polls_path = Path(__file__).resolve().parent.parent / "data" / "polls.json"
        polls_db = json.loads(polls_path.read_text(encoding="utf-8"))
        self.assertGreaterEqual(len(polls_db.get("polls", [])), 3)

    def test_04_founder_verified_override_clears_caution(self) -> None:
        cfg, hub, hist, rss = self._sample_inputs()
        payload = build_predictions_payload(
            hub_data=hub,
            history_data=hist,
            live_rss=rss,
            sources_cfg=cfg,
            suppressions={
                "verified_overrides": {
                    "StalePay": {
                        "signal_status": "Steady Selective Hiring",
                        "layoff_freeze_risk": "Low (Founder Verified)",
                        "note": "Profitable and hiring selectively via direct referrals.",
                        "proof_url": "https://stalepay.example/update",
                    }
                }
            },
        )
        by_name = {f["company"]: f for f in payload["forecasts"]}
        self.assertTrue(by_name["StalePay"]["founder_verified"])
        self.assertEqual(by_name["StalePay"]["signal_status"], "Steady Selective Hiring")
        self.assertIn("Founder Verified", by_name["StalePay"]["layoff_freeze_risk"])

    def test_05_trends_history_and_skill_demand(self) -> None:
        from pulse_engine.trends import build_trends_payload

        cfg, hub, hist, rss = self._sample_inputs()
        payload = build_predictions_payload(hub_data=hub, history_data=hist, live_rss=rss, sources_cfg=cfg)
        tr = build_trends_payload(hub_data=hub, history_data=hist, predictions_payload=payload)
        self.assertGreaterEqual(len(tr["monthly_history"]), 2)
        self.assertGreaterEqual(len(tr["role_demand"]), 2)
        self.assertGreaterEqual(len(tr["skill_demand"]), 5)
        self.assertGreaterEqual(len(tr["seniority_mix"]), 1)


if __name__ == "__main__":
    unittest.main()
