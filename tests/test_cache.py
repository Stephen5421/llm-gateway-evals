import numpy as np
import pytest

from src.cache import SemanticCache


class FakeEmbedder:
    """Deterministic embedder mapping known phrases to controlled unit vectors."""

    def __init__(self) -> None:
        self.vectors = {
            "what is semantic caching?": np.array([1.0, 0.0, 0.0], dtype=np.float32),
            "explain semantic caching": np.array([0.96, 0.28, 0.0], dtype=np.float32),  # cos ~ 0.96
            "how to bake sourdough bread": np.array([0.0, 1.0, 0.0], dtype=np.float32),  # cos = 0.0
        }

    def embed(self, text: str) -> np.ndarray:
        key = text.lower().strip()
        if key in self.vectors:
            return self.vectors[key]
        return np.array([0.0, 0.0, 1.0], dtype=np.float32)


def test_exact_and_semantic_hit(tmp_path):
    cache = SemanticCache(
        db_path=tmp_path / "test.db",
        embedder=FakeEmbedder(),
        similarity_threshold=0.90,
    )
    cache.set(
        prompt="What is semantic caching?",
        response="Semantic caching stores LLM responses by embedding similarity.",
        tokens_prompt=10,
        tokens_completion=15,
    )

    exact = cache.get("What is semantic caching?")
    assert exact.hit is True
    assert exact.similarity == pytest.approx(1.0, abs=1e-5)
    assert exact.entry is not None
    assert exact.entry.hit_count == 1

    paraphrase = cache.get("Explain semantic caching")
    assert paraphrase.hit is True
    assert paraphrase.similarity >= 0.90
    assert paraphrase.entry is not None
    assert paraphrase.entry.hit_count == 2


def test_dissimilar_query_misses(tmp_path):
    cache = SemanticCache(
        db_path=tmp_path / "test.db",
        embedder=FakeEmbedder(),
        similarity_threshold=0.90,
    )
    cache.set(prompt="What is semantic caching?", response="Cached answer.")

    miss = cache.get("How to bake sourdough bread")
    assert miss.hit is False
    assert miss.entry is None
    assert miss.similarity < 0.90


def test_ttl_expiration(tmp_path):
    now = [1000.0]
    cache = SemanticCache(
        db_path=tmp_path / "test.db",
        embedder=FakeEmbedder(),
        default_ttl_seconds=60,
        time_fn=lambda: now[0],
    )
    cache.set(prompt="What is semantic caching?", response="Cached answer.")

    assert cache.get("What is semantic caching?").hit is True

    now[0] += 61.0
    expired = cache.get("What is semantic caching?")
    assert expired.hit is False


def test_namespace_and_model_isolation(tmp_path):
    cache = SemanticCache(
        db_path=tmp_path / "test.db",
        embedder=FakeEmbedder(),
    )
    cache.set(prompt="What is semantic caching?", response="Prod answer", namespace="prod", model="gpt-4o")

    assert cache.get("What is semantic caching?", namespace="prod", model="gpt-4o").hit is True
    assert cache.get("What is semantic caching?", namespace="staging", model="gpt-4o").hit is False
    assert cache.get("What is semantic caching?", namespace="prod", model="gpt-4o-mini").hit is False


def test_bypass_rules(tmp_path):
    cache = SemanticCache(
        db_path=tmp_path / "test.db",
        embedder=FakeEmbedder(),
    )
    cache.set(prompt="What is semantic caching?", response="Cached answer.")

    r1 = cache.get("What is semantic caching?", bypass=True)
    assert r1.hit is False and r1.bypassed is True and r1.bypass_reason == "explicit_bypass"

    r2 = cache.get("What is semantic caching?", stream=True)
    assert r2.hit is False and r2.bypassed is True and r2.bypass_reason == "streaming_request"

    r3 = cache.get("What is semantic caching?", temperature=0.9)
    assert r3.hit is False and r3.bypassed is True and r3.bypass_reason == "high_temperature"


def test_lru_eviction(tmp_path):
    now = [100.0]
    cache = SemanticCache(
        db_path=tmp_path / "lru.db",
        embedder=FakeEmbedder(),
        max_entries=2,
        time_fn=lambda: now[0],
    )
    cache.set(prompt="What is semantic caching?", response="A1")
    now[0] += 1
    cache.set(prompt="How to bake sourdough bread", response="A2")
    now[0] += 1
    # Access first entry so it becomes most recently used
    assert cache.get("What is semantic caching?").hit is True
    now[0] += 1
    # Insert a 3rd entry -> should evict "How to bake sourdough bread"
    cache.set(prompt="Unrelated third prompt", response="A3")

    assert cache.stats()["entries"] == 2
    assert cache.get("What is semantic caching?").hit is True
    assert cache.get("How to bake sourdough bread").hit is False
