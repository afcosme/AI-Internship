"""Demo page for the web-search variant of /ask.

Run this page:
  streamlit run demo_page_websearch.py

Pairs with main_with_websearch.py — start that server first:
  uvicorn main_with_websearch:app --port 8000 --reload
"""

import json

import httpx
import streamlit as st

WORKDIR_CMD = "ai-engineering-bootcamp-v2/week-1"  # path from repo root


def build_payload(question: str, model: str | None, use_web: bool, force_bad: bool) -> dict:
    payload: dict = {"question": question, "use_web": use_web, "force_bad": force_bad}
    if model:
        payload["model"] = model
    return payload


def call_ask(base_url: str, payload: dict) -> tuple[int, dict | str]:
    try:
        response = httpx.post(f"{base_url.rstrip('/')}/ask", json=payload, timeout=120.0)
        try:
            return response.status_code, response.json()
        except json.JSONDecodeError:
            return response.status_code, response.text
    except httpx.ConnectError:
        return 0, {"error": f"Cannot reach {base_url} — start main_with_websearch.py first."}
    except httpx.HTTPError as exc:
        return 0, {"error": str(exc)}


def render_curl(base_url: str, payload: dict) -> str:
    body = json.dumps(payload)
    return (
        f'curl -s -X POST {base_url.rstrip("/")}/ask '
        f'-H "Content-Type: application/json" -d \'{body}\''
    )


st.set_page_config(page_title="Web Search /ask Demo", layout="wide")
st.title("Web Search `/ask` Demo")
st.caption(
    "Toggle **Use web search** and compare — same question, "
    "with and without live internet access."
)

base_url = st.sidebar.text_input("API base URL", "http://127.0.0.1:8000")

st.sidebar.markdown("### Run the server")
st.sidebar.code(
    f"cd {WORKDIR_CMD}\nsource venv/bin/activate\nuvicorn main_with_websearch:app --port 8000 --reload",
    language="bash",
)
st.sidebar.markdown("### Run this page")
st.sidebar.code(
    f"cd {WORKDIR_CMD}\nsource venv/bin/activate\nstreamlit run demo_page_websearch.py",
    language="bash",
)

question = st.text_input(
    "Question",
    "What major AI model or product did OpenAI announce most recently?",
    placeholder="Ask something time-sensitive to see the difference…",
)

col1, col2, col3 = st.columns(3)
with col1:
    use_web = st.toggle("Use web search", value=True)
with col2:
    model = st.selectbox(
        "model",
        [None, "gpt-4o", "gpt-4o-mini", "o3-mini"],
        format_func=lambda m: m or "gpt-4o (default)",
    )
with col3:
    force_bad = st.checkbox("force_bad (guardrail demo)", value=False)

payload = build_payload(question, model, use_web, force_bad)

st.markdown("**Copy & run in a terminal:**")
st.code(render_curl(base_url, payload), language="bash")

if st.button("Run test", type="primary"):
    with st.spinner("Calling /ask..."):
        status, data = call_ask(base_url, payload)

    if status:
        st.markdown(f"**HTTP {status}**")

    if isinstance(data, dict) and "used_web_search" in data:
        m1, m2, m3, m4 = st.columns(4)
        m1.metric("used_web_search", str(data["used_web_search"]))
        m2.metric("tokens_used", data.get("tokens_used", "—"))
        m3.metric("cost_usd", f"${data.get('cost_usd', 0):.6f}")
        m4.metric("latency_ms", data.get("latency_ms", "—"))

    st.json(data)

st.sidebar.divider()
st.sidebar.markdown("**Full reference:** `main_with_websearch.py`")
