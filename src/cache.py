from __future__ import annotations

import sqlite3
import time
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Optional, Protocol

import numpy as np


class Embedder(Protocol):
    """Protocol for text embedding providers."""

    def embed(self, text: str) -> np.ndarray:
        """Return a 1-D float32 embedding vector for the given text."""
        ...


class FastEmbedder:
    """Local ONNX embedder powered by FastEmbed (BGE-small-en-v1.5)."""

    def __init__(self, model_name: str = "BAAI/bge-small-en-v1.5") -> None:
        from fastembed import TextEmbedding

        self._model = TextEmbedding(model_name=model_name)

    def embed(self, text: str) -> np.ndarray:
        vec = next(self._model.embed([text]))
        arr = np.asarray(vec, dtype=np.float32)
        norm = np.linalg.norm(arr)
        return arr / norm if norm > 0 else arr


@dataclass
class CacheEntry:
    id: str
    namespace: str
    model: str
    prompt: str
    response: str
    embedding: np.ndarray
    tokens_prompt: int
    tokens_completion: int
    created_at: float
    ttl_seconds: int
    hit_count: int = 0


@dataclass
class CacheLookupResult:
    hit: bool
    similarity: float
    latency_ms: float
    entry: Optional[CacheEntry] = None
    best_candidate: Optional[CacheEntry] = None
    threshold_used: float = 0.90
    bypassed: bool = False
    bypass_reason: Optional[str] = None


