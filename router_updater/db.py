"""SQLite local do roteador (WAL)."""

from __future__ import annotations

import sqlite3
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from router_updater.paths import db_path

DEFAULT_HARD_CAP_USD = 10.00
SCHEMA = """
CREATE TABLE IF NOT EXISTS executions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    lane TEXT NOT NULL,
    model_slug TEXT NOT NULL,
    is_canary INTEGER NOT NULL DEFAULT 0,
    success INTEGER NOT NULL,
    error_type TEXT,
    http_status INTEGER,
    retry_count INTEGER NOT NULL DEFAULT 0,
    latency_ttft_ms REAL,
    latency_total_ms REAL,
    prompt_tokens INTEGER,
    completion_tokens INTEGER,
    cost_usd REAL NOT NULL DEFAULT 0,
    used_fallback INTEGER NOT NULL DEFAULT 0,
    user_feedback INTEGER NOT NULL DEFAULT 0,
    created_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS budget_ledger (
    month TEXT PRIMARY KEY,
    spent_usd REAL NOT NULL DEFAULT 0,
    hard_cap_usd REAL NOT NULL DEFAULT 10.00,
    mode TEXT NOT NULL DEFAULT 'eco_balanced'
);
CREATE TABLE IF NOT EXISTS circuit_state (
    model_slug TEXT PRIMARY KEY,
    consecutive_failures INTEGER NOT NULL DEFAULT 0,
    cooldown_until REAL,
    last_error TEXT,
    last_cooldown_seconds REAL NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS weekly_runs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    run_at REAL NOT NULL,
    source_week TEXT,
    promoted_json TEXT,
    demoted_json TEXT,
    unmatched_json TEXT,
    applied INTEGER NOT NULL DEFAULT 0,
    notes TEXT
);
CREATE TABLE IF NOT EXISTS canary_results (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id INTEGER,
    lane TEXT NOT NULL,
    model_slug TEXT NOT NULL,
    passed INTEGER NOT NULL,
    score REAL,
    cost_usd REAL NOT NULL DEFAULT 0,
    latency_ms REAL,
    details TEXT
);
CREATE INDEX IF NOT EXISTS idx_exec_lane_model_time
    ON executions (lane, model_slug, created_at);
"""


def utc_month(now: float | None = None) -> str:
    stamp = datetime.fromtimestamp(now if now is not None else time.time(), tz=timezone.utc)
    return stamp.strftime("%Y-%m")


def connect(path: Path | None = None) -> sqlite3.Connection:
    target = path or db_path()
    target.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(target), timeout=5.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")
    conn.executescript(SCHEMA)
    _ensure_circuit_column(conn)
    return conn


def _ensure_circuit_column(conn: sqlite3.Connection) -> None:
    cols = {row[1] for row in conn.execute("PRAGMA table_info(circuit_state)")}
    if "last_cooldown_seconds" not in cols:
        conn.execute(
            "ALTER TABLE circuit_state ADD COLUMN last_cooldown_seconds REAL NOT NULL DEFAULT 0"
        )
        conn.commit()


def ensure_month(
    conn: sqlite3.Connection,
    *,
    month: str | None = None,
    hard_cap_usd: float = DEFAULT_HARD_CAP_USD,
) -> sqlite3.Row:
    key = month or utc_month()
    conn.execute(
        """
        INSERT INTO budget_ledger (month, spent_usd, hard_cap_usd, mode)
        VALUES (?, 0, ?, 'eco_balanced')
        ON CONFLICT(month) DO NOTHING
        """,
        (key, hard_cap_usd),
    )
    conn.commit()
    row = conn.execute("SELECT * FROM budget_ledger WHERE month = ?", (key,)).fetchone()
    assert row is not None
    return row


def budget_mode(spent_usd: float, hard_cap_usd: float) -> str:
    if hard_cap_usd <= 0:
        return "locked_free_only"
    ratio = spent_usd / hard_cap_usd
    if ratio >= 1.0:
        return "locked_free_only"
    if ratio >= 0.90:
        return "survival"
    if ratio >= 0.70:
        return "eco_strict"
    return "eco_balanced"


def get_budget(conn: sqlite3.Connection, *, month: str | None = None) -> dict[str, Any]:
    row = ensure_month(conn, month=month)
    spent = float(row["spent_usd"])
    cap = float(row["hard_cap_usd"])
    mode = budget_mode(spent, cap)
    if row["mode"] != mode:
        conn.execute("UPDATE budget_ledger SET mode = ? WHERE month = ?", (mode, row["month"]))
        conn.commit()
    return {
        "month": row["month"],
        "spent_usd": spent,
        "hard_cap_usd": cap,
        "mode": mode,
        "ratio": 0.0 if cap <= 0 else spent / cap,
    }


