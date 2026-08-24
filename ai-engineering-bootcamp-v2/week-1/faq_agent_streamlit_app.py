"""
Capstone FAQ Agent -- Streamlit UI.

Interactive demo for faq_agent.py's single ADK agent (search docs, then
answer with citations). UI pattern (run_agent_sync / render_trace, running
the async agent inside a thread pool since Streamlit has no native asyncio
support) copied from ../adk-multi-agent-systems/streamlit_app.py's Demo 1 tab.

Run:
    streamlit run faq_agent_streamlit_app.py
"""

import asyncio
import concurrent.futures
import os

import streamlit as st
from google.adk.agents.invocation_context import LlmCallsLimitExceededError
from google.adk.agents.run_config import RunConfig
from google.adk.runners import Runner
from google.adk.sessions import InMemorySessionService
from google.genai import types

from faq_agent import MAX_LLM_CALLS, faq_agent

# --- Runner (sync wrapper + trace capture) -----------------------------------


def run_agent_sync(agent, message: str, timeout: int = 60):
    """Run the ADK agent synchronously, capturing each Think/Act/Observe step."""

    async def _run():
        service = InMemorySessionService()
        runner = Runner(agent=agent, app_name="faq_demo", session_service=service)
        session = await service.create_session(app_name="faq_demo", user_id="user1")
        content = types.Content(role="user", parts=[types.Part(text=message)])
        run_config = RunConfig(max_llm_calls=MAX_LLM_CALLS)

        trace, final = [], "(no response)"
        async for event in runner.run_async(
            user_id="user1",
            session_id=session.id,
            new_message=content,
            run_config=run_config,
        ):
            if not (event.content and event.content.parts):
                continue
            for part in event.content.parts:
                fc = getattr(part, "function_call", None)
                fr = getattr(part, "function_response", None)
                text = getattr(part, "text", None)
                if fc:
                    trace.append({"type": "act", "tool": fc.name, "args": dict(fc.args) if fc.args else {}})
                elif fr:
                    trace.append({"type": "observe", "tool": fr.name, "result": str(fr.response)[:800]})
                elif text:
                    is_final = event.is_final_response()
                    trace.append({"type": "answer" if is_final else "think", "text": text})
                    if is_final:
                        final = text
        return final, trace

    with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
        return pool.submit(asyncio.run, _run()).result(timeout=timeout)


def render_trace(trace: list[dict]):
    for i, step in enumerate(trace):
        if step["type"] == "act":
            args = ", ".join(f"{k}={v!r}" for k, v in step.get("args", {}).items())
            st.warning(f"**{i + 1}. ACT** — call `{step['tool']}`({args[:200]})")
        elif step["type"] == "observe":
            st.success(f"**{i + 1}. OBSERVE** — result from `{step['tool']}`")
            st.code(step["result"][:500], language="json")
        elif step["type"] == "think":
            st.markdown(f"**{i + 1}. THINK:** {step['text'][:300]}")
        elif step["type"] == "answer":
            st.markdown(f"**{i + 1}. ANSWER:** {step['text'][:300]}")


# --- Page ---------------------------------------------------------------

st.set_page_config(page_title="Capstone FAQ Agent", layout="wide")
st.title("Capstone FAQ Agent")
st.caption("One ADK agent: searches the capstone's indexed docs, then answers with citations.")

api_key = os.getenv("GOOGLE_API_KEY")
pinecone_key = os.getenv("PINECONE_API_KEY")

with st.sidebar:
    st.markdown("### Status")
    if api_key:
        st.success("Google API Key")
    else:
        st.error("Google API Key -- not set")
    if pinecone_key:
        st.success("Pinecone")
    else:
        st.warning("Pinecone -- not configured")
    st.markdown("---")
    st.caption(f"Step limit: max {MAX_LLM_CALLS} LLM calls per run")

if not api_key:
    st.error("Set GOOGLE_API_KEY in .env")
    st.stop()

st.markdown("---")
col1, col2, col3 = st.columns(3)
query = None
with col1:
    if st.button("How many remote days are allowed?", use_container_width=True):
        query = "How many remote days are allowed?"
with col2:
    if st.button("What is the mileage rate?", use_container_width=True):
        query = "What is the mileage rate?"
with col3:
    if st.button("What is the parental leave policy?", use_container_width=True):
        query = "What is the parental leave policy?"

custom = st.text_input("Or ask your own question:", placeholder="e.g. How quickly must a lost laptop be reported?")
if st.button("Send", type="primary") and custom.strip():
    query = custom.strip()

if query:
    st.markdown(f"**Question:** {query}")
    with st.spinner("Thinking..."):
        try:
            response, trace = run_agent_sync(faq_agent, query)
            st.session_state["resp"] = response
            st.session_state["trace"] = trace
            st.session_state["q"] = query
        except LlmCallsLimitExceededError:
            st.error(f"Stopped: exceeded the max_llm_calls limit ({MAX_LLM_CALLS}) before reaching an answer.")
        except Exception as e:
            st.error(str(e))

if st.session_state.get("resp"):
    st.markdown("---")
    st.markdown(f"**Question:** {st.session_state.get('q', '')}")
    st.subheader("Answer")
    st.markdown(st.session_state["resp"])
    with st.expander("Agent Trace (Think / Act / Observe)", expanded=True):
        render_trace(st.session_state.get("trace", []))
