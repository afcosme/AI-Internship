"""Week 1 live demo — five stages in one file, built up live in class."""

import os
import time
from pathlib import Path

from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException
from openai import OpenAI
from pydantic import BaseModel, Field, ValidationError

from vector_store import ingest_document, pinecone_health, query_chunks

# Load .env from this folder so the key is found regardless of shell working directory.
_ENV_PATH = Path(__file__).resolve().parent / ".env"
load_dotenv(_ENV_PATH)

# Reuse one client so TLS handshakes are not repeated on every request.
app = FastAPI()
client = OpenAI()  # Reads OPENAI_API_KEY from the environment; never hardcode keys.

# Stage 4 default — strong general model; swap at request time for the live demo.
DEFAULT_MODEL = "gpt-4o"

# Session 2 RAG — how many chunks to retrieve per question.
RAG_TOP_K = int(os.getenv("RAG_TOP_K", "5"))

# Stage 5 — per-1K-token input/output USD (derived from OpenAI list prices).
MODEL_PRICES_PER_1K: dict[str, tuple[float, float]] = {
    "gpt-4o": (0.0025, 0.01),
    "gpt-4o-mini": (0.00015, 0.0006),
    "o3-mini": (0.0011, 0.0044),
}


class Answer(BaseModel):
    """Structured model output — this is what turns a chatbot into a component."""

    answer: str
    confidence: float = Field(ge=0.0, le=1.0)
    sources_needed: bool


class AskRequest(BaseModel):
    """Typed request body so bad input is rejected before we spend tokens."""

    question: str
    force_bad: bool = False  # Stage 3 demo knob — first attempt breaks schema on purpose.
    model: str | None = None  # Stage 4 — optional override to swap models live.


class AskResponse(BaseModel):
    """Typed response so callers always get the same shape back."""

    answer: Answer
    tokens_used: int
    model: str
    latency_ms: int
    cost_usd: float
    retrieved_chunk_ids: list[str]


class IngestRequest(BaseModel):
    """Typed request body for /ingest — one document per call."""

    document_id: str
    text: str
    metadata: dict = Field(default_factory=dict)  # e.g. {"source": "doc1_handbook.txt"}


class IngestResponse(BaseModel):
    """Typed response so callers always get the same shape back."""

    document_id: str
    chunks_indexed: int
    status: str


def compute_cost_usd(model: str, prompt_tokens: int, completion_tokens: int) -> float:
    """Turn real usage into dollars — same prompt, different model, different cost."""

    prices = MODEL_PRICES_PER_1K.get(model, MODEL_PRICES_PER_1K[DEFAULT_MODEL])
    input_per_1k, output_per_1k = prices
    return (prompt_tokens / 1000 * input_per_1k) + (completion_tokens / 1000 * output_per_1k)


def build_grounding_prompt(question: str, chunks: list[dict]) -> str:
    """
    Session 2 RAG: wrap the question in retrieved context so generation can only
    draw on what was actually retrieved, not the model's own training knowledge.
    """

    if chunks:
        context = "\n\n".join(f"[{c['document_id']}] {c['text']}" for c in chunks)
    else:
        context = "(no relevant context was retrieved)"

    return (
        "Answer the question using ONLY the context below. Do not use outside "
        "knowledge, even if you already know the answer.\n\n"
        "Rules:\n"
        "- Base every statement strictly on the context; never invent facts.\n"
        "- Cite the source document_id in square brackets after each fact you use, "
        'e.g. "Remote work is capped at three days per week [doc1_handbook]."\n'
        "- If the context does not contain enough information to answer, say so "
        "explicitly instead of guessing, and do not include any citations in that "
        "case — a refusal has no facts to attribute.\n\n"
        f"Context:\n{context}\n\n"
        f"Question: {question}"
    )


def call_model_structured(question: str, model: str) -> tuple[Answer, int, int, int]:
    """
    Stage 2 center: OpenAI structured output forces exactly the Answer schema.
    Returns parsed answer plus token counts from billing metadata.
    """

    completion = client.chat.completions.parse(
        model=model,
        messages=[{"role": "user", "content": question}],
        response_format=Answer,
    )

    parsed = completion.choices[0].message.parsed
    if parsed is None:
        raise ValueError("Model returned no parseable structured output")

    usage = completion.usage
    total = usage.total_tokens if usage else 0
    prompt_tokens = usage.prompt_tokens if usage else 0
    completion_tokens = usage.completion_tokens if usage else 0
    return parsed, total, prompt_tokens, completion_tokens


