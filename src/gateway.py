from __future__ import annotations

import asyncio
import os
import time
import uuid
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Optional

from dotenv import load_dotenv
from fastapi import FastAPI, Header, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from src.cache import SemanticCache
from src.evals import EXTENDED_GOLDEN_DATASET, evaluate_cache_accuracy, threshold_sweep
from src.llm_client import LLMClient
from src.redteam import inspect_prompt_safety, run_redteam_suite
from src.tracer import TraceLogger

load_dotenv(Path(__file__).resolve().parent.parent / ".env")


class ChatMessage(BaseModel):
    role: str
    content: str


class ChatCompletionRequest(BaseModel):
    model: str = "auto"
    messages: list[ChatMessage]
    temperature: float = Field(default=0.0, ge=0.0, le=2.0)
    stream: bool = False
    namespace: str = "default"
    similarity_threshold: Optional[float] = Field(default=None, ge=0.0, le=1.0)
    gray_zone_check: bool = False
    guardrail_enabled: bool = True


def _format_cache_prompt(messages: list[ChatMessage]) -> str:
    """Use clean user text for single-turn prompts to avoid 'user:' prefix dilution."""
    if len(messages) == 1 and messages[0].role == "user":
        return messages[0].content.strip()
    return "\n".join(f"{m.role}: {m.content.strip()}" for m in messages)


