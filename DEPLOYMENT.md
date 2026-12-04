# Deploying PolicyDesk for free

This guide puts PolicyDesk online with free plans only:

- **Vercel** runs the FastAPI backend (Python, Fluid compute) and serves the React frontend. They are two separate Vercel projects built from the same GitHub repository.
- **Neon** hosts PostgreSQL with the pgvector extension.
- **Jina AI** creates the embeddings, because Ollama cannot run on Vercel.
- **Groq** generates answers, exactly as in local development.

Local development does not change. Without the production variables below, the app still uses Docker PostgreSQL and Ollama.

Allow about 30 minutes. You need a GitHub account with this repository pushed to it, the Groq API key you already use locally, and a Tavily API key for web search (optional: without it the app answers from documents only).

## Production vs local

| Part | Local development | Production |
| --- | --- | --- |
| Database | Docker `pgvector/pgvector:pg16` on port 5433 | Neon PostgreSQL with pgvector |
| Database connections | Connection pool | One connection per request (`SERVERLESS=true`) |
| Embeddings | `bge-m3` via Ollama | `jina-embeddings-v3` via the Jina API, also 1024 dimensions |
| Low-match label (`MIN_SIMILARITY`) | `0.45` | `0.314`, because Jina's similarity scores run lower ([EVAL.md](EVAL.md#relevance-threshold-for-jina)). Informational only: it never refuses or routes a question |
| Web search | Tavily, when `TAVILY_API_KEY` is set | Tavily, when `TAVILY_API_KEY` is set |
| Answer model | Groq `openai/gpt-oss-20b` | Groq `openai/gpt-oss-20b` |
| Fallback after a Groq failure | Ollama `qwen2.5:3b` | Secondary Groq model `qwen/qwen3.8-27b`, shown as `groq-fallback` |
| Upload limit | 10 MB | 4 MB (`MAX_UPLOAD_MB=4`, below Vercel's 4.5 MB request limit) |
| Frontend API address | `frontend/.env.development` | `VITE_API_URL`, set in the frontend Vercel project |
| Rate limits | Counted per process and client address | Counted per Vercel instance and caller (read from Vercel's `X-Forwarded-For`), so they are approximate |

Embeddings from the two models are not compatible. Documents embedded with `bge-m3` cannot be searched with Jina, and the reverse is also true. Keep separate databases for local and production. If you switch `EMBED_PROVIDER` on a database that already holds documents, delete those documents and add them again.

## a) Neon: create the database

1. Go to [neon.tech](https://neon.tech) and sign up. Signing in with GitHub is fine.
2. Create a project. Any name works, for example `policydesk`. Pick a region close to you, and note it: in step c you set the Vercel function region to the same place.
3. On the project dashboard, click **Connect**. Turn on **Connection pooling** so the host name contains `-pooler`, then copy the connection string. It looks like this:

   ```text
   postgresql://neondb_owner:••••••••@ep-example-123456-pooler.eu-central-1.aws.neon.tech/neondb?sslmode=require&channel_binding=require
   ```

   Paste it as is. The backend converts it for its database driver, removes `sslmode` and `channel_binding`, and keeps SSL on.

You do not need to run any SQL. On its first start, the backend enables the `vector` extension and creates the tables.

Treat this string like a password, because it contains one.

## b) Jina AI: get a free API key

1. Open [jina.ai/embeddings](https://jina.ai/embeddings/).
2. The page shows a free API key that starts with `jina_`. Copy it. You can sign in to keep the key and watch its remaining free tokens.

Health checks never call Jina, so they do not use your tokens. Tokens are used when documents are added and when questions are asked.

## c) Vercel: deploy the backend

1. Go to [vercel.com](https://vercel.com) and sign up with GitHub.
2. Click **Add New → Project** and import this repository.
3. Set up the project:
   - **Root Directory**: leave it as `./`, the repository root.
   - **Framework Preset**: **FastAPI**. If it is not listed, choose **Other**.
   - Leave the build and install commands empty. Vercel finds `index.py`, installs `requirements.txt`, and uses Python 3.12 from `.python-version`.
4. Open **Environment Variables** and add these, one per row:

   | Name | Value |
   | --- | --- |
   | `DATABASE_URL` | The Neon connection string from step a |
   | `GROQ_API_KEY` | Your Groq key |
   | `JWT_SECRET` | A new random value of at least 32 characters, generated as shown below. Do not reuse your local one. The backend refuses to start with a shorter value |
   | `EMBED_PROVIDER` | `jina` |
   | `JINA_API_KEY` | The Jina key from step b |
   | `FALLBACK_PROVIDER` | `groq` |
   | `SERVERLESS` | `true` |
   | `MAX_UPLOAD_MB` | `4` |
   | `TAVILY_API_KEY` | Your Tavily key, for web search. Without it the model is not offered the web search tool |
   | `MIN_SIMILARITY` | `0.314`. It only sets the "Low match" label shown with an answer; without it, more answers carry that label. Keep the default chunking (`structure`), for which this value was measured |
   | `CORS_ORIGINS` | `http://localhost:5173` for now. Step d replaces it with the frontend address |

   To generate `JWT_SECRET`, run:

   ```powershell
   python -c "import secrets; print(secrets.token_urlsafe(48))"
   ```

   The `POSTGRES_USER`, `POSTGRES_PASSWORD`, and `POSTGRES_DB` variables are only for local Docker. Do not set them on Vercel.

5. Click **Deploy** and wait for the build to finish. It takes a few minutes, because the PDF libraries are large.
6. Open **Settings → Functions** and check that **Fluid Compute** is on. It is on by default for new projects. `vercel.json` already allows each request up to 300 seconds, the Hobby maximum. Loading the sample documents needs this time.

7. Run the backend next to the database. The backend opens a new database connection for every request, so each request pays the distance to Neon several times. When both run in the same area, a request takes milliseconds instead of seconds.
   1. Find your Neon region. In the [Neon Console](https://console.neon.tech), open your project and go to **Settings → General**. The **Region** field shows a name such as *AWS Europe Central 1 (Frankfurt)*. The region also appears in the connection string's host name, for example `ep-example-123456-pooler.eu-central-1.aws.neon.tech`.
   2. In the backend Vercel project, open **Settings → Functions → Function Region** and select the matching Vercel region:

      | Neon region | Vercel function region |
      | --- | --- |
      | AWS US East 1 (N. Virginia), `us-east-1` | Washington, D.C., `iad1` |
      | AWS US East 2 (Ohio), `us-east-2` | Cleveland, `cle1` |
      | AWS US West 2 (Oregon), `us-west-2` | Portland, `pdx1` |
      | AWS Europe Central 1 (Frankfurt), `eu-central-1` | Frankfurt, `fra1` |
      | AWS Europe West 2 (London), `eu-west-2` | London, `lhr1` |
      | AWS Asia Pacific 1 (Singapore), `ap-southeast-1` | Singapore, `sin1` |
      | AWS Asia Pacific 2 (Sydney), `ap-southeast-2` | Sydney, `syd1` |
      | AWS South America 1 (São Paulo), `sa-east-1` | São Paulo, `gru1` |

      For a region that is not listed, choose the Vercel region in the same city or the nearest one.
   3. Save, then go to **Deployments**, open the menu (**⋯**) on the latest deployment, and choose **Redeploy**. The region applies to new deployments only.

8. Check the backend. Use the production address listed under **Domains** on the project page, for example `https://policydesk-api.vercel.app`. Each deployment also gets a longer address such as `https://policydesk-api-abc123-yourname.vercel.app`; Vercel puts those behind a login, so do not use them for the frontend. Opening the production address itself redirects to the API documentation.
   - Open `https://<backend>.vercel.app/health`. The expected response is:

     ```json
     {"status":"ok","database":"ok","embedding_provider":"jina","embedding_service":"configured","web_search":"ok"}
     ```

   - Open `https://<backend>.vercel.app/docs` for the interactive API documentation.

   The first request after a deployment or a quiet period is slower. This is a *cold start*. Vercel starts a new instance, loads the PDF and AI libraries, and checks the database tables, and a paused Neon database also needs a moment to wake up. Expect several seconds for this first request. Requests that follow reuse the warm instance and are much faster. See [Troubleshooting](#f-troubleshooting) if it keeps failing.

## d) Vercel: deploy the frontend

1. In Vercel, click **Add New → Project** again and import the **same** repository.
2. Set up the project:
   - **Root Directory**: click **Edit** and choose `frontend`.
   - **Framework Preset**: **Vite**. Vercel usually detects it.
3. Add one environment variable:

   | Name | Value |
   | --- | --- |
   | `VITE_API_URL` | The backend's production address from step c, for example `https://policydesk-api.vercel.app`, without a trailing path |

   The address is compiled into the site at build time. If it is missing, the build stops with `Set VITE_API_URL to the backend URL…`.

   The site's Content-Security-Policy only lets the browser call addresses listed under `connect-src` in `frontend/vercel.json`. It already lists `https://valumatix-rag.vercel.app`. If your backend has a different address, replace that entry with your backend's production address. Otherwise the build stops with `Add https://… to connect-src in the Content-Security-Policy header in frontend/vercel.json.`

4. Click **Deploy**. When it finishes, copy the frontend's production address under **Domains**, for example `https://policydesk.vercel.app`.
5. Allow the frontend to call the backend:
   1. Open the **backend** project → **Settings → Environment Variables**.
   2. Change `CORS_ORIGINS` to the frontend address, for example `https://policydesk.vercel.app`. Write only the scheme and host, with no path. To keep local development working against this backend too, add both, separated by a comma: `https://policydesk.vercel.app,http://localhost:5173`.
   3. Go to **Deployments**, open the menu (**⋯**) on the latest deployment, and choose **Redeploy**. Changed variables only apply to new deployments.

`frontend/vercel.json` sends every path to `index.html`, so refreshing a page such as `/documents` keeps working.

## e) First use

1. Open the frontend address and click **Sign up**. Accounts are stored in your Neon database.
2. Go to **Documents** and click **Load sample documents**. The backend processes 19 files one after another and embeds them with Jina. Expect this to take a minute or two. One sample, a scanned notice, is rejected on purpose because it contains no extractable text.
3. Go to **Ask** and try: *What is the hotel limit per night in Karachi?*

The answer cites its sources. Click a citation to see the passage it came from.

## f) Troubleshooting

**Start with the logs.** In the backend project, open **Logs**. On every cold start the backend checks its settings and logs a line starting with `Configuration problem:` for each one that cannot work on Vercel, such as a `DATABASE_URL` that points to `localhost`. Fix each one under **Settings → Environment Variables**, then redeploy.

**Do not import your local `.env` into Vercel.** It points `DATABASE_URL` at your Docker database on `localhost`, which a Vercel function cannot reach, and it selects Ollama, which cannot run there. Enter the values from step c instead.

**"This page is unavailable" or `500 FUNCTION_INVOCATION_FAILED`.** The function crashed before it could answer. In older versions this happened when the database was unreachable at startup; the logs then show `ConnectionRefusedError` and `cannot import name 'vc_handler'`. The second error only follows the first. Current versions stay up and return 503 instead, so check the `Configuration problem:` lines and `/health`. The web app is the separate frontend project; the backend address itself redirects to `/docs`.

**`500 FUNCTION_INVOCATION_FAILED` and `JWT_SECRET must be a private random value of at least 32 characters` in the logs.** The backend refuses to start with a short signing key or the example from `.env.example`. Generate a new one as shown in step c, save it under **Environment Variables**, and redeploy. The log never shows the key itself.

**Requests from the web app fail with `Refused to connect` in the browser console.** The backend address is missing from `connect-src` in `frontend/vercel.json`. Add it as described in step d and redeploy the frontend.

**"You have reached the limit of 50 documents" or "the daily limit" for questions.** These are the public-demo limits. Raise them on the backend with `MAX_DOCUMENTS_PER_USER` and `MAX_ASKS_PER_USER_PER_DAY` if you need more, then redeploy.

**A login page or "Protected by Vercel Authentication" instead of the API.** You opened a deployment-specific address (`…-yourname.vercel.app`). Use the production address under **Domains** in the browser, in `VITE_API_URL`, and in `CORS_ORIGINS`.

**CORS error in the browser console** (`blocked by CORS policy`). The frontend's exact address is missing from the backend's `CORS_ORIGINS`.

- Copy the address from the browser's address bar, keeping only `https://` and the host name.
- Vercel preview deployments have different addresses. Add each one, separated by commas, or test on the production address.
- Redeploy the backend after any change.

A request body above 4.5 MB from another client, such as a script, also appears as a CORS error, because Vercel rejects it before the app can add CORS headers. See the upload limit below.

**`/health` returns 503.** The response body names the failing part.

- `"database": "unavailable"`: check `DATABASE_URL` in Vercel. Copy it again from Neon's **Connect** dialog, and check that the Neon project still exists.
- `"embedding_service": "missing_key"`: add `JINA_API_KEY` to the backend project and redeploy.
- `"web_search": "missing_key"` does not cause the 503 on its own. It means the model cannot search the web: add `TAVILY_API_KEY` and redeploy.
- In each case, **Logs** in the backend project shows the error type. Secrets are never logged.

**Neon cold start.** On the free plan, Neon pauses the database after about five minutes without activity. The next query wakes it, which adds a short delay of up to a few seconds. The backend waits up to 30 seconds, so the request normally succeeds. If a request times out, retry it.

**Slow first request after a deployment or a quiet period.** Vercel starts a new instance, imports the PDF and AI libraries, and checks the database tables. This first request can take several seconds, sometimes longer when Neon is also waking up. Later requests reuse the warm instance and are much faster. The health indicator in the app may show *degraded* briefly, then recover.

**Uploads fail for files larger than 4 MB.** Vercel accepts request bodies up to 4.5 MB, so production sets `MAX_UPLOAD_MB=4`. The web client reads this limit from `GET /limits` and rejects larger files before sending them, with *File exceeds the 4 MB limit*. Other clients receive `413 file_too_large` from the app. Above 4.5 MB they get Vercel's own `413 FUNCTION_PAYLOAD_TOO_LARGE`, which a browser may report as a network or CORS error. Split or compress large documents, or upload them in a local run.

**Questions outside the documents get "I couldn't find this in your documents or on the web."** Check that `/health` reports `"web_search": "ok"`. With `missing_key`, add `TAVILY_API_KEY` to the backend and redeploy. A Tavily rate limit or outage gives the same message, and **Logs** shows a web search warning with no query or page text. If most answers show a "Low match" label, check that `MIN_SIMILARITY=0.314` is set; the default, 0.45, suits local `bge-m3`, but Jina scores the same passages lower.

**"Language model unavailable" (503) when asking.** Groq rejected or could not serve both the primary and the fallback model. Check that `GROQ_API_KEY` is valid in the Groq console and that you have not used up the free rate limits. A 429 response means *try again shortly*.

**The backend build fails because the function is too large.** Vercel allows 500 MB for a Python function. The runtime packages take about 451 MB on Linux, and most of that is PyMuPDF with its layout model (ONNX Runtime and NumPy). Do not add packages to `requirements.txt`. Development tools, including uvicorn, belong in `requirements-dev.txt`, which Vercel does not install.
