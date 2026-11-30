"""SQLite-backed daily snapshot store for hiring velocity measurement.

Tables
------
snapshots   – one row per (run_date, company_slug, job_id)
link_checks – ATS link health log (3-strike rule before flagging Unverified)

Cold-start rule: on a company's first ever crawl all jobs are recorded but
  NOT counted as "new".  Only after >= MIN_HISTORY_DAYS of snapshot history
  does a company qualify for expansion_wave.

Usage
-----
    from pulse_engine.snapshot_store import SnapshotStore
    store = SnapshotStore()
    store.record_snapshot("2026-11-30", "sarvam-ai", job_rows)
    delta = store.compute_delta("sarvam-ai", window_days=14)
"""

from __future__ import annotations

import contextlib
import hashlib
import sqlite3
import statistics
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent
DB_PATH = REPO_ROOT / "data" / "snapshots.db"

MIN_HISTORY_DAYS = 14      # days of history before expansion_wave is eligible
EXPANSION_RATIO = 0.20     # net-new must be >= 20% of median open (last 60d)
EXPANSION_MIN_ABS = 3      # floor: at least 3 net-new regardless of ratio
EVERGREEN_DAYS = 90        # roles open longer than this are flagged evergreen
LINK_STRIKE_COUNT = 3      # strikes before "ATS Link Unverified"
LINK_STRIKE_WINDOW_DAYS = 3


def _slug_from_name(name: str) -> str:
    import re
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")


