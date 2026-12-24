# K8s RAG Pipeline

A self-hosted Retrieval-Augmented Generation (RAG) app that answers questions from my own Kubernetes notes, using local models and a vector database running on my homelab cluster.

Infrastructure manifests: [k8s-rag-infra](https://github.com/peterczu/k8s-rag-infra)

## Architecture

```mermaid
flowchart LR
    subgraph PC[Windows PC]
        I[ingest.py]
        A[FastAPI: main.py]
        O[Ollama: nomic-embed-text, qwen3]
    end
    subgraph K8s[Kubernetes on Proxmox]
        C[cloudflared]
        Q[(Qdrant)]
        V[local-path PVC]
    end
    I --> O
    A --> O
    I -->|HTTPS + API key| CF[Cloudflare]
    A -->|HTTPS + API key| CF
    CF -->|tunnel| C --> Q --> V
```

**Ingest:** Markdown in `docs/` is chunked, embedded and stored in the `k8s_notes` collection.

**Query:** the question is embedded, the closest chunks (up to 5) are retrieved, and Qwen answers from them, streamed as Server-Sent Events.

## Run it

Requirements: [uv](https://docs.astral.sh/uv/), [Ollama](https://ollama.com), and a Qdrant instance (see the infra repo).

```powershell
ollama pull nomic-embed-text
ollama pull qwen3:4b-instruct
uv sync
Copy-Item .env.example .env   # then fill in your values
uv run python ingest.py
uv run uvicorn main:app --host 127.0.0.1 --port 8000
```

Open `http://127.0.0.1:8000/docs` and try `POST /query`:

```json
{"question": "What is a pod?"}
```

## Design decisions

- **Local models:** embedding and generation run on my PC through Ollama.
- **Cloudflare Tunnel:** reaches Qdrant without port forwarding.
- **local-path, not NFS:** Qdrant does not support network file systems. The trade-off is that the data is tied to one node.
- **Repeatable ingest:** IDs are deterministic, and a file's old chunks are deleted before upload.

## Problems I solved

| Symptom | Cause | Fix |
|---|---|---|
| Connection timeout | The client defaulted to port 6333, which Cloudflare does not proxy | Set port 443 |
| 502 on about 4 in 10 requests | A second tunnel connector on Windows could not resolve the cluster service | Stopped and disabled it |
| Data lost on pod replacement | No persistent volume | Added a PVC and checked the point count after a restart |
| Qdrant open to the internet | No authentication | API key from a Kubernetes Secret (no key now returns 401) |

I built this with help from an AI assistant, running and verifying each step on my own cluster.

## Limitations and next steps

- The API has no authentication, so it stays on `127.0.0.1`.
- Deleting a note does not remove its chunks from Qdrant.
- Chunking can split YAML blocks.
- Planned: containerize the API, CI/CD, monitoring, and Qdrant backups to NFS.

## Demo

![Answer from my notes](docs/images/answer.png)
![Question outside my notes](docs/images/declined.png)