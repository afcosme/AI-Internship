# Deploying to Render

The app is a plain Streamlit web service. Two ways to stand it up on
[render.com](https://render.com) — both deploy from the GitHub repo
`github.com/afcosme/AI-Internship`.

## Option A — Blueprint (one click)

A [`render.yaml`](../../render.yaml) sits at the **repo root**. In Render:

1. **New +** → **Blueprint**
2. Connect / pick the `AI-Internship` repo
3. **Apply** — Render reads `render.yaml` and creates the `harmony-trace-evals` web service
4. (optional) open the service → **Environment** → set `OPENAI_API_KEY` to enable live Fix A regeneration

Every push to `main` auto-deploys.

## Option B — Manual web service

**New +** → **Web Service** → pick the repo, then set:

| Field | Value |
|-------|-------|
| Root Directory | `ai-engineering-bootcamp-v2/Evals` |
| Runtime | Python 3 |
| Build Command | `pip install -r requirements.txt` |
| Start Command | `streamlit run app.py --server.port $PORT --server.address 0.0.0.0 --server.headless true --server.enableCORS false --server.enableXsrfProtection false` |
| Instance Type | Free |

Environment variables:

| Key | Value | Needed? |
|-----|-------|---------|
| `PYTHON_VERSION` | `3.13.7` | recommended (also pinned via `.python-version`) |
| `OPENAI_API_KEY` | your key | only for **live** Fix A regeneration |
| `OPENAI_MODEL` | `gpt-4o-mini` | optional |

## What works without an OpenAI key

`cache/llm_baseline_gpt-4o-mini.json` and `cache/llm_hardened_gpt-4o-mini.json` are
committed, so on a fresh deploy:

- **Baseline eval**, **Fix B · Guardrail**, **Summary** — fully functional (no LLM calls).
- **Fix A · Prompt** — shows the two prompts and the cached before/after results.
  The *Regenerate* buttons are disabled until `OPENAI_API_KEY` is set.

## Notes

- Free instances sleep after ~15 min idle and cold-start in ~1 min.
- Render's filesystem is ephemeral — a live regeneration on the deployed app is not
  persisted across restarts; the committed cache always reloads.
- Never commit `.env` / `.streamlit/secrets.toml` (both git-ignored). Set secrets in
  the Render dashboard instead.
