# India-Startup-Pulse

> **Companions:** [India-Startups-Hiring Live Jobs Board](https://hemant2ai.github.io/India-Startups-Hiring/)  
> **RSS Alert Feed:** [`assets/alerts.xml`](assets/alerts.xml)

**India-Startup-Pulse** is an open-source multi-signal forecasting, expansion radar, and offer sanity-check engine for the Indian startup ecosystem. It connects longitudinal career-board velocity (from [India-Startups-Hiring](https://github.com/hemant2ai/India-Startups-Hiring)) with live startup RSS coverage (`Entrackr`, `Inc42`, `YourStory`) to generate:

1. [`data/predictions.json`](data/predictions.json) — Startup-level hiring waves, Pre-ATS cold-pitch windows, Pre-IPO governance tracks, predicted next roles/hubs, caution watch flags, and tailored interview questions.
2. [`data/backtest_accuracy.json`](data/backtest_accuracy.json) — Historical follow-through tracking on prior ATS hiring bursts plus rolling daily calibration snapshots.
3. [`assets/alerts.xml`](assets/alerts.xml) — Automated RSS 2.0 notifications for new expansion waves, pre-ATS raises, IPO preparations, and caution flags.
4. [`index.html`](index.html) — Self-contained web portal with a **Simple Career Mode / Analyst Mode** toggle, **Before I Join Offer Sanity-Check**, and direct **Apply** links back to `India-Startups-Hiring`.

---

## Mandatory Disclaimers & Open-Source Limitations

- **Heuristic Estimates Only — Not Financial, Legal, or Career Advice:** Every signal in `India-Startup-Pulse` is computed automatically from public news RSS feeds and public career pages.
- **No Proof of Distress:** A **`Verify Runway / Caution`** flag is **not** factual proof of layoffs, insolvency, or financial trouble. Startups frequently run profitable/bootstrapped, close undisclosed internal bridge rounds, or pause public ATS links while hiring via referrals.
- **Verify Independently:** Always cross-check against official Ministry of Corporate Affairs (MCA) filings, SEBI disclosures, audited statements, and direct leadership conversations.
- **Right of Correction:** Founders or team members can request immediate status updates via the [Company Data Correction Issue Template](.github/ISSUE_TEMPLATE/correction.md).

---

## Quickstart

```bash
# Sync live signals (or add --offline to test purely from local snapshots)
python run_pulse.py

# Run unit tests
python -m unittest discover -s tests -v
```