def add_spend(
    conn: sqlite3.Connection,
    cost_usd: float,
    *,
    month: str | None = None,
    hard_cap_usd: float | None = None,
) -> dict[str, Any]:
    current = get_budget(conn, month=month)
    cap = hard_cap_usd if hard_cap_usd is not None else current["hard_cap_usd"]
    spent = max(0.0, current["spent_usd"] + max(0.0, float(cost_usd)))
    mode = budget_mode(spent, cap)
    conn.execute(
        """
        UPDATE budget_ledger
        SET spent_usd = ?, hard_cap_usd = ?, mode = ?
        WHERE month = ?
        """,
        (spent, cap, mode, current["month"]),
    )
    conn.commit()
    return get_budget(conn, month=current["month"])


def set_spend(
    conn: sqlite3.Connection,
    spent_usd: float,
    *,
    month: str | None = None,
    hard_cap_usd: float = DEFAULT_HARD_CAP_USD,
) -> dict[str, Any]:
    key = month or utc_month()
    ensure_month(conn, month=key, hard_cap_usd=hard_cap_usd)
    mode = budget_mode(spent_usd, hard_cap_usd)
    conn.execute(
        """
        UPDATE budget_ledger
        SET spent_usd = ?, hard_cap_usd = ?, mode = ?
        WHERE month = ?
        """,
        (max(0.0, spent_usd), hard_cap_usd, mode, key),
    )
    conn.commit()
    return get_budget(conn, month=key)


