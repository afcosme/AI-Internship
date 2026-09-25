# Deploying the memory API to Render

This deploys **`memory_api.py`** as its own public HTTPS web service. It has
no LLM and no API keys — just the JSON store + the write gate — so nothing
secret goes into Render.

## Files involved

| File | Purpose |
|---|---|
| `memory_api.py` | the FastAPI app (`memory_api:app`) |
| `requirements-api.txt` | slim deps for the deploy — just `fastapi` + `uvicorn` |
| `render.yaml` | reference Blueprint (see note below) |

> The repo **root** already has a `render.yaml` (for the TRACE eval app) and
> Render only auto-reads the root one. So create this service **by hand** in
> the dashboard with the settings below. `render.yaml` here is just a record
> of those settings.

---

## About "survives restart" — pick one

The store is a file on disk. To have it survive restarts/redeploys you need a
**persistent disk**, and Render disks require the **Starter** instance
(≈ $7/mo) or higher. The **Free** plan has an ephemeral filesystem that is
wiped on every deploy and whenever the free instance spins down (~15 min
idle).

- **Path A — Starter + disk (recommended, truly durable).** Follow every step below.
- **Path B — Free, no disk (quick demo only).** Skip the "Add a disk" step and
  drop the `MEMORY_STORE_PATH` env var. Cross-session recall still works while
  the instance stays warm (write, then read back in another request/session),
  but the store resets on redeploy or spin-down.

---

## Step by step — Render dashboard

### 1. Push the repo to GitHub
```bash
git add adk-multi-agent-systems/agentic-memory-assignment
git commit -m "Add durable memory API for Render deploy"
git push
```
(Your `.env` files are git-ignored — nothing secret is pushed.)

### 2. New Web Service
- Render dashboard → **New +** → **Web Service**.
- **Connect a repository** → pick your `AI-Internship` repo → **Connect**.

### 3. Settings
| Field | Value |
|---|---|
| **Name** | `adk-capstone-memory` |
| **Language** / Runtime | `Python 3` |
| **Branch** | `main` (or your deploy branch) |
| **Root Directory** | `adk-multi-agent-systems/agentic-memory-assignment` |
| **Build Command** | `pip install -r requirements-api.txt` |
| **Start Command** | `uvicorn memory_api:app --host 0.0.0.0 --port $PORT` |
| **Instance Type** | **Starter** (Path A) or **Free** (Path B) |

### 4. Environment variables
Click **Advanced** → **Add Environment Variable**:

| Key | Value | Notes |
|---|---|---|
| `PYTHON_VERSION` | `3.12.7` | |
| `MEMORY_STORE_PATH` | `/var/data/memory_store.json` | **Path A only** — points the store at the disk |
| `PUBLIC_BASE_URL` | `https://adk-capstone-memory.onrender.com` | optional; makes the landing page show real `curl` commands. Fill in after the URL is assigned, then redeploy. |

### 5. Add a disk — **Path A only**
**Advanced** → **Add Disk**:
| Field | Value |
|---|---|
| **Name** | `memory-data` |
| **Mount Path** | `/var/data` |
| **Size** | `1` GB |

### 6. Health check (optional but nice)
**Advanced** → **Health Check Path** → `/healthz`

### 7. Create
Click **Create Web Service** and wait for the log to show `Uvicorn running` and
the status to go **Live**. Your URL is `https://<name>.onrender.com`.

---

## Verify it (this is your submission evidence)

```bash
APP=https://adk-capstone-memory.onrender.com

# 1. it's up
curl $APP/healthz

# 2. a stranger writes a fact (goes through the write gate)
curl -X POST $APP/memory/stranger \
  -H 'content-type: application/json' \
  -d '{"key":"preferred_name","value":"Sam","kind":"preference","confidence":0.95}'

# 3. the write gate blocks task-local junk
curl -X POST $APP/memory/stranger \
  -H 'content-type: application/json' \
  -d '{"key":"note","value":"currently debugging","kind":"project_fact","confidence":0.9}'
#   -> 422  write gate blocked this: value is task-local, not stable (contains 'currently')
```

**Now restart to prove durability (Path A):** Render dashboard → the service →
**Manual Deploy** → **Restart service** (or **Deploy latest commit**). When it's
Live again:

```bash
# 4. read the fact back AFTER the restart — no re-writing
curl $APP/memory/stranger/preferred_name     # -> "value":"Sam"
curl $APP/memory/stranger                    # -> the full list
curl $APP/audit                              # -> the write/delete log
```

Screenshot: (a) the dashboard showing the service **Live** with its URL, and
(b) the terminal showing write → restart → read-back returning `Sam`.

Interactive docs are at `https://<name>.onrender.com/docs`.

---

## Point the Streamlit demo / agent at the deployed store (optional)

The local `streamlit_memory_demo.py` and `memory_agent.py` use the local file
by default. They don't call the API. If you want them to share the deployed
data, that would need an HTTP-backed store implementation — out of scope here;
the assignment only asks for the API to be publicly reachable, which it now is.