class SnapshotStore:
    """Thread-safe SQLite snapshot store with connection-per-call."""

    def __init__(self, db_path: Path = DB_PATH) -> None:
        self.db_path = db_path
        db_path.parent.mkdir(parents=True, exist_ok=True)
        self._ensure_schema()

    # ── Schema ────────────────────────────────────────────────────────────

    @contextlib.contextmanager
    def _conn(self):
        conn = sqlite3.connect(str(self.db_path))
        conn.row_factory = sqlite3.Row
        try:
            yield conn
            conn.commit()
        finally:
            conn.close()

    def _ensure_schema(self) -> None:
        with self._conn() as conn:
            conn.executescript("""
CREATE TABLE IF NOT EXISTS snapshots (
    run_date     TEXT NOT NULL,  -- YYYY-MM-DD
    company_slug TEXT NOT NULL,
    job_id       TEXT NOT NULL,  -- application URL or ATS job id
    title        TEXT,
    location     TEXT,
    role_family  TEXT,
    source       TEXT,
    is_first_crawl INTEGER DEFAULT 0,  -- 1 = cold-start row, not counted as "new"
    PRIMARY KEY (run_date, company_slug, job_id)
);
CREATE INDEX IF NOT EXISTS idx_snap_slug_date ON snapshots(company_slug, run_date);

CREATE TABLE IF NOT EXISTS link_checks (
    check_date   TEXT NOT NULL,  -- YYYY-MM-DD
    company_slug TEXT NOT NULL,
    url          TEXT NOT NULL,
    http_status  INTEGER,
    reason       TEXT,           -- ok | 403 | 429 | timeout | dns | unknown
    PRIMARY KEY (check_date, company_slug)
);
CREATE INDEX IF NOT EXISTS idx_lc_slug ON link_checks(company_slug, check_date);
""")

    # ── Write ─────────────────────────────────────────────────────────────

    def record_snapshot(
        self,
        run_date: str,
        company_slug: str,
        jobs: list[dict[str, Any]],
    ) -> None:
        """Persist today's job list for a company.  Marks first-crawl rows."""
        is_first = not self.has_prior_history(company_slug)
        rows = [
            (
                run_date,
                company_slug,
                str(j.get("Application Link") or j.get("job_id") or ""),
                str(j.get("Role/Title") or j.get("title") or ""),
                str(j.get("Location") or j.get("City Hub") or ""),
                str(j.get("Role Track") or j.get("role_family") or ""),
                str(j.get("Source") or j.get("source") or ""),
                1 if is_first else 0,
            )
            for j in jobs
            if j.get("Application Link") or j.get("job_id")
        ]
        with self._conn() as conn:
            conn.executemany(
                "INSERT OR IGNORE INTO snapshots "
                "(run_date, company_slug, job_id, title, location, role_family, source, is_first_crawl) "
                "VALUES (?,?,?,?,?,?,?,?)",
                rows,
            )

    def record_link_check(
        self,
        check_date: str,
        company_slug: str,
        url: str,
        http_status: int | None,
        reason: str,
    ) -> None:
        with self._conn() as conn:
            conn.execute(
                "INSERT OR REPLACE INTO link_checks (check_date, company_slug, url, http_status, reason) "
                "VALUES (?,?,?,?,?)",
                (check_date, company_slug, url, http_status, reason),
            )

    # ── Query ─────────────────────────────────────────────────────────────

    def has_prior_history(self, company_slug: str) -> bool:
        with self._conn() as conn:
            row = conn.execute(
                "SELECT COUNT(DISTINCT run_date) FROM snapshots WHERE company_slug=? AND is_first_crawl=0",
                (company_slug,),
            ).fetchone()
            return (row[0] or 0) > 0

    def snapshot_days(self, company_slug: str) -> int:
        """How many distinct run_dates exist for this company (non-cold-start)."""
        with self._conn() as conn:
            row = conn.execute(
                "SELECT COUNT(DISTINCT run_date) FROM snapshots WHERE company_slug=? AND is_first_crawl=0",
                (company_slug,),
            ).fetchone()
            return row[0] or 0

    def compute_delta(
        self,
        company_slug: str,
        *,
        window_days: int = 14,
        baseline_days: int = 60,
        as_of_date: str | None = None,
    ) -> dict[str, Any]:
        """Compute net-new roles and expansion eligibility.

        Returns:
            snapshot_days, net_new, baseline_median, threshold, is_expansion_eligible,
            new_role_families, evergreen_job_ids, ineligibility_reason
        """
        today = as_of_date or datetime.now(timezone.utc).strftime("%Y-%m-%d")
        cutoff_14 = (datetime.strptime(today, "%Y-%m-%d") - timedelta(days=window_days)).strftime("%Y-%m-%d")
        cutoff_60 = (datetime.strptime(today, "%Y-%m-%d") - timedelta(days=baseline_days)).strftime("%Y-%m-%d")

        days = self.snapshot_days(company_slug)

        with self._conn() as conn:
            # Job ids seen before the window
            prior_rows = conn.execute(
                "SELECT DISTINCT job_id FROM snapshots WHERE company_slug=? AND run_date < ? AND is_first_crawl=0",
                (company_slug, cutoff_14),
            ).fetchall()
            prior_ids = {r["job_id"] for r in prior_rows}

            # Job ids in the window
            window_rows = conn.execute(
                "SELECT job_id, role_family, run_date FROM snapshots WHERE company_slug=? AND run_date >= ? AND is_first_crawl=0",
                (company_slug, cutoff_14),
            ).fetchall()
            window_ids = {r["job_id"] for r in window_rows}
            new_ids = window_ids - prior_ids
            new_role_families = {r["role_family"] for r in window_rows if r["job_id"] in new_ids and r["role_family"]}

            # Daily open counts for baseline
            daily_counts_rows = conn.execute(
                "SELECT run_date, COUNT(DISTINCT job_id) as cnt FROM snapshots "
                "WHERE company_slug=? AND run_date BETWEEN ? AND ? AND is_first_crawl=0 "
                "GROUP BY run_date",
                (company_slug, cutoff_60, cutoff_14),
            ).fetchall()
            daily_counts = [r["cnt"] for r in daily_counts_rows]
            baseline_median = statistics.median(daily_counts) if daily_counts else 0

            # Evergreen: job_ids seen first >= EVERGREEN_DAYS ago still open today
            evergreen_cutoff = (datetime.strptime(today, "%Y-%m-%d") - timedelta(days=EVERGREEN_DAYS)).strftime("%Y-%m-%d")
            old_first_seen = conn.execute(
                "SELECT job_id, MIN(run_date) as first_seen FROM snapshots WHERE company_slug=? AND is_first_crawl=0 "
                "GROUP BY job_id HAVING first_seen <= ?",
                (company_slug, evergreen_cutoff),
            ).fetchall()
            old_job_ids = {r["job_id"] for r in old_first_seen}
            # Still open today
            today_rows = conn.execute(
                "SELECT DISTINCT job_id FROM snapshots WHERE company_slug=? AND run_date=?",
                (company_slug, today),
            ).fetchall()
            today_ids = {r["job_id"] for r in today_rows}
            evergreen_ids = list(old_job_ids & today_ids)

        threshold = max(EXPANSION_MIN_ABS, EXPANSION_RATIO * float(baseline_median))
        net_new = len(new_ids)
        ineligibility_reason = ""
        if days < MIN_HISTORY_DAYS:
            ineligibility_reason = f"insufficient_history ({days} days < {MIN_HISTORY_DAYS})"

        is_expansion = (
            days >= MIN_HISTORY_DAYS
            and net_new >= threshold
            and len(new_role_families) >= 2
        )

        return {
            "snapshot_days": days,
            "net_new_14d": net_new,
            "baseline_median_open_60d": float(baseline_median),
            "expansion_threshold": float(threshold),
            "new_role_families": sorted(new_role_families),
            "is_expansion_eligible": is_expansion,
            "ineligibility_reason": ineligibility_reason,
            "evergreen_job_ids": evergreen_ids,
        }

    def ats_link_unverified(self, company_slug: str) -> tuple[bool, str]:
        """Return (True, reason) if 3 consecutive failures within LINK_STRIKE_WINDOW_DAYS."""
        with self._conn() as conn:
            rows = conn.execute(
                "SELECT check_date, reason FROM link_checks WHERE company_slug=? ORDER BY check_date DESC LIMIT ?",
                (company_slug, LINK_STRIKE_COUNT),
            ).fetchall()
        if len(rows) < LINK_STRIKE_COUNT:
            return False, ""
        # All must be failures
        failures = [r for r in rows if r["reason"] not in ("ok",)]
        if len(failures) < LINK_STRIKE_COUNT:
            return False, ""
        # Must span <= LINK_STRIKE_WINDOW_DAYS
        dates = sorted(r["check_date"] for r in rows)
        span = (datetime.strptime(dates[-1], "%Y-%m-%d") - datetime.strptime(dates[0], "%Y-%m-%d")).days
        if span > LINK_STRIKE_WINDOW_DAYS:
            return False, ""
        reason = rows[0]["reason"]
        return True, reason

    # ── Maintenance ───────────────────────────────────────────────────────

    def prune_old_snapshots(self, keep_days: int = 90) -> int:
        cutoff = (datetime.now(timezone.utc) - timedelta(days=keep_days)).strftime("%Y-%m-%d")
        with self._conn() as conn:
            cur = conn.execute("DELETE FROM snapshots WHERE run_date < ?", (cutoff,))
            conn.execute("DELETE FROM link_checks WHERE check_date < ?", (cutoff,))
            return cur.rowcount

    # ── Repost / ghost detection ──────────────────────────────────────────

    @staticmethod
    def title_location_hash(title: str, location: str) -> str:
        blob = f"{title.strip().lower()}|{location.strip().lower()}"
        return hashlib.md5(blob.encode()).hexdigest()[:12]

    def find_reposts(self, company_slug: str, as_of_date: str | None = None) -> list[dict[str, Any]]:
        """Return job_ids that share a title+location hash with another job_id (potential reposts)."""
        today = as_of_date or datetime.now(timezone.utc).strftime("%Y-%m-%d")
        with self._conn() as conn:
            rows = conn.execute(
                "SELECT DISTINCT job_id, title, location FROM snapshots WHERE company_slug=? AND run_date=?",
                (company_slug, today),
            ).fetchall()
        seen: dict[str, str] = {}
        reposts: list[dict[str, Any]] = []
        for r in rows:
            h = self.title_location_hash(r["title"] or "", r["location"] or "")
            if h in seen:
                reposts.append({"job_id": r["job_id"], "duplicate_of": seen[h], "hash": h})
            else:
                seen[h] = r["job_id"]
        return reposts
