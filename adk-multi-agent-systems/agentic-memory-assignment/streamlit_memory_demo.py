"""
Streamlit recall demo.

Two buttons:

  1. Save preference     -> runs the write gate, then memory_replace() to disk.
  2. New session recall  -> throws away ALL in-memory chat state, builds a
                            brand-new MemoryAgentSession, and shows what it
                            can recall for this user_id straight from the
                            JSON store.

The second button proves cross-session recall: the new session never sees
the first session's chat history — only the durable file.

Run:  streamlit run streamlit_memory_demo.py
"""

from __future__ import annotations

import json

import streamlit as st
from dotenv import load_dotenv

load_dotenv()

from memory_store import JsonMemoryStore
from memory_agent import MemoryAgentSession, relevant_memory_block
from write_gate import MemoryCandidate, passes_write_gate

st.set_page_config(page_title="Agentic Memory — Recall Demo", layout="centered")
store = JsonMemoryStore()

st.title("Durable Memory — Cross-Session Recall")
st.caption(f"Store file: `{store.path}` — survives restarts, redeploys, and new sessions.")

user_id = st.text_input("user_id", value="demo_user")

st.divider()

# ── Button 1 — Save preference ────────────────────────────────────────
st.subheader("1 · Save a preference (Session A)")
col_a, col_b = st.columns(2)
key = col_a.text_input("key", value="preferred_name")
kind = col_b.selectbox("kind", ["preference", "project_fact", "scratch"], index=0)
value = st.text_input("value", value="Andres")
conf = st.slider("confidence", 0.0, 1.0, 0.95, 0.05)

if st.button("💾 Save preference", type="primary"):
    cand = MemoryCandidate(key=key, value=value, kind=kind, confidence=conf)
    ok, reason = passes_write_gate(cand)
    if not ok:
        st.error(f"Write gate blocked this — {reason}")
    else:
        rec = store.memory_replace(user_id, key, value, kind=kind, confidence=conf, source="streamlit")
        st.success(f"Saved to disk: {user_id}/{key} = {value!r}")
        st.json(rec)
    # this "session's" chat state is irrelevant to recall — but keep it to show the contrast
    st.session_state.setdefault("session_a_chat", []).append({"role": "user", "text": f"remember {key}={value}"})

st.divider()

# ── Button 2 — New session recall ────────────────────────────────────
st.subheader("2 · New session recall (Session B — fresh process-like state)")
st.write(
    "This button **discards all in-memory chat history** and builds a brand-new "
    "`MemoryAgentSession`. Anything it knows comes only from the JSON store on disk."
)

if st.button("🆕 New session recall"):
    # 1. wipe every scrap of in-memory conversation state
    for k in list(st.session_state.keys()):
        if k.startswith("session_a") or k.startswith("chat"):
            del st.session_state[k]

    # 2. brand-new store handle + brand-new session (no shared memory)
    fresh_session = MemoryAgentSession(user_id, JsonMemoryStore())

    # 3. what can it recall, straight from disk?
    mems = fresh_session.store.memory_list(user_id)
    st.session_state["recall_result"] = {
        "memories": mems,
        "block": relevant_memory_block(fresh_session.store, user_id, "remind me about my preferences and account"),
    }

if "recall_result" in st.session_state:
    r = st.session_state["recall_result"]
    if not r["memories"]:
        st.warning(f"No durable memory for `{user_id}` yet — use button 1 first.")
    else:
        st.success(f"Recalled {len(r['memories'])} memory item(s) for `{user_id}` from disk — no chat history involved.")
        st.markdown("**What the new session would inject into the agent this turn:**")
        st.code(r["block"] or "(nothing scored as relevant)", language="text")
        st.markdown("**Full stored records:**")
        st.table(
            [
                {"key": k, "value": v["value"], "kind": v["kind"],
                 "confidence": v["confidence"], "source": v["source"], "updated_at": v["updated_at"]}
                for k, v in sorted(r["memories"].items())
            ]
        )
        with st.expander("Raw JSON"):
            st.json(r["memories"])

st.divider()
with st.expander("Audit log (last 20 writes)"):
    st.json(store.audit_tail(20))