def call_model_unsafe(question: str, model: str) -> tuple[Answer, int, int, int]:
    """
    Stage 3 demo path: free-form JSON call, then validate locally.
    The bad instruction makes confidence a string so Pydantic rejects it reliably.
    """

    completion = client.chat.completions.create(
        model=model,
        messages=[
            {
                "role": "user",
                "content": (
                    f"{question}\n\n"
                    "Reply with ONLY a JSON object using keys answer, confidence, sources_needed. "
                    "Set confidence to the string 'very high' (not a number)."
                ),
            }
        ],
    )

    raw = completion.choices[0].message.content or ""
    # Guardrail: refuse malformed output instead of passing it through to clients.
    answer = Answer.model_validate_json(raw)

    usage = completion.usage
    total = usage.total_tokens if usage else 0
    prompt_tokens = usage.prompt_tokens if usage else 0
    completion_tokens = usage.completion_tokens if usage else 0
    return answer, total, prompt_tokens, completion_tokens


@app.get("/health/pinecone")
def health_pinecone() -> dict:
    """Debug endpoint — confirms Pinecone is reachable without touching /ask."""

    return pinecone_health()


@app.post("/ingest")
def ingest(body: IngestRequest) -> IngestResponse:
    """
    Chunk, embed, and upsert one document into Pinecone.

    curl -s -X POST http://127.0.0.1:8000/ingest \
      -H "Content-Type: application/json" \
      -d '{
            "document_id": "doc1_handbook",
            "text": "Employees may work remotely up to 3 days per week...",
            "metadata": {"source": "doc1_handbook.txt"}
          }'
    """

    if not body.document_id.strip():
        raise HTTPException(status_code=400, detail="document_id must not be empty")
    if not body.text.strip():
        raise HTTPException(status_code=400, detail="text must not be empty")

    source = body.metadata.get("source", body.document_id)
    chunks_indexed = ingest_document(body.document_id, body.text, source)

    return IngestResponse(
        document_id=body.document_id,
        chunks_indexed=chunks_indexed,
        status="ok",
    )


@app.get("/debug/retrieve")
def debug_retrieve(q: str, top_k: int = 5) -> dict:
    """
    Debug endpoint — embeds q and returns the top-k most similar chunks. Does NOT call the LLM;
    use this to verify retrieval quality before /ask does anything with the results.

    curl -s "http://127.0.0.1:8000/debug/retrieve?q=How+many+remote+days+are+allowed%3F"
    """

    if not q.strip():
        raise HTTPException(status_code=400, detail="q must not be empty")

    return {"query": q, "results": query_chunks(q, top_k=top_k)}


@app.post("/ask")
def ask(body: AskRequest) -> AskResponse:
    """Answer one question with structured output, guardrails, and cost visibility."""

    model = body.model or DEFAULT_MODEL
    last_error: str | None = None

    # Session 2: retrieve context once per request, then generate against it below.
    retrieved = query_chunks(body.question, top_k=RAG_TOP_K)
    retrieved_chunk_ids = [f"{c['document_id']}-{c['chunk_index']}" for c in retrieved]
    grounded_prompt = build_grounding_prompt(body.question, retrieved)

    # Stage 3: one retry keeps the logic legible while still protecting callers.
    for attempt in range(2):
        try:
            start = time.perf_counter()

            # First attempt with force_bad uses the unsafe path; retry uses structured output.
            use_bad_path = body.force_bad and attempt == 0
            if use_bad_path:
                answer, tokens_used, prompt_tokens, completion_tokens = call_model_unsafe(
                    grounded_prompt, model
                )
            else:
                answer, tokens_used, prompt_tokens, completion_tokens = call_model_structured(
                    grounded_prompt, model
                )

            latency_ms = int((time.perf_counter() - start) * 1000)
            cost_usd = compute_cost_usd(model, prompt_tokens, completion_tokens)

            return AskResponse(
                answer=answer,
                tokens_used=tokens_used,
                model=model,
                latency_ms=latency_ms,
                cost_usd=round(cost_usd, 6),
                retrieved_chunk_ids=retrieved_chunk_ids,
            )
        except (ValidationError, ValueError) as exc:
            last_error = str(exc)
            continue

    # Clean failure — never leak a half-parsed response to the client.
    raise HTTPException(
        status_code=502,
        detail=f"Model response failed schema validation after retry: {last_error}",
    )
