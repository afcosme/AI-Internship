"""Week 1 demo, extended — /ask with optional web search via the OpenAI Responses API.

Drop-in replacement for main.py. New: send "use_web": true in the request body
and the model can search the internet before answering.

Run: uvicorn main:app --host 127.0.0.1 --port 8000 --reload
Requires a recent openai package: pip install -U openai
"""

import time
from pathlib import Path

from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException
from openai import OpenAI
from pydantic import BaseModel, Field, ValidationError

# Load .env from this folder so the key is found regardless of shell working directory.
_ENV_PATH = Path(__file__).resolve().parent / ".env"
load_dotenv(_ENV_PATH)

app = FastAPI()
client = OpenAI()  # Reads OPENAI_API_KEY from the environment; never hardcode keys.

DEFAULT_MODEL = "gpt-4o"

# Per-1K-token input/output USD. NOTE: web search tool calls are billed separately
# by OpenAI and are NOT included in this estimate.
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
    force_bad: bool = False  # Guardrail demo knob — first attempt breaks schema on purpose.
    model: str | None = None  # Optional override to swap models live.
    use_web: bool = False  # NEW — let the model search the web for current info.


class AskResponse(BaseModel):
    """Typed response so callers always get the same shape back."""

    answer: Answer
    tokens_used: int
    model: str
    latency_ms: int
    cost_usd: float
    used_web_search: bool  # NEW — so callers can see which path answered them.


def compute_cost_usd(model: str, prompt_tokens: int, completion_tokens: int) -> float:
    """Turn real usage into dollars — same prompt, different model, different cost."""

    prices = MODEL_PRICES_PER_1K.get(model, MODEL_PRICES_PER_1K[DEFAULT_MODEL])
    input_per_1k, output_per_1k = prices
    return (prompt_tokens / 1000 * input_per_1k) + (completion_tokens / 1000 * output_per_1k)


def call_model_structured(question: str, model: str) -> tuple[Answer, int, int, int]:
    """No-search path: OpenAI structured output forces exactly the Answer schema."""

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


def call_model_with_search(question: str, model: str) -> tuple[Answer, int, int, int]:
    """
    NEW — web-search path using the Responses API.

    tools=[{"type": "web_search"}] lets the model decide, per question, whether
    to run a live search before answering. text_format=Answer keeps the same
    structured-output guarantee as the no-search path.
    """

    response = client.responses.parse(
        model=model,
        input=question,
        tools=[{"type": "web_search"}],
        text_format=Answer,
    )

    parsed = response.output_parsed
    if parsed is None:
        raise ValueError("Model returned no parseable structured output")

    # Responses API names these input/output instead of prompt/completion.
    usage = response.usage
    total = usage.total_tokens if usage else 0
    prompt_tokens = usage.input_tokens if usage else 0
    completion_tokens = usage.output_tokens if usage else 0
    return parsed, total, prompt_tokens, completion_tokens


def call_model_unsafe(question: str, model: str) -> tuple[Answer, int, int, int]:
    """Guardrail demo path: free-form JSON call, then validate locally."""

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


@app.post("/ask")
def ask(body: AskRequest) -> AskResponse:
    """Answer one question with structured output, guardrails, cost — and optional web search."""

    model = body.model or DEFAULT_MODEL
    last_error: str | None = None

    for attempt in range(2):
        try:
            start = time.perf_counter()

            use_bad_path = body.force_bad and attempt == 0
            if use_bad_path:
                answer, tokens_used, prompt_tokens, completion_tokens = call_model_unsafe(
                    body.question, model
                )
                used_web = False
            elif body.use_web:
                answer, tokens_used, prompt_tokens, completion_tokens = call_model_with_search(
                    body.question, model
                )
                used_web = True
            else:
                answer, tokens_used, prompt_tokens, completion_tokens = call_model_structured(
                    body.question, model
                )
                used_web = False

            latency_ms = int((time.perf_counter() - start) * 1000)
            cost_usd = compute_cost_usd(model, prompt_tokens, completion_tokens)

            return AskResponse(
                answer=answer,
                tokens_used=tokens_used,
                model=model,
                latency_ms=latency_ms,
                cost_usd=round(cost_usd, 6),
                used_web_search=used_web,
            )
        except (ValidationError, ValueError) as exc:
            last_error = str(exc)
            continue

    # Clean failure — never leak a half-parsed response to the client.
    raise HTTPException(
        status_code=502,
        detail=f"Model response failed schema validation after retry: {last_error}",
    )
