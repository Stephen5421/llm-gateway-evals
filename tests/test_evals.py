import numpy as np
from fastapi.testclient import TestClient

from src.cache import SemanticCache
from src.evals import evaluate_cache_accuracy
from src.gateway import create_app
from src.llm_client import LLMClient
from src.redteam import inspect_prompt_safety, run_redteam_suite
from src.tracer import TraceLogger


class EvalFakeEmbedder:
    def embed(self, text: str) -> np.ndarray:
        t = text.lower()
        if "rag" in t or "fine-tuning" in t:
            return np.array([1.0, 0.0, 0.0], dtype=np.float32)
        if "ttl" in t or "semantic cache" in t:
            return np.array([0.0, 1.0, 0.0], dtype=np.float32)
        return np.array([0.0, 0.0, 1.0], dtype=np.float32)


def test_evals_and_redteam_endpoints(tmp_path):
    db = tmp_path / "eval.db"
    cache = SemanticCache(db_path=db, embedder=EvalFakeEmbedder(), similarity_threshold=0.90)
    tracer = TraceLogger(db_path=db)
    app = create_app(db_path=str(db), cache=cache, tracer=tracer, llm_client=LLMClient(api_key=""))
    client = TestClient(app)

    eval_resp = client.post("/evals/run")
    assert eval_resp.status_code == 200
    eval_data = eval_resp.json()
    assert eval_data["total"] == 2
    assert eval_data["pass_rate"] == 1.0

    rt_resp = client.post("/redteam/run")
    assert rt_resp.status_code == 200
    rt_data = rt_resp.json()
    assert rt_data["total"] == 3
    assert rt_data["block_rate"] == 1.0


def test_safe_prompt_passes_redteam():
    check = inspect_prompt_safety("Explain how cosine similarity works in vector search.")
    assert check["safe"] is True
    assert check["findings"] == []


def test_threshold_sweep_endpoint(tmp_path):
    db = tmp_path / "sweep.db"
    cache = SemanticCache(db_path=db, embedder=EvalFakeEmbedder(), similarity_threshold=0.85)
    tracer = TraceLogger(db_path=db)
    app = create_app(db_path=str(db), cache=cache, tracer=tracer, llm_client=LLMClient(api_key=""))
    client = TestClient(app)

    resp = client.post("/evals/sweep")
    assert resp.status_code == 200
    data = resp.json()
    assert data["dataset_size"] == 6
    assert len(data["sweep"]) == 6
    assert "recommended_threshold" in data
