"""
Capstone FAQ Agent -- Session 3 ADK assignment.

One root agent (no router/sub_agents) running a Think -> Act -> Observe loop
over a single tool that searches this capstone's Pinecone-indexed docs
(reuses Session 2's vector_store.query_chunks directly, no HTTP hop).

Patterns copied from ../adk-multi-agent-systems/demo1_routing.py:
  - a single Agent() with model/instruction/tools, no sub_agents
  - the ask() / Runner / InMemorySessionService wiring
Think/Act/Observe event labeling copied from
../adk-multi-agent-systems/streamlit_app.py's run_agent_sync() / render_trace().

Run:
    python faq_agent.py
    python faq_agent.py "How many remote days are allowed per week?"
"""

import asyncio
import sys
from pathlib import Path

from dotenv import load_dotenv
from google.adk.agents import Agent
from google.adk.agents.invocation_context import LlmCallsLimitExceededError
from google.adk.agents.run_config import RunConfig
from google.adk.runners import Runner
from google.adk.sessions import InMemorySessionService
from google.genai import types

from vector_store import query_chunks

load_dotenv(Path(__file__).resolve().parent / ".env")

MODEL = "gemini-3.6-flash"

# Hard ceiling on LLM calls per run -- this is what stops the Think/Act/Observe
# loop from running forever. ADK raises LlmCallsLimitExceededError once the
# count of model calls in a single run exceeds this number.
MAX_LLM_CALLS = 6

# --- Tool ---------------------------------------------------------------
# Real tool: embeds `query` and returns the top-k most similar chunks from
# the same Pinecone index /ask uses (see vector_store.query_chunks).


def search_docs(query: str) -> dict:
    """Search the capstone's indexed documentation for passages relevant to `query`."""
    results = query_chunks(query, top_k=5)
    return {
        "query": query,
        "chunks": [
            {
                "document_id": r["document_id"],
                "source": r["source"],
                "text": r["text"],
                "score": r["score"],
            }
            for r in results
        ],
    }


# --- Agent --------------------------------------------------------------
# One root agent, no sub_agents: the job is one specialist doing a multi-step
# loop (search, judge, maybe search again, answer), not several specialists
# dividing distinct responsibilities -- so no router is needed here.

faq_agent = Agent(
    name="capstone_faq_agent",
    model=MODEL,
    instruction=(
        "You are the FAQ assistant for this capstone's documentation.\n\n"
        "GOAL: answer the user's question using only information returned by "
        "the search_docs tool.\n\n"
        "PROCESS (Think -> Act -> Observe, repeat as needed):\n"
        "1. Think about what to search for.\n"
        "2. Call search_docs with a focused query.\n"
        "3. Observe the returned chunks. If they don't answer the question, "
        "you may call search_docs again once with reformulated terms -- do "
        "not call it more than twice in total.\n"
        "4. Answer using ONLY the retrieved chunks, citing the `source` field "
        "for every factual claim in square brackets, e.g. [doc1_handbook].\n\n"
        "DONE means: you have produced a final answer that either (a) cites a "
        "source for every claim, or (b) explicitly says the docs don't contain "
        "the answer. Never answer from outside knowledge, and never invent a "
        "citation."
    ),
    tools=[search_docs],
)

# --- Runner with Think / Act / Observe logging -------------------------------


async def ask(agent: Agent, message: str) -> str:
    service = InMemorySessionService()
    runner = Runner(agent=agent, app_name="faq_demo", session_service=service)
    session = await service.create_session(app_name="faq_demo", user_id="user1")
    content = types.Content(role="user", parts=[types.Part(text=message)])
    run_config = RunConfig(max_llm_calls=MAX_LLM_CALLS)

    final = "(no response)"
    step = 0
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
            step += 1
            if fc:
                args = dict(fc.args) if fc.args else {}
                print(f"[ACT     step {step}] call {fc.name}({args})")
            elif fr:
                print(f"[OBSERVE step {step}] {fr.name} -> {str(fr.response)[:300]}")
            elif text:
                is_final = event.is_final_response()
                label = "ANSWER" if is_final else "THINK"
                print(f"[{label:7} step {step}] {text}")
                if is_final:
                    final = text
    return final


async def main():
    question = sys.argv[1] if len(sys.argv) > 1 else "How many remote days are allowed per week?"
    print(f"User: {question}\n")
    try:
        answer = await ask(faq_agent, question)
    except LlmCallsLimitExceededError as exc:
        print(f"\nStopped: {exc}")
        return
    print(f"\nFinal answer:\n{answer}")


if __name__ == "__main__":
    asyncio.run(main())
