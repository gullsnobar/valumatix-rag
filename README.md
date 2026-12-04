# PolicyDesk RAG

Question answering over company policy documents, where every answer cites the passage or web page it came from.

[![CI](https://github.com/gullsnobar/valumatix-rag/actions/workflows/ci.yml/badge.svg)](https://github.com/gullsnobar/valumatix-rag/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)
![Python 3.12](https://img.shields.io/badge/python-3.12-blue.svg)
![React](https://img.shields.io/badge/react-19-blue.svg)

**Live demo:** [valumatix-rag-699b.vercel.app](https://valumatix-rag-699b.vercel.app/) · **Video walkthrough:** [watch on Google Drive](https://drive.google.com/file/d/1ULOCN80I75eCvyrgNto8-ptqDv-Slhlc/view?usp=sharing)

## Highlights

- **Retrieval:** Recall@4 of 0.9091 and MRR of 0.9005 on 33 answerable golden questions (fixed chunks with hybrid search, `bge-m3`). [Configuration comparison](EVAL.md#configuration-comparison)
- **Correctness:** 87.9% (29/33) after the citation and prompt iteration, up from a 54.5% (18/33) baseline. [Before and after](EVAL.md#iteration-before-and-after)
- **No hallucinations:** 0 on the 7 unanswerable questions, and 100% faithfulness (32/32) for the answers given. [Results](EVAL.md#results)
- **Refusals:** 100% refusal accuracy (7/7). Questions the documents cannot support get a stated reason instead of a guess.

## Overview

PolicyDesk RAG is a retrieval-augmented generation (RAG) service for the fictional Tarnwick Consulting.  
Upload policy documents and ask questions in English or Urdu.  
When the documents do not cover a question, the AI model can decide to search the web and answer from the results, labelled as a web answer.  
Open a citation to read the original passage or web page, or see a refusal when the available evidence cannot support an answer.

## Features

- Upload, list, inspect, and delete PDF, DOCX, PPTX, Markdown, and plain-text documents. Ingestion preserves source locations and extracts tables as Markdown where supported.
- Retrieve passages with pgvector cosine search and optional PostgreSQL keyword search. Answers include validated source IDs, ranked passages, scores, timings, and token counts. Streaming reports live stages and releases answer text after validation.
- Agentic web search (Tavily, LLM tool calling). The model reads the retrieved passages and decides, through a `web_search` tool call, whether to search the public web. No similarity threshold or keyword rule makes that choice. Web results are sanitised, checked for instructions aimed at the AI, cited separately as `[W1]`, and shown with their links under each answer.
- Create an account with JWT authentication. Document access, retrieval, deletion, and metrics are scoped to the signed-in owner.
- Ask in Urdu. The prompt requests the question's language and the golden set reports Urdu results separately.
- Use the React frontend to queue uploads, inspect citation passages, search the document list, and check workspace health and Insights. Insights uses `ask_logs` through `/metrics` and `/metrics/recent`.
- Detect tiny or white Word text and surface a warning. Extracted text is treated as untrusted data. Upload checks reject unsupported types, mismatched binary signatures, corrupt files, and textless scans.
- Send questions from an empty library to the model too, which can search the web. Exact duplicates get `409`, and competing versions get version and date context. The LLM client can fall back to local Ollama. A database constraint prevents duplicate records during concurrent uploads.

### Agentic web search

The LLM decides through tool calling whether the retrieved documents are enough or it must search the web with Tavily. Web sources are cited separately as `[W#]` and shown in the UI with their links.

On a 12-question routing set asked 3 times each, the search decision was correct in **36/36** runs and every question got the same decision in all repeats (**12/12**). None of the **10** original document questions triggered a search (**0/10** over-search). Searching added **+4.5 s** to the median latency (5.8 s against 1.3 s without search). [Evaluation details](EVAL.md#agentic-web-search-assignment-07)

## Tech stack

| Layer | Technology |
| --- | --- |
| API and data contracts | Python 3.12, FastAPI, Uvicorn, Pydantic and pydantic-settings |
| Question workflow and model clients | LangGraph, HTTPX, Tenacity, Groq `openai/gpt-oss-20b` with tool calling, Ollama `qwen2.5:3b` fallback |
| Web search | Tavily search API, called over HTTPX as the model's `web_search` tool |
| Embeddings | Ollama `bge-m3`, 1,024 dimensions |
| Storage and retrieval | PostgreSQL 16, pgvector, SQLAlchemy async, asyncpg, PostgreSQL full-text search |
| Extraction | PyMuPDF, pymupdf4llm, python-docx, python-pptx, Python text decoding |
| Auth and limits | PyJWT, bcrypt, SlowAPI |
| Web client | React, Vite, TypeScript, Tailwind CSS, TanStack Query, Motion, Inter |
| Verification | pytest, Jupyter, repository evaluation runner and Groq `qwen/qwen3.8-27b` judge |

## Architecture

```mermaid
flowchart LR
    browser["Browser"] --> web["React web client"]
    web -->|"JWT + HTTP / SSE"| api["FastAPI"]
    api -->|"Uploads"| ingest["Extract, chunk, embed"]
    ingest -->|"Embed chunks"| embed["Ollama · bge-m3"]
    ingest -->|"Write document and chunks"| db["PostgreSQL · pgvector + full-text index"]
    api -->|"Questions"| workflow["LangGraph"]
    api -->|"Accounts, documents, metrics"| db
    workflow -->|"Embed question"| embed
    workflow -->|"Retrieve owned passages"| db
    workflow -->|"Guard and generate"| groq["Groq · Prompt Guard + gpt-oss-20b"]
    workflow -.->|"Generation fallback"| ollama["Ollama · qwen2.5:3b"]
    workflow -.->|"web_search tool call, when the model decides"| tavily["Tavily search API"]
```

See [DESIGN.md](DESIGN.md) for the upload and question flows and the reasons behind the defaults.

## Prerequisites

- Windows with PowerShell, Git for cloning, and Python 3.12.
- Node.js 20.19+, 22.13+, or 24+ with npm.
- Docker Desktop with Docker Compose running.
- Ollama running locally. Download the embedding and fallback models with the commands below.
- A free Groq API key for the default guard, generator, and evaluation judge.

```powershell
ollama pull bge-m3
ollama pull qwen2.5:3b
```

## Setup

1. Clone the repository and start in its root.

   ```powershell
   git clone https://github.com/gullsnobar/valumatix-rag.git
   Set-Location valumatix-rag
   Copy-Item .env.example .env
   ```

2. Put your Groq key in `GROQ_API_KEY` in `.env`. Generate a private JWT key and put the output in `JWT_SECRET`. Set a local PostgreSQL password and match it in `DATABASE_URL`.

   ```powershell
   python -c "import secrets; print(secrets.token_urlsafe(48))"
   ```

3. Start PostgreSQL, create the Python environment, and install the pinned dependencies.

   ```powershell
   docker compose up -d
   py -3.12 -m venv .venv
   .\.venv\Scripts\Activate.ps1
   python -m pip install -r requirements-dev.txt
   ```

   `requirements.txt` lists only the runtime packages that Vercel installs. Vercel serves the app without uvicorn, so `requirements-dev.txt` adds uvicorn, pytest, and Jupyter on top of it.

4. Install the frontend dependencies.

   ```powershell
   Set-Location frontend
   npm install
   Set-Location ..
   ```

## Configuration

Backend settings load from the repository-root `.env` or the process environment. The example contains placeholders. Keep values marked **Secret** in the private configuration. Development reads `VITE_API_URL` from `frontend/.env.development`; override it in `frontend/.env.development.local`. The defaults keep the local Docker and Ollama setup; [DEPLOYMENT.md](DEPLOYMENT.md) lists the production values.

| Environment variable | Default or requirement | Meaning |
| --- | --- | --- |
| `POSTGRES_USER` | Optional, example `rag` | Docker database user, read by `docker compose` |
| `POSTGRES_PASSWORD` | Optional, **Secret** | Docker database password, read by `docker compose` |
| `POSTGRES_DB` | Optional, example `rag` | Docker database name, read by `docker compose` |
| `DATABASE_URL` | Required, **Secret** | Database URL. The local example uses `postgresql+asyncpg` and host port `5433`. Neon's `postgresql://…?sslmode=require&channel_binding=require` form is converted for asyncpg |
| `SERVERLESS` | `false` | Opens a database connection per request (`NullPool`) for serverless hosts |
| `EMBED_PROVIDER` | `ollama` | Embedding provider, `ollama` or `jina` |
| `OLLAMA_BASE_URL` | `http://localhost:11434` | Local embedding and fallback chat origin |
| `EMBED_MODEL` | `bge-m3` | Ollama embedding model |
| `JINA_API_KEY` | Required for `jina`, **Secret** | Jina AI embedding credential |
| `JINA_MODEL` | `jina-embeddings-v3` | Jina embedding model |
| `JINA_BASE_URL` | `https://api.jina.ai/v1` | Jina API base |
| `EMBED_DIMENSIONS` | `1024` | Expected vector length and stored column dimension |
| `EMBEDDING_BATCH_SIZE` | `16` | Texts per Ollama embedding request. Jina requests use 32 |
| `FALLBACK_PROVIDER` | `ollama` | Generation fallback after Groq fails: `ollama`, `groq` (secondary Groq model), or `none` |
| `FALLBACK_LLM_MODEL` | `qwen2.5:3b` | Ollama fallback chat model |
| `GROQ_FALLBACK_MODEL` | `qwen/qwen3.8-27b` | Secondary Groq model for `FALLBACK_PROVIDER=groq`, reported as `groq-fallback` |
| `GROQ_BASE_URL` | `https://api.groq.com/openai/v1` | Groq OpenAI-compatible API base |
| `GROQ_API_KEY` | Required, **Secret** | Groq credential for generation, Prompt Guard, and judging |
| `LLM_MODEL` | `openai/gpt-oss-20b` | Primary generation model |
| `JUDGE_MODEL` | `qwen/qwen3.8-27b` | Evaluation judge |
| `GUARD_MODEL` | `meta-llama/llama-prompt-guard-2-86m` | Optional model-based injection check |
| `LLM_MAX_TOKENS` | `400` | Answer generation output cap |
| `LLM_TEMPERATURE` | `0.1` | Answer generation sampling temperature |
| `JWT_SECRET` | Required, **Secret** | Private JWT signing key of at least 32 characters. The service refuses to start with a shorter key or the example key |
| `JWT_ALGORITHM` | `HS256` | Supported signing algorithm |
| `JWT_EXPIRE_MINUTES` | `240` | Access token lifetime in minutes |
| `CHUNK_STRATEGY` | `structure` | Upload splitting mode, `structure` or `fixed` |
| `CHUNK_SIZE_WORDS` | `120` | Fixed window size and structure target |
| `CHUNK_OVERLAP_WORDS` | `25` | Fixed window overlap |
| `CHUNK_MAX_WORDS` | `200` | Structure split and merge cap, with an exception for an intact oversized table row |
| `TOP_K` | `4` | Default number of passages returned per question |
| `RETRIEVAL_MODE` | `hybrid` | Dense-only or dense plus keyword search |
| `CANDIDATE_K` | `20` | Candidate limit per search before truncation or fusion |
| `RRF_K` | `60` | Reciprocal rank fusion constant |
| `MIN_SIMILARITY` | `0.45` | Informational only: answers whose best passage scores below it show a "Low match" label. It never refuses or routes a question. Production with Jina uses `0.314` |
| `WEB_SEARCH_ENABLED` | `true` | Offer the `web_search` tool to the model |
| `TAVILY_API_KEY` | Optional, **Secret** | Tavily credential. Without it the tool is not offered and `/health` reports `web_search: missing_key` |
| `TAVILY_BASE_URL` | `https://api.tavily.com` | Tavily API base |
| `TAVILY_MAX_RESULTS` | `5` | Results requested per search |
| `TAVILY_SEARCH_DEPTH` | `basic` | `basic` or `advanced` (slower and spends more credits) |
| `WEB_SEARCH_TIMEOUT_SECONDS` | `15.0` | Time budget for one search, including retries |
| `MAX_WEB_SEARCHES_PER_QUESTION` | `2` | Safety cap on the tool loop. After it, the model must answer from what it has |
| `MAX_QUESTION_CHARS` | `1000` | Maximum trimmed question length |
| `RATE_LIMIT_ASK` | `20/minute` | Per-client limit shared by both ask routes |
| `RATE_LIMIT_UPLOAD` | `30/minute` | Per-client document upload limit |
| `RATE_LIMIT_LOGIN` | `10/minute` | Per-client login limit |
| `MAX_SIGNUPS_PER_IP_PER_HOUR` | `5` | Accounts one client address can create per hour, because each signup runs bcrypt (`429 rate_limited`) |
| `RATE_LIMIT_SAMPLES` | `3/minute;10/hour` | Per-client sample loading limit, because it spends embedding tokens |
| `MAX_DOCUMENTS_PER_USER` | `50` | Documents one account can store (`409 document_limit_reached`). Sample loading is refused at the limit |
| `MAX_ASKS_PER_USER_PER_DAY` | `100` | Questions one account can ask in any 24 hours, counted in the database (`429 daily_limit_reached`) |
| `EXTRACTION_TIMEOUT_SECONDS` | `60` | Longest time spent parsing one upload (`400 extraction_timeout`) |
| `TRUST_FORWARDED_FOR` | `true` on Vercel, otherwise `false` | Identify rate-limited clients by `X-Forwarded-For`. Enable only behind a proxy that overwrites the header |
| `COST_PER_MILLION_INPUT_TOKENS` | `0.0` | USD rate used to estimate prompt cost |
| `COST_PER_MILLION_OUTPUT_TOKENS` | `0.0` | USD rate used to estimate completion cost |
| `MAX_UPLOAD_MB` | `10` | Upload size limit in 1,024 × 1,024-byte units |
| `HTTP_TIMEOUT_SECONDS` | `30.0` | Timeout passed to provider HTTP clients |
| `HTTP_MAX_RETRIES` | `3` | Total attempts under the transient-error retry policy |
| `DATABASE_TIMEOUT_SECONDS` | `30.0` | Pool, connection, and command timeout |
| `CORS_ORIGINS` | `http://localhost:5173` | Comma-separated exact browser origins. Wildcards are ignored |
| `VITE_API_URL` | `http://127.0.0.1:8000` in `frontend/.env.development` | Frontend API origin. Production builds fail without it |

## Running the service

With PostgreSQL and Ollama running, launch FastAPI from the repository root.

```powershell
.\.venv\Scripts\Activate.ps1
python -m uvicorn app.main:app --reload
```

In a second PowerShell terminal, run Vite.

```powershell
Set-Location frontend
npm run dev
```

Open [PolicyDesk RAG](http://localhost:5173) to sign up. The workspace starts empty for each account. Use **Load sample documents** to add the readable [corpus files](corpus/), or upload your own. Open **Help** for the guide and example questions. The API is at [127.0.0.1:8000](http://127.0.0.1:8000/docs) and readiness is at [/health](http://127.0.0.1:8000/health).

## API documentation

Open [Swagger UI](http://127.0.0.1:8000/docs). Run `POST /auth/signup` or `POST /auth/login`, copy the returned `access_token`, and paste the token into **Authorize**. API clients send `Authorization: Bearer <token>`.

| Method | Path | Auth | Success | Documented error codes |
| --- | --- | --- | ---: | --- |
| POST | `/auth/signup` | Public | 201 | 409, 422, 429, 503, 500 |
| POST | `/auth/login` | Public | 200 | 401, 422, 429, 503, 500 |
| GET | `/auth/me` | Bearer | 200 | 401, 422, 503, 500 |
| POST | `/documents` | Bearer | 201 | 400, 401, 409, 413, 415, 422, 429, 503, 500 |
| POST | `/documents/samples` | Bearer | 200 | 401, 422, 429, 503, 500 |
| GET | `/documents` | Bearer | 200 | 401, 422, 503, 500 |
| GET | `/documents/{document_id}` | Bearer | 200 | 401, 404, 422, 503, 500 |
| DELETE | `/documents/{document_id}` | Bearer | 204 | 401, 404, 422, 503, 500 |
| POST | `/ask` | Bearer | 200 | 401, 422, 429, 503, 500 |
| POST | `/ask/stream` | Bearer | 200 | 401, 422, 429, 503, 500 |
| GET | `/metrics` | Bearer | 200 | 401, 422, 503, 500 |
| GET | `/metrics/recent` | Bearer | 200 | 401, 422, 503, 500 |
| GET | `/health` | Public | 200 | 503, 500 |
| GET | `/limits` | Public | 200 | 500 |

Uploads use multipart field `file`; `/limits` reports the size limit so clients can reject large files before sending them. Sample loading takes no request body and returns `added`, `skipped_duplicates`, and per-file `rejected` entries for the authenticated owner. Ask requests use JSON with `question` and an optional `top_k` from 1 through 10. Refusals are successful responses with `refused: true` and a `refusal_reason`. Answers report `answer_source` (`documents`, `web`, `documents_and_web`, or `none`), whether the web was searched, the model's queries, and the sanitised `web_sources`. The stream sends `stage` events (`guard_input`, `retrieve`, `agent_decide`, `web_search` when the model searches, `writing`, `validate_output`), then the validated `token`, and a terminal `done` or `error` event. Once streaming starts, the HTTP status stays 200 and a later failure is sent as an `error` event.

Errors generally use `{"error":{"code":"…","message":"…","request_id":"…"}}`. Look for the same request ID in `X-Request-ID`. A dependency failure on `/health` returns its regular readiness body with HTTP 503.

## Running tests

From the activated Python environment with PostgreSQL running, run:

```powershell
ruff check app evals tests index.py
ruff format --check app evals tests index.py
python -m pytest -q
```

The current suite passed **250 cases**, including 182 unit cases and 68 API cases. GitHub Actions runs ruff, the suite, and the frontend lint and build on every push. It covers extraction, chunking, retrieval, guardrails, tool calling, web search sanitisation and the agent loop, evaluation metrics, uploads and sample loading, cascading deletes, JWT and ownership, SSE, rate limits, fallback providers, Jina embeddings, Neon URL handling, CORS, and telemetry. API tests use real PostgreSQL with fake embedding and generation clients and a fake Tavily, so they avoid live model and search calls.

Run `npm run lint` and `npm run build` from `frontend/` for the web client.

## Running the evaluation

Run from the repository root with the Python environment active, PostgreSQL and Ollama running, and `GROQ_API_KEY` configured.

```powershell
python -m evals.run
python -m evals.run --retrieval-only
python -m evals.judge_check --export
# Fill human_correctness in evals/results/judge_review.csv with independent 0 or 1 labels.
python -m evals.judge_check --score
```

Use `--no-cache` for a fresh answer and judge run. Retrieval-only mode skips generation and judging. Either run updates `evals/results/latest_summary.json`, and the timestamped artifacts preserve the full runs. With `EMBED_PROVIDER=jina`, the files are tagged instead (`latest_summary_jina.json`, `retrieval_jina_<timestamp>.json`), so the bge-m3 baseline stays intact. For the golden set, ranking comparison, before/after results, and remaining failures, see [EVAL.md](EVAL.md).

## Screenshots

The web app walkthrough uses the files below from [docs/screenshots/](docs/screenshots/). Mask bearer tokens and authorization headers in any captures added for the public repository.

<details>
<summary>PolicyDesk RAG web app</summary>

![PolicyDesk RAG sign-in page with an example cited answer](docs/screenshots/10_login.png)
![Answer with the cited source drawer open](docs/screenshots/11_answer_with_sources.png)
![Documents page with the sample files](docs/screenshots/13_documents.png)
![Insights dashboard with request metrics](docs/screenshots/14_insights.png)
![How it works guide](docs/screenshots/15_guide.png)

</details>

<details>
<summary>Dark mode and mobile</summary>

![Documents page in dark mode](docs/screenshots/16_documents_dark.png)
![Insights dashboard in dark mode](docs/screenshots/17_insights_dark.png)
![Ask page on a phone, with example questions](docs/screenshots/18_ask_mobile.png)
![Documents page on a phone, with the actions above the table](docs/screenshots/19_documents_mobile.png)

</details>

## Project structure

```text
app/                   FastAPI, auth, database, retrieval, web search, generation, and LangGraph
  ingestion/           Upload validation, extraction, chunking, and embedding
corpus/                19 fictional demo documents
frontend/              React and TypeScript UI
  src/api/             Typed HTTP, SSE, and session clients
  src/components/      Auth, navigation, Ask, Documents, and Insights
evals/                 Golden set, runner, metrics, judge, and saved results
notebooks/             Extraction, chunking, retrieval, and answering experiments
tests/
  unit/                Component and evaluation tests
  api/                 FastAPI integration tests
plans/                 Original development plan
docs/                  Demo script, graph, screenshots, and AI disclosure
index.py               Vercel entry point for the FastAPI app
vercel.json            Vercel function settings for the backend
DESIGN.md              Design decisions and trade-offs
EVAL.md                Recorded evaluation results
DEPLOYMENT.md          Free deployment on Vercel, Neon, and Jina
docker-compose.yml     Local PostgreSQL and pgvector
```

## AI usage

See the [AI usage disclosure](docs/ai-usage/README.md) for tools, model details, and the prompt and conversation records.

## Deployment

PolicyDesk RAG runs on free plans: the web client and the API on Vercel, PostgreSQL with pgvector on Neon, and Jina AI embeddings.

- **Web app:** [valumatix-rag-699b.vercel.app](https://valumatix-rag-699b.vercel.app/). Sign up, then load the sample documents.
- **API documentation:** [valumatix-rag.vercel.app/docs](https://valumatix-rag.vercel.app/docs)
- **Video walkthrough:** [watch on Google Drive](https://drive.google.com/file/d/1ULOCN80I75eCvyrgNto8-ptqDv-Slhlc/view?usp=sharing)

[DEPLOYMENT.md](DEPLOYMENT.md) walks through the setup step by step.
