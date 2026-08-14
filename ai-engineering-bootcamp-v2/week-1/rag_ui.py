"""Minimal Streamlit UI for the /ingest and /ask RAG endpoints.
All RAG logic (chunking, embedding, retrieval, grounding) lives in the API —
this page only calls it and displays the response.

Run this page:
  streamlit run rag_ui.py
"""

import os
import re

import httpx
import streamlit as st

st.set_page_config(page_title="Northwind RAG", layout="wide")
st.title("Northwind RAG — Ingest & Ask")

default_url = os.getenv("RAG_API_URL", "http://127.0.0.1:8000")
base_url = st.sidebar.text_input("API base URL", default_url).rstrip("/")
st.sidebar.caption(
    "Set via the RAG_API_URL env var, or paste any URL here (e.g. your Render URL). "
    "No API keys needed here — OpenAI/Pinecone auth stays server-side."
)

tab_ingest, tab_ask = st.tabs(["Ingest", "Ask"])

with tab_ingest:
    st.subheader("POST /ingest")
    document_id = st.text_input("document_id", "doc1_handbook")
    source = st.text_input("source (optional metadata)", "")
    text = st.text_area("text", height=280, placeholder="Paste document text here…")

    if st.button("Ingest", type="primary"):
        payload: dict = {"document_id": document_id, "text": text}
        if source:
            payload["metadata"] = {"source": source}
        try:
            resp = httpx.post(f"{base_url}/ingest", json=payload, timeout=120.0)
        except httpx.HTTPError as exc:
            st.error(f"Request failed: {exc}")
        else:
            st.markdown(f"**HTTP {resp.status_code}**")
            st.json(resp.json())

with tab_ask:
    st.subheader("POST /ask")
    question = st.text_input("question", placeholder="Ask something about the ingested docs…")

    if st.button("Ask", type="primary"):
        try:
            resp = httpx.post(f"{base_url}/ask", json={"question": question}, timeout=120.0)
        except httpx.HTTPError as exc:
            st.error(f"Request failed: {exc}")
        else:
            if resp.status_code != 200:
                st.error(f"HTTP {resp.status_code}")
                st.json(resp.json())
            else:
                data = resp.json()
                answer_text = data["answer"]["answer"]
                citations = sorted(set(re.findall(r"\[([^\]]+)\]", answer_text)))

                if citations:
                    st.success(answer_text)
                    st.caption("Cited: " + ", ".join(citations))
                else:
                    st.warning("No citation found — likely a refusal:")
                    st.write(answer_text)

                cols = st.columns(4)
                cols[0].metric("Model", data["model"])
                cols[1].metric("Tokens used", data["tokens_used"])
                cols[2].metric("Cost (USD)", f"${data['cost_usd']:.6f}")
                cols[3].metric("Latency (ms)", data["latency_ms"])

                with st.expander("Retrieved chunk IDs"):
                    st.write(data["retrieved_chunk_ids"])

                with st.expander("Full JSON response"):
                    st.json(data)
