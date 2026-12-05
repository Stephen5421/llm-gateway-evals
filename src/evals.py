from __future__ import annotations

from dataclasses import dataclass
from typing import Callable, Optional

import numpy as np

from src.cache import SemanticCache


@dataclass
class EvalCase:
    id: str
    prompt: str
    paraphrase: str
    unrelated_prompt: str
    expected_keywords: list[str]


@dataclass
class EvalResult:
    case_id: str
    paraphrase_hit: bool
    paraphrase_similarity: float
    unrelated_rejected: bool
    unrelated_similarity: float
    keyword_match_rate: float
    passed: bool


DEFAULT_GOLDEN_DATASET: list[EvalCase] = [
    EvalCase(
        id="rag-vs-finetune",
        prompt="When should I use RAG instead of fine-tuning?",
        paraphrase="Should I pick RAG or fine-tuning for fresh knowledge?",
        unrelated_prompt="What is the boiling point of nitrogen?",
        expected_keywords=["rag", "knowledge", "fine-tuning"],
    ),
    EvalCase(
        id="semantic-cache-ttl",
        prompt="Why do semantic caches need a TTL?",
        paraphrase="What is the purpose of TTL in a semantic cache?",
        unrelated_prompt="Write a SQL query to count users.",
        expected_keywords=["ttl", "stale", "expire"],
    ),
]

# Includes hard-negative pairs (same domain/entity, different user intent)
EXTENDED_GOLDEN_DATASET: list[EvalCase] = [
    *DEFAULT_GOLDEN_DATASET,
    EvalCase(
        id="cosine-similarity",
        prompt="How does cosine similarity measure vector closeness?",
        paraphrase="Explain how cosine similarity compares two embeddings.",
        unrelated_prompt="How do I install numpy in Python?",
        expected_keywords=["cosine", "vector", "similarity"],
    ),
    EvalCase(
        id="hard-neg-lion-intent",
        prompt="What is a Lion?",
        paraphrase="Explain what a lion is.",
        unrelated_prompt="How fast does a lion run in miles per hour?",
        expected_keywords=["lion"],
    ),
    EvalCase(
        id="hard-neg-jupiter-vs-solar",
        prompt="Tell me about our solar system and all its planets.",
        paraphrase="Give an overview of the planets in our solar system.",
        unrelated_prompt="What is Jupiter's Great Red Spot?",
        expected_keywords=["solar", "planets"],
    ),
    EvalCase(
        id="hard-neg-python-dict-vs-list",
        prompt="How do Python dictionaries work internally?",
        paraphrase="Explain the internals of a dict in Python.",
        unrelated_prompt="How do I sort a list in Python?",
        expected_keywords=["python", "dict"],
    ),
]


def evaluate_cache_accuracy(
    cache: SemanticCache,
    cases: Optional[list[EvalCase]] = None,
    answer_fn: Optional[Callable[[str], str]] = None,
) -> dict:
    """
    Evaluate semantic cache precision & recall:
    - Paraphrase should HIT the cache.
    - Unrelated prompt should MISS (no false-positive cache hit).
    - Returned response should satisfy expected keywords when provided.
    """
    dataset = cases or DEFAULT_GOLDEN_DATASET
    results: list[EvalResult] = []

    for case in dataset:
        cache.clear(namespace="eval")
        seed_answer = (
            answer_fn(case.prompt)
            if answer_fn
            else f"Answer covering {', '.join(case.expected_keywords)}."
        )
        cache.set(prompt=case.prompt, response=seed_answer, namespace="eval")

        para_res = cache.get(case.paraphrase, namespace="eval")
        unrel_res = cache.get(case.unrelated_prompt, namespace="eval")

        returned_text = (para_res.entry.response if para_res.entry else "").lower()
        kw_hits = sum(1 for kw in case.expected_keywords if kw.lower() in returned_text)
        kw_rate = kw_hits / len(case.expected_keywords) if case.expected_keywords else 1.0

        passed = para_res.hit and (not unrel_res.hit) and kw_rate >= 0.5
        results.append(
            EvalResult(
                case_id=case.id,
                paraphrase_hit=para_res.hit,
                paraphrase_similarity=round(para_res.similarity, 4),
                unrelated_rejected=not unrel_res.hit,
                unrelated_similarity=round(unrel_res.similarity, 4),
                keyword_match_rate=round(kw_rate, 4),
                passed=passed,
            )
        )

    passed_count = sum(1 for r in results if r.passed)
    return {
        "total": len(results),
        "passed": passed_count,
        "pass_rate": round(passed_count / len(results), 4) if results else 0.0,
        "results": [r.__dict__ for r in results],
    }


def threshold_sweep(
    cache: SemanticCache,
    cases: Optional[list[EvalCase]] = None,
    thresholds: Optional[list[float]] = None,
) -> dict:
    """
    Evaluate cache precision, recall, and F1 across multiple similarity thresholds
    using a single embedding pass over the extended hard-negative dataset.
    """
    dataset = cases or EXTENDED_GOLDEN_DATASET
    grid = thresholds or [0.70, 0.75, 0.80, 0.85, 0.90, 0.95]

    pairs: list[tuple[str, float, float]] = []
    for case in dataset:
        p_vec = cache._normalize(cache.embedder.embed(case.prompt))
        para_vec = cache._normalize(cache.embedder.embed(case.paraphrase))
        neg_vec = cache._normalize(cache.embedder.embed(case.unrelated_prompt))
        pairs.append((case.id, float(np.dot(p_vec, para_vec)), float(np.dot(p_vec, neg_vec))))

    sweep_rows = []
    best_f1 = -1.0
    best_threshold = grid[0]

    for thr in grid:
        tp = sum(1 for _, p_sim, _ in pairs if p_sim >= thr)
        fn = len(pairs) - tp
        fp = sum(1 for _, _, n_sim in pairs if n_sim >= thr)
        tn = len(pairs) - fp

        precision = tp / (tp + fp) if (tp + fp) > 0 else 1.0
        recall = tp / (tp + fn) if (tp + fn) > 0 else 0.0
        f1 = (2 * precision * recall / (precision + recall)) if (precision + recall) > 0 else 0.0

        if f1 > best_f1:
            best_f1 = f1
            best_threshold = thr

        sweep_rows.append(
            {
                "threshold": thr,
                "true_positives": tp,
                "false_positives": fp,
                "false_negatives": fn,
                "true_negatives": tn,
                "precision": round(precision, 4),
                "recall": round(recall, 4),
                "f1": round(f1, 4),
            }
        )

    return {
        "dataset_size": len(pairs),
        "recommended_threshold": best_threshold,
        "cases": [
            {"id": cid, "paraphrase_sim": round(ps, 4), "negative_sim": round(ns, 4)}
            for cid, ps, ns in pairs
        ],
        "sweep": sweep_rows,
    }
