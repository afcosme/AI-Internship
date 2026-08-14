"""Pinecone vector store integration — embeddings + index access for RAG.

All config comes from environment variables (see .env.example); nothing here
is hardcoded. Clients connect lazily on first use so importing this module
(or starting the app) never fails just because Pinecone isn't configured yet.

Env vars:
  PINECONE_API_KEY   - required, from the Pinecone console
  PINECONE_INDEX_NAME - required, name of the index to read/write
  PINECONE_CLOUD      - optional, default "aws" (only used if the index must be created)
  PINECONE_REGION     - optional, default "us-east-1"
  EMBEDDING_MODEL     - optional, default "text-embedding-3-small"
  EMBEDDING_DIMENSIONS - optional, default 1536 (must match your Pinecone index's dimension —
                          text-embedding-3-small supports shrinking its output via this param;
                          if the index already exists, this has to match it, not the other way round)
  CHUNK_SIZE          - optional, default 400 (characters, per RecursiveCharacterTextSplitter).
                          800 was the original default but on the Northwind handbook it let
                          adjacent-but-irrelevant paragraphs get chunked together, which beat
                          the actually-correct chunk out of the #1 retrieval spot on a golden
                          question ("how many remote days") — 400 keeps chunks closer to
                          one paragraph/topic and fixed it. Re-check with /debug/retrieve
                          before changing this again.
  CHUNK_OVERLAP       - optional, default 60
  OPENAI_API_KEY      - required, same key main.py already uses
"""

import os
from functools import lru_cache

from langchain_text_splitters import RecursiveCharacterTextSplitter
from openai import OpenAI
from pinecone import Pinecone, ServerlessSpec

EMBEDDING_MODEL = os.getenv("EMBEDDING_MODEL", "text-embedding-3-small")
EMBEDDING_DIMENSIONS = int(os.getenv("EMBEDDING_DIMENSIONS", "1536"))
CHUNK_SIZE = int(os.getenv("CHUNK_SIZE", "400"))
CHUNK_OVERLAP = int(os.getenv("CHUNK_OVERLAP", "60"))

@lru_cache(maxsize=1)
def _openai_client() -> OpenAI:
    return OpenAI()  # reads OPENAI_API_KEY


@lru_cache(maxsize=1)
def _pinecone_client() -> Pinecone:
    return Pinecone(api_key=os.environ["PINECONE_API_KEY"])


@lru_cache(maxsize=1)
def get_index():
    """Connect to the configured Pinecone index, creating it if it doesn't exist yet."""

    pc = _pinecone_client()
    index_name = os.environ["PINECONE_INDEX_NAME"]

    if index_name not in pc.list_indexes().names():
        pc.create_index(
            name=index_name,
            dimension=EMBEDDING_DIMENSIONS,
            metric="cosine",
            spec=ServerlessSpec(
                cloud=os.getenv("PINECONE_CLOUD", "aws"),
                region=os.getenv("PINECONE_REGION", "us-east-1"),
            ),
        )

    return pc.Index(index_name)


def embed_text(text: str) -> list[float]:
    """Embed one string. Used at both ingest and query time so vectors stay comparable."""

    response = _openai_client().embeddings.create(
        model=EMBEDDING_MODEL, input=text, dimensions=EMBEDDING_DIMENSIONS
    )
    return response.data[0].embedding


def chunk_text(text: str) -> list[str]:
    """Split one document's text into overlapping chunks for embedding."""

    splitter = RecursiveCharacterTextSplitter(chunk_size=CHUNK_SIZE, chunk_overlap=CHUNK_OVERLAP)
    return splitter.split_text(text)


def ingest_document(document_id: str, text: str, source: str) -> int:
    """Chunk, embed, and upsert one document. Returns the number of chunks indexed."""

    chunks = chunk_text(text)
    index = get_index()

    vectors = [
        {
            "id": f"{document_id}-{i}",
            "values": embed_text(chunk),
            "metadata": {
                "document_id": document_id,
                "chunk_index": i,
                "source": source,
                # stored so retrieval at query time doesn't need a second lookup
                "text": chunk,
            },
        }
        for i, chunk in enumerate(chunks)
    ]
    index.upsert(vectors=vectors)
    return len(vectors)


def query_chunks(query_text: str, top_k: int = 5) -> list[dict]:
    """Embed a query and return the top-k most similar chunks. Does not call the LLM."""

    index = get_index()
    query_vector = embed_text(query_text)
    result = index.query(vector=query_vector, top_k=top_k, include_metadata=True)

    return [
        {
            "score": match.score,
            "document_id": match.metadata.get("document_id"),
            "chunk_index": match.metadata.get("chunk_index"),
            "source": match.metadata.get("source"),
            "text": match.metadata.get("text"),
        }
        for match in result.matches
    ]


def pinecone_health() -> dict:
    """Confirm Pinecone is reachable and return basic index stats — safe to call anytime."""

    try:
        index = get_index()
        stats = index.describe_index_stats()
        return {
            "ok": True,
            "index_name": os.environ["PINECONE_INDEX_NAME"],
            "embedding_model": EMBEDDING_MODEL,
            "total_vector_count": getattr(stats, "total_vector_count", None),
            "dimension": getattr(stats, "dimension", None),
        }
    except Exception as exc:
        return {"ok": False, "error": str(exc)}
