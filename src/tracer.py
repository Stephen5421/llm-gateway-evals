from __future__ import annotations

import sqlite3
import time
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Optional


@dataclass
class TraceSpan:
    trace_id: str
    timestamp: float
    namespace: str
    model: str
    prompt: str
    response: str
    cache_hit: bool
    cache_similarity: float
    bypass_reason: Optional[str]
    latency_ms: float
    tokens_prompt: int
    tokens_completion: int
    tokens_saved: int
    estimated_cost_usd: float
    cost_saved_usd: float
    provider: str
    matched_prompt: Optional[str] = None
    threshold_used: float = 0.85


class TraceLogger:
    """SQLite-backed structured trace logger for gateway requests."""

    # Rough blended rate ($ per 1K tokens) for cost-savings estimation
    COST_PER_1K_TOKENS = 0.002

    def __init__(self, db_path: str | Path = "data/gateway.db") -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path))
        conn.row_factory = sqlite3.Row
        return conn

    def _init_db(self) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS traces (
                    trace_id TEXT PRIMARY KEY,
                    timestamp REAL NOT NULL,
                    namespace TEXT NOT NULL,
                    model TEXT NOT NULL,
                    prompt TEXT NOT NULL,
                    response TEXT NOT NULL,
                    cache_hit INTEGER NOT NULL,
                    cache_similarity REAL NOT NULL,
                    bypass_reason TEXT,
                    latency_ms REAL NOT NULL,
                    tokens_prompt INTEGER NOT NULL,
                    tokens_completion INTEGER NOT NULL,
                    tokens_saved INTEGER NOT NULL,
                    estimated_cost_usd REAL NOT NULL,
                    cost_saved_usd REAL NOT NULL,
                    provider TEXT NOT NULL,
                    matched_prompt TEXT,
                    threshold_used REAL NOT NULL DEFAULT 0.85
                )
                """
            )
            existing_cols = {
                row["name"] for row in conn.execute("PRAGMA table_info(traces)").fetchall()
            }
            if "matched_prompt" not in existing_cols:
                conn.execute("ALTER TABLE traces ADD COLUMN matched_prompt TEXT")
            if "threshold_used" not in existing_cols:
                conn.execute("ALTER TABLE traces ADD COLUMN threshold_used REAL NOT NULL DEFAULT 0.85")
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_traces_ts ON traces(timestamp DESC)"
            )

    def log(
        self,
        *,
        namespace: str,
        model: str,
        prompt: str,
        response: str,
        cache_hit: bool,
        cache_similarity: float,
        bypass_reason: Optional[str],
        latency_ms: float,
        tokens_prompt: int,
        tokens_completion: int,
        provider: str,
        matched_prompt: Optional[str] = None,
        threshold_used: float = 0.85,
    ) -> TraceSpan:
        total_tokens = tokens_prompt + tokens_completion
        tokens_saved = total_tokens if cache_hit else 0
        estimated_cost = 0.0 if cache_hit else (total_tokens / 1000.0) * self.COST_PER_1K_TOKENS
        cost_saved = (tokens_saved / 1000.0) * self.COST_PER_1K_TOKENS

        span = TraceSpan(
            trace_id=str(uuid.uuid4()),
            timestamp=time.time(),
            namespace=namespace,
            model=model,
            prompt=prompt,
            response=response,
            cache_hit=cache_hit,
            cache_similarity=cache_similarity,
            bypass_reason=bypass_reason,
            latency_ms=latency_ms,
            tokens_prompt=tokens_prompt,
            tokens_completion=tokens_completion,
            tokens_saved=tokens_saved,
            estimated_cost_usd=estimated_cost,
            cost_saved_usd=cost_saved,
            provider=provider,
            matched_prompt=matched_prompt,
            threshold_used=threshold_used,
        )

        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO traces (
                    trace_id, timestamp, namespace, model, prompt, response,
                    cache_hit, cache_similarity, bypass_reason, latency_ms,
                    tokens_prompt, tokens_completion, tokens_saved,
                    estimated_cost_usd, cost_saved_usd, provider,
                    matched_prompt, threshold_used
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    span.trace_id,
                    span.timestamp,
                    span.namespace,
                    span.model,
                    span.prompt,
                    span.response,
                    int(span.cache_hit),
                    span.cache_similarity,
                    span.bypass_reason,
                    span.latency_ms,
                    span.tokens_prompt,
                    span.tokens_completion,
                    span.tokens_saved,
                    span.estimated_cost_usd,
                    span.cost_saved_usd,
                    span.provider,
                    span.matched_prompt,
                    span.threshold_used,
                ),
            )
        return span

    def recent(self, limit: int = 20) -> list[dict]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM traces ORDER BY timestamp DESC LIMIT ?", (limit,)
            ).fetchall()
        return [dict(r) for r in rows]

    def summary(self) -> dict:
        with self._connect() as conn:
            row = conn.execute(
                """
                SELECT
                    COUNT(*) AS total_requests,
                    COALESCE(SUM(cache_hit), 0) AS cache_hits,
                    COALESCE(SUM(CASE WHEN provider = 'guardrail' THEN 1 ELSE 0 END), 0) AS guardrail_blocks,
                    COALESCE(AVG(CASE WHEN cache_hit = 1 THEN latency_ms END), 0.0) AS avg_hit_latency_ms,
                    COALESCE(AVG(CASE WHEN cache_hit = 0 THEN latency_ms END), 0.0) AS avg_miss_latency_ms,
                    COALESCE(SUM(tokens_saved), 0) AS total_tokens_saved,
                    COALESCE(SUM(cost_saved_usd), 0.0) AS total_cost_saved_usd
                FROM traces
                """
            ).fetchone()
        total = int(row["total_requests"])
        hits = int(row["cache_hits"])
        return {
            "total_requests": total,
            "cache_hits": hits,
            "guardrail_blocks": int(row["guardrail_blocks"]),
            "cache_hit_rate": round(hits / total, 4) if total > 0 else 0.0,
            "avg_hit_latency_ms": round(float(row["avg_hit_latency_ms"]), 2),
            "avg_miss_latency_ms": round(float(row["avg_miss_latency_ms"]), 2),
            "total_tokens_saved": int(row["total_tokens_saved"]),
            "total_cost_saved_usd": round(float(row["total_cost_saved_usd"]), 6),
        }

    def clear(self) -> int:
        with self._connect() as conn:
            cur = conn.execute("DELETE FROM traces")
            return cur.rowcount