def record_execution(
    conn: sqlite3.Connection,
    *,
    lane: str,
    model_slug: str,
    success: bool,
    is_canary: bool = False,
    error_type: str | None = None,
    http_status: int | None = None,
    retry_count: int = 0,
    latency_ttft_ms: float | None = None,
    latency_total_ms: float | None = None,
    prompt_tokens: int | None = None,
    completion_tokens: int | None = None,
    cost_usd: float = 0.0,
    used_fallback: bool = False,
    user_feedback: int = 0,
    created_at: float | None = None,
) -> int:
    feedback = int(user_feedback)
    if feedback not in (-1, 0, 1):
        raise ValueError("user_feedback deve ser -1, 0 ou 1")
    cursor = conn.execute(
        """
        INSERT INTO executions (
            lane, model_slug, is_canary, success, error_type, http_status,
            retry_count, latency_ttft_ms, latency_total_ms, prompt_tokens,
            completion_tokens, cost_usd, used_fallback, user_feedback, created_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            lane,
            model_slug,
            1 if is_canary else 0,
            1 if success else 0,
            error_type,
            http_status,
            int(retry_count),
            latency_ttft_ms,
            latency_total_ms,
            prompt_tokens,
            completion_tokens,
            float(cost_usd),
            1 if used_fallback else 0,
            feedback,
            created_at if created_at is not None else time.time(),
        ),
    )
    conn.commit()
    return int(cursor.lastrowid)


def window_stats(
    conn: sqlite3.Connection,
    *,
    lane: str,
    model_slug: str,
    days: int = 14,
    now: float | None = None,
) -> dict[str, Any]:
    cutoff = (now if now is not None else time.time()) - days * 86400
    rows = conn.execute(
        """
        SELECT success, error_type, http_status, retry_count, latency_total_ms,
               cost_usd, user_feedback
        FROM executions
        WHERE lane = ? AND model_slug = ? AND created_at >= ?
        """,
        (lane, model_slug, cutoff),
    ).fetchall()
    successes = 0
    failures = 0
    retries = 0
    feedback_up = 0
    feedback_down = 0
    rate_limited = 0
    success_costs: list[float] = []
    latencies: list[float] = []
    for row in rows:
        if row["success"]:
            successes += 1
            success_costs.append(float(row["cost_usd"] or 0.0))
        else:
            failures += 1
        retries += int(row["retry_count"] or 0)
        feedback = int(row["user_feedback"] or 0)
        if feedback == 1:
            feedback_up += 1
        elif feedback == -1:
            feedback_down += 1
        status = row["http_status"]
        error = (row["error_type"] or "").casefold()
        if status == 429 or error in {"timeout", "http_429"}:
            rate_limited += 1
        latency = row["latency_total_ms"]
        if latency is not None:
            latencies.append(float(latency))
    return {
        "n": successes + failures,
        "successes": successes,
        "failures": failures,
        "retries": retries,
        "feedback_up": feedback_up,
        "feedback_down": feedback_down,
        "rate_limited": rate_limited,
        "avg_success_cost": (sum(success_costs) / len(success_costs)) if success_costs else None,
        "latencies": latencies,
    }


def record_feedback(conn: sqlite3.Connection, exec_id: int, vote: int) -> None:
    if vote not in (-1, 1):
        raise ValueError("vote deve ser -1 ou 1")
    cursor = conn.execute(
        "UPDATE executions SET user_feedback = ? WHERE id = ?",
        (vote, exec_id),
    )
    conn.commit()
    if cursor.rowcount != 1:
        raise KeyError(f"execução {exec_id} não encontrada")


def get_circuit(conn: sqlite3.Connection, model_slug: str) -> dict[str, Any]:
    row = conn.execute(
        "SELECT * FROM circuit_state WHERE model_slug = ?",
        (model_slug,),
    ).fetchone()
    if row is None:
        return {
            "model_slug": model_slug,
            "consecutive_failures": 0,
            "cooldown_until": None,
            "last_error": None,
            "last_cooldown_seconds": 0.0,
        }
    return {
        "model_slug": row["model_slug"],
        "consecutive_failures": int(row["consecutive_failures"]),
        "cooldown_until": row["cooldown_until"],
        "last_error": row["last_error"],
        "last_cooldown_seconds": float(row["last_cooldown_seconds"] or 0.0),
    }


def circuit_open(state: dict[str, Any], *, now: float | None = None) -> bool:
    until = state.get("cooldown_until")
    if until is None:
        return False
    return float(until) > (now if now is not None else time.time())


def note_success(conn: sqlite3.Connection, model_slug: str) -> None:
    conn.execute(
        """
        INSERT INTO circuit_state (
            model_slug, consecutive_failures, cooldown_until, last_error, last_cooldown_seconds
        ) VALUES (?, 0, NULL, NULL, 0)
        ON CONFLICT(model_slug) DO UPDATE SET
            consecutive_failures = 0,
            cooldown_until = NULL,
            last_error = NULL,
            last_cooldown_seconds = 0
        """,
        (model_slug,),
    )
    conn.commit()


def note_failure(
    conn: sqlite3.Connection,
    model_slug: str,
    *,
    error: str,
    now: float | None = None,
) -> dict[str, Any]:
    stamp = now if now is not None else time.time()
    state = get_circuit(conn, model_slug)
    consecutive = int(state["consecutive_failures"]) + 1
    last_cooldown = float(state["last_cooldown_seconds"] or 0.0)
    cooldown_until = state["cooldown_until"]
    applied = last_cooldown
    if consecutive >= 2:
        if last_cooldown <= 0:
            applied = 300.0
        else:
            applied = min(1800.0, last_cooldown * 2.0)
        cooldown_until = stamp + applied
        consecutive = 0
    conn.execute(
        """
        INSERT INTO circuit_state (
            model_slug, consecutive_failures, cooldown_until, last_error, last_cooldown_seconds
        ) VALUES (?, ?, ?, ?, ?)
        ON CONFLICT(model_slug) DO UPDATE SET
            consecutive_failures = excluded.consecutive_failures,
            cooldown_until = excluded.cooldown_until,
            last_error = excluded.last_error,
            last_cooldown_seconds = excluded.last_cooldown_seconds
        """,
        (model_slug, consecutive, cooldown_until, error, applied if cooldown_until else last_cooldown),
    )
    conn.commit()
    return get_circuit(conn, model_slug)


def active_cooldowns(conn: sqlite3.Connection, *, now: float | None = None) -> list[dict[str, Any]]:
    stamp = now if now is not None else time.time()
    rows = conn.execute(
        """
        SELECT model_slug, consecutive_failures, cooldown_until, last_error, last_cooldown_seconds
        FROM circuit_state
        WHERE cooldown_until IS NOT NULL AND cooldown_until > ?
        ORDER BY cooldown_until
        """,
        (stamp,),
    ).fetchall()
    return [dict(row) for row in rows]


def insert_weekly_run(
    conn: sqlite3.Connection,
    *,
    source_week: str | None,
    promoted_json: str,
    demoted_json: str,
    unmatched_json: str,
    applied: bool,
    notes: str,
) -> int:
    cursor = conn.execute(
        """
        INSERT INTO weekly_runs (
            run_at, source_week, promoted_json, demoted_json, unmatched_json, applied, notes
        ) VALUES (?, ?, ?, ?, ?, ?, ?)
        """,
        (
            time.time(),
            source_week,
            promoted_json,
            demoted_json,
            unmatched_json,
            1 if applied else 0,
            notes,
        ),
    )
    conn.commit()
    return int(cursor.lastrowid)


def insert_canary_result(
    conn: sqlite3.Connection,
    *,
    run_id: int | None,
    lane: str,
    model_slug: str,
    passed: bool,
    score: float,
    cost_usd: float,
    latency_ms: float | None,
    details: str,
) -> int:
    cursor = conn.execute(
        """
        INSERT INTO canary_results (
            run_id, lane, model_slug, passed, score, cost_usd, latency_ms, details
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            run_id,
            lane,
            model_slug,
            1 if passed else 0,
            score,
            cost_usd,
            latency_ms,
            details,
        ),
    )
    conn.commit()
    return int(cursor.lastrowid)


def latest_canary_pass(
    conn: sqlite3.Connection,
    *,
    lane: str,
    model_slug: str,
) -> bool:
    row = conn.execute(
        """
        SELECT passed FROM canary_results
        WHERE lane = ? AND model_slug = ?
        ORDER BY id DESC LIMIT 1
        """,
        (lane, model_slug),
    ).fetchone()
    return bool(row and row["passed"])
