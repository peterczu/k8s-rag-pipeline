import os
import json
import logging
from typing import Iterator
from urllib.parse import urlparse

import requests
from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from qdrant_client import QdrantClient
from qdrant_client.models import Filter, FieldCondition, MatchValue

load_dotenv()

OLLAMA_HOST = os.getenv("OLLAMA_HOST", "http://localhost:11434").rstrip("/")
EMBED_MODEL = "nomic-embed-text"
CHAT_MODEL = os.getenv("CHAT_MODEL", "qwen3:4b-instruct")
QDRANT_URL = os.getenv("QDRANT_URL", "").rstrip("/")
QDRANT_API_KEY = os.getenv("QDRANT_API_KEY")
COLLECTION_NAME = "k8s_notes"

if not QDRANT_URL:
    raise RuntimeError("QDRANT_URL not found in .env file!")

log = logging.getLogger("uvicorn.error")
app = FastAPI(title="K8s RAG API", version="1.0.0")

# Without an explicit port, qdrant-client would use 6333
parsed = urlparse(QDRANT_URL)
client = QdrantClient(
    url=QDRANT_URL,
    port=parsed.port or (443 if parsed.scheme == "https" else 6333),
    api_key=QDRANT_API_KEY,
    timeout=30,
    trust_env=False,
)

# One session for all Ollama calls, ignoring system proxies
ollama = requests.Session()
ollama.trust_env = False


class QueryRequest(BaseModel):
    question: str = Field(min_length=1, max_length=2000)
    source_filter: str | None = None  # e.g. "k8s-basics.md"


def embed_query(text: str) -> list[float]:
    """Embeds a query with the prefix matching search_document at ingest."""
    r = ollama.post(
        f"{OLLAMA_HOST}/api/embed",
        json={"model": EMBED_MODEL, "input": [f"search_query: {text}"]},
        timeout=120,
    )
    r.raise_for_status()
    return r.json()["embeddings"][0]


def search_knowledge_base(vector: list[float], source_filter: str | None) -> list[dict]:
    """Returns the top 5 chunks from Qdrant."""
    query_filter = None
    if source_filter:
        query_filter = Filter(must=[
            FieldCondition(key="source_file", match=MatchValue(value=source_filter))
        ])

    points = client.query_points(
        collection_name=COLLECTION_NAME,
        query=vector,
        query_filter=query_filter,
        limit=5,
    ).points

    return [
        {"text": p.payload["text"], "source": p.payload["source_file"], "score": p.score}
        for p in points
    ]


def sse(data: dict) -> str:
    return f"data: {json.dumps(data)}\n\n"


def generate_stream(question: str, context: str) -> Iterator[str]:
    """Streams the LLM answer as Server-Sent Events."""
    payload = {
        "model": CHAT_MODEL,
        "stream": True,
        "messages": [
            {
                "role": "system",
                "content": (
                    "You are a Kubernetes DevOps assistant. Answer using ONLY the "
                    "provided context. Include exact commands, IPs and filenames "
                    "from the notes. Cite the source file for each fact. If the "
                    "answer is not in the context, say: 'I cannot find the answer "
                    "in the provided notes.'"
                ),
            },
            {"role": "user", "content": f"Context:\n{context}\n\nQuestion: {question}"},
        ],
    }

    try:
        with ollama.post(f"{OLLAMA_HOST}/api/chat", json=payload,
                         stream=True, timeout=300) as r:
            r.raise_for_status()
            for line in r.iter_lines():
                if not line:
                    continue
                chunk = json.loads(line)
                if "error" in chunk:
                    raise RuntimeError(chunk["error"])
                content = chunk.get("message", {}).get("content")
                if content:
                    yield sse({"text": content})
        yield "data: [DONE]\n\n"
    except Exception:
        log.exception("Generation failed")
        yield sse({"error": "Generation failed. Check the server log."})


# A plain "def" runs in a thread pool, so blocking calls don't freeze the server
@app.post("/query")
def query_endpoint(request: QueryRequest):
    try:
        vector = embed_query(request.question)
        results = search_knowledge_base(vector, request.source_filter)
    except Exception:
        log.exception("Retrieval failed")
        raise HTTPException(status_code=502, detail="Retrieval failed. Check the server log.")

    if not results:
        raise HTTPException(status_code=404, detail="No matching notes found.")

    context = "\n\n---\n\n".join(
        f"[Source: {r['source']} | Score: {r['score']:.3f}]\n{r['text']}"
        for r in results
    )
    return StreamingResponse(
        generate_stream(request.question, context),
        media_type="text/event-stream",
    )


@app.get("/health")
def health_check():
    return {"status": "ok", "collection": COLLECTION_NAME}