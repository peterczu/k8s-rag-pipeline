FROM ghcr.io/astral-sh/uv:python3.13-bookworm-slim

WORKDIR /app

# Dependencies first, so this layer is cached until they change
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project

COPY main.py ./

# Don't run as root
RUN useradd --uid 1000 --no-create-home appuser
USER 1000

EXPOSE 8000

# 0.0.0.0 here means "inside the container"; docker run controls who can reach it
CMD ["/app/.venv/bin/uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8000"]