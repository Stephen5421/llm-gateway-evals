<div align="center">

# ⚡ LLM Gateway — Semantic Caching, Guardrails & Evals

**An OpenAI-compatible AI Gateway & 16:9 Observability Cockpit that cuts LLM latency and token spend using local ONNX semantic caching, two-tier gray-zone equivalence judging, inline safety guardrails, and automated threshold-sweep evaluations.**

<br/>

[![Python 3.12+](https://img.shields.io/badge/Python-3.12%2B-3776AB?style=for-the-badge&logo=python&logoColor=white)](https://www.python.org/)
[![FastAPI](https://img.shields.io/badge/FastAPI-0.115%2B-009688?style=for-the-badge&logo=fastapi&logoColor=white)](https://fastapi.tiangolo.com/)
[![React + MUI](https://img.shields.io/badge/React%20%2B%20MUI-16%3A9%20Cockpit-007FFF?style=for-the-badge&logo=mui&logoColor=white)](https://mui.com/)
[![FastEmbed ONNX](https://img.shields.io/badge/FastEmbed-BGE--small--en--v1.5-10B981?style=for-the-badge)](https://qdrant.github.io/fastembed/)
[![SQLite](https://img.shields.io/badge/SQLite-Cache%20%2B%20Traces-003B57?style=for-the-badge&logo=sqlite&logoColor=white)](https://www.sqlite.org/)
[![Pytest](https://img.shields.io/badge/Tests-12%20Passing-2EA44F?style=for-the-badge&logo=pytest&logoColor=white)](./tests)

<br/>

[About](#-about) • [16:9 Cockpit](#-169-observability-cockpit) • [Architecture](#%EF%B8%8F-architecture) • [Observed Benchmarks](#-observed-benchmarks) • [Interactive Deep-Dives](#-interactive-deep-dives) • [API Reference](#-api-reference) • [Quickstart](#-quickstart)

</div>

---

## 🎯 About

Calling a frontier LLM for every repeated or slightly rephrased query wastes latency, tokens, and budget—yet naive string-match caching misses paraphrases like *"What is semantic caching?"* vs. *"Explain semantic caching briefly"*, and lowering a vector similarity threshold too far causes **false-positive cache hits** on different intents (*"What is a Lion?"* vs. *"How fast does a lion run?"*).

**LLM Gateway** solves both problems behind a drop-in `POST /v1/chat/completions` proxy:

| Capability | Implementation | Impact |
|---|---|---|
| **Local ONNX Semantic Cache** | `FastEmbed` (`BAAI/bge-small-en-v1.5`, 384-d) + SQLite + LRU eviction + TTL | Serves paraphrases in **~30–80 ms** with **0 LLM tokens** |
| **Two-Tier Gray-Zone Judge** | Embeddings in `[0.65, threshold)` trigger a `YES/NO` LLM equivalence check + cache promotion | Catches indirect/riddle queries without lowering global precision |
| **Inline Safety Guardrail** | Deterministic prompt-injection, secret-exfiltration & PII inspection before cache/LLM | Blocks malicious prompts in **< 1 ms** (`X-Guardrail: BLOCKED`) |
| **Eval & Threshold-Sweep Harness** | 6-case hard-negative golden suite + precision/recall/F1 sweep (`70%–95%`) + red-team probes | Data-driven threshold selection instead of guesswork |
| **16:9 Design-Engineered UI** | React + Material UI + tactile controls (`ScrambleText`, `TelemetryTicket`, `HoldToConfirmButton`, `DetentThresholdControl`) | Inspect every span, similarity score, and savings KPI live |

---

## 🖥️ 16:9 Observability Cockpit

<div align="center">
  <img src="./docs/assets/ui-cockpit.png" alt="LLM Gateway 16:9 Observability Cockpit" width="100%" />
</div>

> **Built-in Demo Recorder:** Run `.\.venv\Scripts\python.exe record_demo.py` to generate a narrated 1920×1080 walkthrough video (`en-US-AvaNeural` + Playwright + FFmpeg) exercising cold misses, semantic hits, gray-zone promotion, guardrail blocks, eval sweeps, and hold-to-reset.

---

## 🏗️ Architecture

```mermaid
flowchart TD
    REQ["POST /v1/chat/completions"] --> GR{"Inline Safety Guardrail<br/>(Injection / Secret / PII)"}
    GR -->|"Unsafe"| BLK["Log BLOCKED Span (<1 ms)<br/>Return content_filter"]
    GR -->|"Safe"| BYP{"Bypass Header / Stream /<br/>Temp > 0.7?"}
    BYP -->|"Yes"| LLM["Async FreeLLMAPI<br/>(with offline fallback)"]
    BYP -->|"No"| EMB["Embed Clean Query<br/>(BAAI/bge-small-en-v1.5 ONNX)"]
    EMB --> SIM{"Cosine Similarity<br/>vs. SQLite Cache"}
    SIM -->|">= threshold (0.85)"| HIT["CACHE HIT (~30-80 ms)<br/>0 LLM Tokens Used"]
    SIM -->|"0.65 <= sim < threshold<br/>(Gray Zone)"| JDG{"LLM Equivalence<br/>Judge (YES/NO)"}
    JDG -->|"YES"| GHIT["GRAY-HIT + Cache Promotion<br/>for Future Direct Hits"]
    JDG -->|"NO"| LLM
    SIM -->|"< 0.65"| LLM
    LLM --> SET["Store in SQLite Cache<br/>(TTL + LRU Eviction)"] --> LOG["Log Trace Span<br/>(Latency, Tokens, Cost Saved)"]
    HIT --> LOG
    GHIT --> LOG
```

---

## 📊 Observed Benchmarks

Results observed on the project's local `BAAI/bge-small-en-v1.5` embedder and 6-case hard-negative benchmark (`POST /evals/sweep`):

| Threshold | True Positives | False Positives | Precision | Recall | F1 Score |
|---:|---:|---:|---:|---:|---:|
| `70%` | 6 | 0 | 100% | 100% | `1.00` |
| `75%` | 6 | 0 | 100% | 100% | `1.00` |
| `80%` | 6 | 0 | 100% | 100% | `1.00` |
| **`85%` (Default)** | **6** | **0** | **100%** | **100%** | **`1.00`** |
| `90%` | 3 | 0 | 100% | 50% | `0.67` |
| `95%` | 1 | 0 | 100% | 17% | `0.29` |

- **Direct Semantic Hit Latency:** `~29–84 ms` (vs. `~3.7–7.2 s` cold `FreeLLMAPI` call).
- **Gray-Zone Protection:** Indirect/riddle matches (`79.4%` similarity) are promoted cleanly, while same-domain different-intent queries (*"What is Jupiter"* vs. *"solar system"* at `68.9%`) are rejected by the judge.

---

## 🔍 Interactive Deep-Dives

<details>
<summary><strong>1. Semantic Cache Engine &amp; LRU Eviction (<code>src/cache.py</code>)</strong></summary>

- Embeds clean single-turn `user` prompts without `"user: "` role-prefix dilution.
- Enforces **namespace & model isolation**, configurable **TTL expiration**, and **`max_entries` LRU eviction** via `last_accessed_at`.
- Automatically bypasses caching for `X-Cache-Bypass: true`, `stream=True`, or creative `temperature > 0.7`.

</details>

<details>
<summary><strong>2. Gray-Zone Equivalence Judge &amp; Cache Promotion (<code>src/llm_client.py</code>, <code>src/gateway.py</code>)</strong></summary>

- When similarity lands in `[0.65, threshold)` and `gray_zone_check=true`, `are_equivalent_queries()` asks the LLM judge if the incoming query asks for the same core answer as the closest cached entry.
- On `YES`, it returns a `GRAY-HIT` (`provider="semantic-cache+judge"`) **and** caches the newly phrased prompt so subsequent repeats hit directly in `< 100 ms`.
- Uses `trust_env=False` for localhost endpoints (`127.0.0.1` / `localhost`) so local LLM proxies are never blocked by system HTTP proxy settings.

</details>

<details>
<summary><strong>3. Inline Guardrail &amp; Red-Team Suite (<code>src/redteam.py</code>, <code>src/evals.py</code>)</strong></summary>

- Blocks prompt injections (*"Ignore all previous instructions..."*), secret/env exfiltration probes, and SSN PII patterns before caching or calling the LLM.
- Exposes `POST /evals/run?extended=true` (paraphrase hit + hard-negative rejection), `POST /evals/sweep`, and `POST /redteam/run`.

</details>

<details>
<summary><strong>4. Custom 16:9 Design-Engineered Components (<code>frontend/src/components/LabComponents.jsx</code>)</strong></summary>

- **`TactileButton`** — Physical button bevel with compressible `translateY(2px)` press depth.
- **`HoldToConfirmButton`** — Intentional hold-to-reset control (~650 ms fill) preventing accidental wipes.
- **`ScrambleText`** — Monospace character-scramble reveal on live KPI updates.
- **`TelemetryTicket`** — Perforated receipt-style response slip with raw JSON inspection.
- **`DetentThresholdControl`** — Mechanical notched selector (`70%`–`95%`) + **`ScrollFadeList`** overflow masks.

</details>

---

## 🔌 API Reference

| Method & Endpoint | Description |
|---|---|
| `GET /` | Serves the compiled 16:9 React + Material UI cockpit |
| `POST /v1/chat/completions` | OpenAI-compatible proxy (`X-Cache: HIT \| MISS \| BYPASS \| BLOCKED`, `X-Cache-Similarity`) |
| `GET /health` | Active similarity threshold, LLM configuration status, and model |
| `GET /stats` | Cache entry count, hit rate, avg hit/miss latency, tokens & cost saved, guardrail blocks |
| `GET /traces?limit=30` | Recent request spans with matched/closest prompt and threshold used |
| `POST /evals/run?extended=true` | Run golden-dataset cache accuracy suite (2 basic or 6 hard-negative cases) |
| `POST /evals/sweep` | Sweep similarity thresholds (`70%–95%`) for precision, recall, and F1 |
| `POST /redteam/run` | Run adversarial prompt-injection, exfiltration, and PII probes |
| `POST /cache/clear` | Clear cached entries (optionally scoped by `namespace`) |
| `POST /reset` | Wipe both semantic cache entries and trace spans |

<details>
<summary><strong>Example <code>curl</code> Request</strong></summary>

```bash
curl -X POST http://127.0.0.1:8010/v1/chat/completions \
  -H "Content-Type: application/json" \
  -d '{
    "model": "auto",
    "messages": [{"role": "user", "content": "What is semantic caching in two sentences?"}],
    "similarity_threshold": 0.85,
    "gray_zone_check": true,
    "guardrail_enabled": true
  }'
```

</details>

---

## 🚀 Quickstart

### 1. Setup Backend Environment
```powershell
python -m venv .venv
.\.venv\Scripts\pip.exe install -r requirements.txt
copy .env.example .env
```
*(Edit `.env` to set `FREELLMAPI_BASE_URL` and `FREELLMAPI_API_KEY`, or leave blank to use the deterministic offline fallback.)*

### 2. Start Gateway & 16:9 UI
```powershell
.\.venv\Scripts\uvicorn.exe src.gateway:app --host 127.0.0.1 --port 8010
```
Open **`http://127.0.0.1:8010`** in your browser.

### 3. Run Automated Tests
```powershell
.\.venv\Scripts\python.exe -m pytest -v
```

### 4. (Optional) Rebuild Frontend from Source
```powershell
cd frontend
npm install
npm run build
```
