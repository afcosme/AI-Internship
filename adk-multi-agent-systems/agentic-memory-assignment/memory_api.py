"""
Public HTTPS endpoint for the durable memory store.

Deployed on Render as its own web service so a stranger can write a fact in
one request and read it back in another — including after the service is
restarted or redeployed (the store file lives on a Render persistent disk,
via MEMORY_STORE_PATH).

    GET    /                          -> HTML landing page (usage + links)
    GET    /healthz                   -> JSON health + store path
    GET    /memory/{user_id}          -> list every memory for a user
    GET    /memory/{user_id}/{key}    -> one memory record
    POST   /memory/{user_id}          -> {key, value, kind, confidence}  (write-gated)
    DELETE /memory/{user_id}/{key}    -> forget one
    GET    /audit                     -> tail of the write/delete log

No LLM and no API keys: this service is just the store + the write gate.

Run locally:  uvicorn memory_api:app --reload --port 8080
"""

from __future__ import annotations

import os

from fastapi import FastAPI, HTTPException
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, Field

from memory_store import JsonMemoryStore
from write_gate import MemoryCandidate, passes_write_gate

app = FastAPI(
    title="ADK Capstone — Durable Memory",
    version="1.0.0",
    description="A durable JSON memory store with a write gate. Write in one request, read it back in another — survives restarts.",
)
store = JsonMemoryStore()


class WriteBody(BaseModel):
    key: str = Field(..., examples=["preferred_name"])
    value: str = Field(..., examples=["Andres"])
    kind: str = Field("preference", examples=["preference", "project_fact"])
    confidence: float = Field(0.9, ge=0.0, le=1.0)
    force: bool = Field(False, description="skip the write gate (demo only)")


LANDING = """<!doctype html><html><head><meta charset="utf-8">
<title>Durable Memory API</title>
<meta name="viewport" content="width=device-width, initial-scale=1">
<style>
 body{{font:16px/1.6 ui-sans-serif,system-ui,sans-serif;max-width:720px;margin:6vh auto;padding:0 1.2rem;color:#1b2130;background:#f6f7f9}}
 code,pre{{font-family:ui-monospace,SFMono-Regular,Menlo,monospace}}
 pre{{background:#eceef3;border:1px solid #dbe0e8;border-radius:10px;padding:1rem;overflow-x:auto;font-size:13px}}
 h1{{font-size:1.5rem;margin-bottom:.2rem}} .muted{{color:#5b6474}}
 a{{color:#3b53a4}}
 @media(prefers-color-scheme:dark){{body{{background:#0f1218;color:#e7e9f0}}pre{{background:#1e232d;border-color:#2a313d}}a{{color:#8ea3ee}}}}
</style></head><body>
<h1>Durable Memory API</h1>
<p class="muted">Part of the ADK multi-agent capstone. A JSON memory store with a write gate — write a fact,
read it back later, survives restarts. Store file: <code>{store_path}</code>.</p>
<p><a href="/docs">Interactive API docs →</a></p>
<h3>Write a fact (goes through the write gate)</h3>
<pre>curl -X POST {base}/memory/stranger \\
  -H 'content-type: application/json' \\
  -d '{{"key":"preferred_name","value":"Sam","kind":"preference","confidence":0.95}}'</pre>
<h3>Read it back — from anywhere, any time</h3>
<pre>curl {base}/memory/stranger/preferred_name
curl {base}/memory/stranger</pre>
<h3>What the gate rejects</h3>
<pre>curl -X POST {base}/memory/stranger \\
  -H 'content-type: application/json' \\
  -d '{{"key":"note","value":"currently debugging","kind":"project_fact","confidence":0.9}}'
# 422 -> write gate blocked this: value is task-local, not stable (contains 'currently')</pre>
</body></html>"""


@app.get("/", response_class=HTMLResponse, include_in_schema=False)
def landing() -> str:
    base = os.getenv("PUBLIC_BASE_URL", "").rstrip("/") or "https://YOUR-APP.onrender.com"
    return LANDING.format(store_path=store.path, base=base)


@app.get("/healthz")
def healthz() -> dict:
    return {"ok": True, "store_path": str(store.path), "audit_entries": len(store.audit_tail(10_000))}


@app.get("/memory/{user_id}")
def list_memories(user_id: str) -> dict:
    return {"user_id": user_id, "memories": store.memory_list(user_id)}


@app.get("/memory/{user_id}/{key}")
def get_memory(user_id: str, key: str) -> dict:
    rec = store.memory_get(user_id, key, full=True)
    if rec is None:
        raise HTTPException(404, f"no memory for {user_id}/{key}")
    return {"user_id": user_id, "key": key, **rec}


@app.post("/memory/{user_id}")
def write_memory(user_id: str, body: WriteBody) -> dict:
    cand = MemoryCandidate(key=body.key, value=body.value, kind=body.kind, confidence=body.confidence)
    if not body.force:
        ok, reason = passes_write_gate(cand)
        if not ok:
            raise HTTPException(422, f"write gate blocked this: {reason}")
    rec = store.memory_replace(user_id, cand.key, cand.value, kind=cand.kind,
                               confidence=cand.confidence, source="api")
    return {"user_id": user_id, "key": cand.key, "stored": rec}


@app.delete("/memory/{user_id}/{key}")
def forget_memory(user_id: str, key: str) -> dict:
    if not store.forget(user_id, key):
        raise HTTPException(404, f"no memory for {user_id}/{key}")
    return {"user_id": user_id, "key": key, "forgotten": True}


@app.get("/audit")
def audit(n: int = 25) -> dict:
    return {"audit": store.audit_tail(n)}


if __name__ == "__main__":
    import uvicorn

    uvicorn.run("memory_api:app", host="0.0.0.0", port=int(os.getenv("PORT", "8080")))