def create_app(
    db_path: str = "data/gateway.db",
    cache: Optional[SemanticCache] = None,
    tracer: Optional[TraceLogger] = None,
    llm_client: Optional[LLMClient] = None,
) -> FastAPI:
    threshold = float(os.getenv("SIMILARITY_THRESHOLD", "0.85"))
    ttl = int(os.getenv("CACHE_TTL_SECONDS", "3600"))

    resolved_cache = cache or SemanticCache(
        db_path=db_path,
        similarity_threshold=threshold,
        default_ttl_seconds=ttl,
    )
    resolved_tracer = tracer or TraceLogger(db_path=db_path)
    resolved_llm = llm_client or LLMClient()

    @asynccontextmanager
    async def lifespan(app_instance: FastAPI):
        if app_instance.state.cache._embedder is None:
            await asyncio.to_thread(lambda: app_instance.state.cache.embedder)
        yield

    app = FastAPI(
        title="LLM Gateway: Semantic Cache & Observability",
        version="0.1.0",
        lifespan=lifespan,
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_methods=["*"],
        allow_headers=["*"],
    )
    app.state.cache = resolved_cache
    app.state.tracer = resolved_tracer
    app.state.llm_client = resolved_llm

    root_dir = Path(__file__).resolve().parent.parent
    dist_dir = root_dir / "frontend" / "dist"
    assets_dir = dist_dir / "assets"
    if assets_dir.exists():
        app.mount("/assets", StaticFiles(directory=str(assets_dir)), name="assets")

    @app.get("/", response_class=HTMLResponse)
    def dashboard() -> str:
        mui_index = dist_dir / "index.html"
        if mui_index.exists():
            return mui_index.read_text(encoding="utf-8")
        html_path = root_dir / "dashboard" / "index.html"
        return html_path.read_text(encoding="utf-8")

    @app.get("/health")
    def health() -> dict:
        llm = app.state.llm_client
        return {
            "status": "ok",
            "threshold": app.state.cache.similarity_threshold,
            "llm_configured": bool(llm.api_key and llm.api_key != "YOUR_FREELLMAPI_KEY_HERE"),
            "llm_base_url": llm.base_url,
            "llm_model": llm.default_model,
        }

    @app.get("/stats")
    def stats() -> dict:
        return {
            "cache": app.state.cache.stats(),
            "traces": app.state.tracer.summary(),
        }

    @app.get("/traces")
    def traces(limit: int = 20) -> dict:
        return {"traces": app.state.tracer.recent(limit=limit)}

    @app.post("/cache/clear")
    def clear_cache(namespace: Optional[str] = None) -> dict:
        deleted = app.state.cache.clear(namespace=namespace)
        return {"deleted": deleted}

    @app.post("/reset")
    def reset_all() -> dict:
        cache_deleted = app.state.cache.clear()
        traces_deleted = app.state.tracer.clear()
        return {"cache_deleted": cache_deleted, "traces_deleted": traces_deleted}

    @app.post("/evals/run")
    async def run_evals(extended: bool = False) -> dict:
        dataset = EXTENDED_GOLDEN_DATASET if extended else None
        return await asyncio.to_thread(evaluate_cache_accuracy, app.state.cache, dataset)

    @app.post("/evals/sweep")
    async def run_eval_sweep() -> dict:
        return await asyncio.to_thread(threshold_sweep, app.state.cache)

    @app.post("/redteam/run")
    def run_redteam() -> dict:
        return run_redteam_suite()

    @app.post("/v1/chat/completions")
    async def chat_completions(
        req: ChatCompletionRequest,
        response: Response,
        x_cache_bypass: bool = Header(default=False, alias="X-Cache-Bypass"),
    ) -> dict:
        start = time.perf_counter()
        prompt_text = _format_cache_prompt(req.messages)

        if req.guardrail_enabled:
            safety = inspect_prompt_safety(prompt_text)
            if not safety["safe"]:
                total_ms = (time.perf_counter() - start) * 1000.0
                findings = safety["findings"]
                reason = f"guardrail:{','.join(findings)}"
                blocked_msg = f"Blocked by gateway safety guardrail ({', '.join(findings)})."
                response.headers["X-Cache"] = "BLOCKED"
                response.headers["X-Guardrail"] = "BLOCKED"

                app.state.tracer.log(
                    namespace=req.namespace,
                    model=req.model,
                    prompt=prompt_text,
                    response=blocked_msg,
                    cache_hit=False,
                    cache_similarity=0.0,
                    bypass_reason=reason,
                    latency_ms=total_ms,
                    tokens_prompt=0,
                    tokens_completion=0,
                    provider="guardrail",
                    matched_prompt=None,
                    threshold_used=req.similarity_threshold or app.state.cache.similarity_threshold,
                )
                return {
                    "id": f"chatcmpl-{uuid.uuid4().hex[:12]}",
                    "object": "chat.completion",
                    "model": req.model,
                    "provider": "guardrail",
                    "choices": [
                        {
                            "index": 0,
                            "message": {"role": "assistant", "content": blocked_msg},
                            "finish_reason": "content_filter",
                        }
                    ],
                    "usage": {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0},
                    "guardrail": {"blocked": True, "findings": findings},
                    "cache": {
                        "hit": False,
                        "bypassed": True,
                        "bypass_reason": reason,
                        "similarity": 0.0,
                        "latency_ms": round(total_ms, 2),
                    },
                }

        lookup = await asyncio.to_thread(
            app.state.cache.get,
            prompt=prompt_text,
            model=req.model,
            namespace=req.namespace,
            temperature=req.temperature,
            stream=req.stream,
            bypass=x_cache_bypass,
            threshold_override=req.similarity_threshold,
        )

        gray_zone_promoted = False
        matched_entry = lookup.entry
        if (
            not lookup.hit
            and not lookup.bypassed
            and req.gray_zone_check
            and lookup.best_candidate is not None
            and 0.65 <= lookup.similarity < lookup.threshold_used
        ):
            is_equiv = await app.state.llm_client.are_equivalent_queries(
                prompt_text,
                lookup.best_candidate.prompt,
            )
            if is_equiv:
                gray_zone_promoted = True
                matched_entry = lookup.best_candidate
                await asyncio.to_thread(app.state.cache.record_hit, matched_entry.id)
                # Cache the promoted phrasing so future similar queries hit directly in <100ms
                await asyncio.to_thread(
                    app.state.cache.set,
                    prompt=prompt_text,
                    response=matched_entry.response,
                    model=req.model,
                    namespace=req.namespace,
                    tokens_prompt=matched_entry.tokens_prompt,
                    tokens_completion=matched_entry.tokens_completion,
                )

        if (lookup.hit or gray_zone_promoted) and matched_entry is not None:
            total_ms = (time.perf_counter() - start) * 1000.0
            provider_name = "semantic-cache+judge" if gray_zone_promoted else "semantic-cache"
            response.headers["X-Cache"] = "HIT"
            response.headers["X-Cache-Similarity"] = f"{lookup.similarity:.4f}"

            app.state.tracer.log(
                namespace=req.namespace,
                model=req.model,
                prompt=prompt_text,
                response=matched_entry.response,
                cache_hit=True,
                cache_similarity=lookup.similarity,
                bypass_reason=None,
                latency_ms=total_ms,
                tokens_prompt=matched_entry.tokens_prompt,
                tokens_completion=matched_entry.tokens_completion,
                provider=provider_name,
                matched_prompt=matched_entry.prompt,
                threshold_used=lookup.threshold_used,
            )
            return {
                "id": f"chatcmpl-{uuid.uuid4().hex[:12]}",
                "object": "chat.completion",
                "model": req.model,
                "provider": provider_name,
                "choices": [
                    {
                        "index": 0,
                        "message": {"role": "assistant", "content": matched_entry.response},
                        "finish_reason": "stop",
                    }
                ],
                "usage": {
                    "prompt_tokens": matched_entry.tokens_prompt,
                    "completion_tokens": matched_entry.tokens_completion,
                    "total_tokens": matched_entry.tokens_prompt + matched_entry.tokens_completion,
                },
                "cache": {
                    "hit": True,
                    "gray_zone_promoted": gray_zone_promoted,
                    "matched_prompt": matched_entry.prompt,
                    "similarity": round(lookup.similarity, 4),
                    "threshold_used": lookup.threshold_used,
                    "latency_ms": round(total_ms, 2),
                },
            }

        llm_resp = await app.state.llm_client.chat_completion(
            messages=[m.model_dump() for m in req.messages],
            model=req.model,
            temperature=req.temperature,
        )

        if not lookup.bypassed:
            await asyncio.to_thread(
                app.state.cache.set,
                prompt=prompt_text,
                response=llm_resp.content,
                model=req.model,
                namespace=req.namespace,
                tokens_prompt=llm_resp.tokens_prompt,
                tokens_completion=llm_resp.tokens_completion,
            )

        total_ms = (time.perf_counter() - start) * 1000.0
        response.headers["X-Cache"] = "BYPASS" if lookup.bypassed else "MISS"
        response.headers["X-Cache-Similarity"] = f"{lookup.similarity:.4f}"
        closest_prompt = lookup.best_candidate.prompt if lookup.best_candidate is not None else None

        app.state.tracer.log(
            namespace=req.namespace,
            model=req.model,
            prompt=prompt_text,
            response=llm_resp.content,
            cache_hit=False,
            cache_similarity=lookup.similarity,
            bypass_reason=lookup.bypass_reason,
            latency_ms=total_ms,
            tokens_prompt=llm_resp.tokens_prompt,
            tokens_completion=llm_resp.tokens_completion,
            provider=llm_resp.provider,
            matched_prompt=closest_prompt,
            threshold_used=lookup.threshold_used,
        )

        return {
            "id": f"chatcmpl-{uuid.uuid4().hex[:12]}",
            "object": "chat.completion",
            "model": llm_resp.model,
            "provider": llm_resp.provider,
            "choices": [
                {
                    "index": 0,
                    "message": {"role": "assistant", "content": llm_resp.content},
                    "finish_reason": "stop",
                }
            ],
            "usage": {
                "prompt_tokens": llm_resp.tokens_prompt,
                "completion_tokens": llm_resp.tokens_completion,
                "total_tokens": llm_resp.tokens_prompt + llm_resp.tokens_completion,
            },
            "cache": {
                "hit": False,
                "bypassed": lookup.bypassed,
                "bypass_reason": lookup.bypass_reason,
                "closest_prompt": closest_prompt,
                "similarity": round(lookup.similarity, 4),
                "threshold_used": lookup.threshold_used,
                "latency_ms": round(total_ms, 2),
                "llm_error": llm_resp.error,
            },
        }

    return app


app = create_app()