class SemanticCache:
    """SQLite-backed semantic cache using cosine similarity over normalized embeddings."""

    def __init__(
        self,
        db_path: str | Path = "data/gateway.db",
        embedder: Optional[Embedder] = None,
        similarity_threshold: float = 0.90,
        default_ttl_seconds: int = 3600,
        max_entries: int = 500,
        time_fn: Callable[[], float] = time.time,
    ) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._embedder = embedder
        self.similarity_threshold = similarity_threshold
        self.default_ttl_seconds = default_ttl_seconds
        self.max_entries = max_entries
        self._time = time_fn
        self._init_db()

    @property
    def embedder(self) -> Embedder:
        if self._embedder is None:
            self._embedder = FastEmbedder()
        return self._embedder

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path))
        conn.row_factory = sqlite3.Row
        return conn

    def _init_db(self) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS cache_entries (
                    id TEXT PRIMARY KEY,
                    namespace TEXT NOT NULL,
                    model TEXT NOT NULL,
                    prompt TEXT NOT NULL,
                    response TEXT NOT NULL,
                    embedding BLOB NOT NULL,
                    tokens_prompt INTEGER NOT NULL DEFAULT 0,
                    tokens_completion INTEGER NOT NULL DEFAULT 0,
                    created_at REAL NOT NULL,
                    ttl_seconds INTEGER NOT NULL,
                    hit_count INTEGER NOT NULL DEFAULT 0,
                    last_accessed_at REAL NOT NULL DEFAULT 0
                )
                """
            )
            existing_cols = {
                row["name"] for row in conn.execute("PRAGMA table_info(cache_entries)").fetchall()
            }
            if "last_accessed_at" not in existing_cols:
                conn.execute(
                    "ALTER TABLE cache_entries ADD COLUMN last_accessed_at REAL NOT NULL DEFAULT 0"
                )
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_cache_ns_model ON cache_entries(namespace, model)"
            )

    @staticmethod
    def _normalize(vec: np.ndarray) -> np.ndarray:
        arr = np.asarray(vec, dtype=np.float32)
        norm = np.linalg.norm(arr)
        return arr / norm if norm > 0 else arr

    @staticmethod
    def should_bypass(
        temperature: float = 0.0,
        stream: bool = False,
        bypass: bool = False,
    ) -> Optional[str]:
        if bypass:
            return "explicit_bypass"
        if stream:
            return "streaming_request"
        if temperature > 0.7:
            return "high_temperature"
        return None

    def get(
        self,
        prompt: str,
        model: str = "default",
        namespace: str = "default",
        temperature: float = 0.0,
        stream: bool = False,
        bypass: bool = False,
        threshold_override: Optional[float] = None,
    ) -> CacheLookupResult:
        start = time.perf_counter()
        active_threshold = (
            threshold_override if threshold_override is not None else self.similarity_threshold
        )
        bypass_reason = self.should_bypass(temperature=temperature, stream=stream, bypass=bypass)
        if bypass_reason is not None:
            return CacheLookupResult(
                hit=False,
                similarity=0.0,
                latency_ms=(time.perf_counter() - start) * 1000.0,
                threshold_used=active_threshold,
                bypassed=True,
                bypass_reason=bypass_reason,
            )

        query_vec = self._normalize(self.embedder.embed(prompt))
        now = self._time()

        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT id, namespace, model, prompt, response, embedding,
                       tokens_prompt, tokens_completion, created_at, ttl_seconds, hit_count
                FROM cache_entries
                WHERE namespace = ? AND model = ?
                """,
                (namespace, model),
            ).fetchall()

        best_entry: Optional[CacheEntry] = None
        best_sim = -1.0

        for row in rows:
            if now - row["created_at"] > row["ttl_seconds"]:
                continue
            emb = np.frombuffer(row["embedding"], dtype=np.float32)
            sim = float(np.dot(query_vec, emb))
            if sim > best_sim:
                best_sim = sim
                best_entry = CacheEntry(
                    id=row["id"],
                    namespace=row["namespace"],
                    model=row["model"],
                    prompt=row["prompt"],
                    response=row["response"],
                    embedding=emb,
                    tokens_prompt=row["tokens_prompt"],
                    tokens_completion=row["tokens_completion"],
                    created_at=row["created_at"],
                    ttl_seconds=row["ttl_seconds"],
                    hit_count=row["hit_count"],
                )

        if best_entry is not None and best_sim >= active_threshold:
            with self._connect() as conn:
                conn.execute(
                    "UPDATE cache_entries SET hit_count = hit_count + 1, last_accessed_at = ? WHERE id = ?",
                    (now, best_entry.id),
                )
            best_entry.hit_count += 1
            return CacheLookupResult(
                hit=True,
                similarity=best_sim,
                latency_ms=(time.perf_counter() - start) * 1000.0,
                entry=best_entry,
                best_candidate=best_entry,
                threshold_used=active_threshold,
            )

        return CacheLookupResult(
            hit=False,
            similarity=max(best_sim, 0.0),
            latency_ms=(time.perf_counter() - start) * 1000.0,
            best_candidate=best_entry if best_sim > 0 else None,
            threshold_used=active_threshold,
        )

    def record_hit(self, entry_id: str) -> None:
        """Increment hit_count and refresh LRU timestamp for an entry promoted via gray-zone check."""
        now = self._time()
        with self._connect() as conn:
            conn.execute(
                "UPDATE cache_entries SET hit_count = hit_count + 1, last_accessed_at = ? WHERE id = ?",
                (now, entry_id),
            )

    def set(
        self,
        prompt: str,
        response: str,
        model: str = "default",
        namespace: str = "default",
        tokens_prompt: int = 0,
        tokens_completion: int = 0,
        ttl_seconds: Optional[int] = None,
    ) -> CacheEntry:
        emb = self._normalize(self.embedder.embed(prompt))
        entry = CacheEntry(
            id=str(uuid.uuid4()),
            namespace=namespace,
            model=model,
            prompt=prompt,
            response=response,
            embedding=emb,
            tokens_prompt=tokens_prompt,
            tokens_completion=tokens_completion,
            created_at=self._time(),
            ttl_seconds=ttl_seconds if ttl_seconds is not None else self.default_ttl_seconds,
            hit_count=0,
        )
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO cache_entries (
                    id, namespace, model, prompt, response, embedding,
                    tokens_prompt, tokens_completion, created_at, ttl_seconds, hit_count, last_accessed_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    entry.id,
                    entry.namespace,
                    entry.model,
                    entry.prompt,
                    entry.response,
                    entry.embedding.tobytes(),
                    entry.tokens_prompt,
                    entry.tokens_completion,
                    entry.created_at,
                    entry.ttl_seconds,
                    entry.hit_count,
                    entry.created_at,
                ),
            )
            if self.max_entries > 0:
                conn.execute(
                    """
                    DELETE FROM cache_entries
                    WHERE id IN (
                        SELECT id FROM cache_entries
                        ORDER BY last_accessed_at DESC, created_at DESC
                        LIMIT -1 OFFSET ?
                    )
                    """,
                    (self.max_entries,),
                )
        return entry

    def stats(self, namespace: Optional[str] = None) -> dict:
        with self._connect() as conn:
            if namespace:
                row = conn.execute(
                    "SELECT COUNT(*) AS entries, COALESCE(SUM(hit_count), 0) AS hits FROM cache_entries WHERE namespace = ?",
                    (namespace,),
                ).fetchone()
            else:
                row = conn.execute(
                    "SELECT COUNT(*) AS entries, COALESCE(SUM(hit_count), 0) AS hits FROM cache_entries"
                ).fetchone()
        return {"entries": int(row["entries"]), "total_hits": int(row["hits"])}

    def clear(self, namespace: Optional[str] = None) -> int:
        with self._connect() as conn:
            if namespace:
                cur = conn.execute("DELETE FROM cache_entries WHERE namespace = ?", (namespace,))
            else:
                cur = conn.execute("DELETE FROM cache_entries")
            return cur.rowcount
