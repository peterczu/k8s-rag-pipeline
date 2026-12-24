import os

# Prevent OpenBLAS memory allocation errors on Windows
os.environ["OPENBLAS_NUM_THREADS"] = "1"
os.environ["OMP_NUM_THREADS"] = "1"

import re
import uuid
import requests
from pathlib import Path
from urllib.parse import urlparse
from dotenv import load_dotenv
from qdrant_client import QdrantClient
from qdrant_client.models import (
    Distance, VectorParams, PointStruct,
    Filter, FieldCondition, MatchValue, FilterSelector,
)

# Load environment variables from .env
load_dotenv()

OLLAMA_HOST = os.getenv("OLLAMA_HOST", "http://localhost:11434").rstrip("/")
EMBED_MODEL = "nomic-embed-text"
QDRANT_URL = os.getenv("QDRANT_URL")
QDRANT_API_KEY = os.getenv("QDRANT_API_KEY")  # None if not set
COLLECTION_NAME = "k8s_notes"


def embed(texts, batch_size=10):
    """Embeds document chunks using local Ollama."""
    print(f"🧠 Embedding {len(texts)} chunks via Ollama ({EMBED_MODEL})...")
    session = requests.Session()
    session.trust_env = False  # don't send localhost through a system proxy
    all_embeddings = []
    for i in range(0, len(texts), batch_size):
        # nomic-embed-text expects a task prefix.
        # Use "search_query: " when embedding questions at query time.
        batch = [f"search_document: {t}" for t in texts[i : i + batch_size]]
        r = session.post(
            f"{OLLAMA_HOST}/api/embed",
            json={"model": EMBED_MODEL, "input": batch},
            timeout=300,
        )
        r.raise_for_status()
        all_embeddings.extend(r.json()["embeddings"])
    return all_embeddings


def chunk_markdown(text, max_chars=1500, overlap=200):
    """Splits markdown by headers, then by character limit with overlap."""
    sections = re.split(r"(?=\n#{1,3} )", text)
    result = []
    for sec in sections:
        sec = sec.strip()
        if not sec:
            continue
        if len(sec) <= max_chars:
            result.append(sec)
            continue
        first_line = sec.splitlines()[0]
        header = first_line if first_line.startswith("#") else ""
        # Stop early so the last piece isn't only repeated overlap
        for i in range(0, len(sec) - overlap, max_chars - overlap):
            piece = sec[i : i + max_chars]
            if header and i > 0:
                piece = f"{header} (cont.)\n{piece}"
            result.append(piece)
    return result


def generate_chunk_id(text: str, source_file: str) -> str:
    """Deterministic UUID (Qdrant only accepts UUIDs or unsigned ints)."""
    return str(uuid.uuid5(uuid.NAMESPACE_URL, f"{source_file}:{text}"))


def connect():
    if not QDRANT_URL:
        raise ValueError("QDRANT_URL not found in .env file!")
    url = QDRANT_URL.rstrip("/")
    parsed = urlparse(url)
    # Without an explicit port, qdrant-client would use 6333
    port = parsed.port or (443 if parsed.scheme == "https" else 6333)
    print(f"🚀 Connecting to Qdrant at {url} (port {port})...")
    return QdrantClient(
        url=url,
        port=port,
        api_key=QDRANT_API_KEY,
        timeout=30,
        trust_env=False,  # ignore Windows system proxy settings
    )


def main():
    client = connect()

    # 1. Create collection if it doesn't exist
    if not client.collection_exists(COLLECTION_NAME):
        print(f"📦 Creating collection '{COLLECTION_NAME}'...")
        client.create_collection(
            collection_name=COLLECTION_NAME,
            vectors_config=VectorParams(size=768, distance=Distance.COSINE),
        )
    else:
        print(f"✅ Collection '{COLLECTION_NAME}' already exists.")

    # 2. Process Markdown files
    docs_path = Path("docs")
    if not docs_path.exists():
        docs_path.mkdir()
        print("⚠️ Created empty docs/ folder. Add some .md files here!")
        return

    records = []  # (source_file, chunk)
    for file in docs_path.glob("*.md"):
        chunks = chunk_markdown(file.read_text(encoding="utf-8-sig"))
        print(f"🔪 Chunked '{file.name}' into {len(chunks)} sections.")
        records.extend((file.name, chunk) for chunk in chunks)

    if not records:
        print("⚠️ No chunks found. Add some .md files to the docs/ folder.")
        return

    # 3. Embed the chunks
    embeddings = embed([chunk for _, chunk in records])

    points = [
        PointStruct(
            id=generate_chunk_id(chunk, source),
            vector=vector,
            payload={"text": chunk, "source_file": source},
        )
        for (source, chunk), vector in zip(records, embeddings)
    ]

    # 4. Remove old chunks of these files, so edits don't leave stale copies
    for source in {source for source, _ in records}:
        client.delete(
            collection_name=COLLECTION_NAME,
            points_selector=FilterSelector(
                filter=Filter(must=[
                    FieldCondition(key="source_file", match=MatchValue(value=source))
                ])
            ),
        )

    # 5. Upsert in batches
    print(f"💾 Pushing {len(points)} points to Qdrant via Cloudflare Tunnel...")
    for i in range(0, len(points), 64):
        client.upsert(collection_name=COLLECTION_NAME, points=points[i : i + 64])
    print(f"✅ Successfully upserted {len(points)} points to Qdrant!")


if __name__ == "__main__":
    main()