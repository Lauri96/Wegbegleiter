# syntax=docker/dockerfile:1
# Baut den Agenten für LiveKit Cloud.
# Aufbau übernommen aus der offiziellen Vorlage livekit-examples/agent-starter-python (MIT-Lizenz).

ARG PYTHON_VERSION=3.13
FROM ghcr.io/astral-sh/uv:python${PYTHON_VERSION}-bookworm-slim AS base

ENV PYTHONUNBUFFERED=1
ENV UV_COMPILE_BYTECODE=1
ENV HF_HOME=/app/.cache/huggingface
ENV TORCH_HOME=/app/.cache/torch

# --- Build: Abhängigkeiten installieren ---
FROM base AS build

RUN apt-get update && apt-get install -y \
    gcc \
    g++ \
    python3-dev \
  && rm -rf /var/lib/apt/lists/*

WORKDIR /app

COPY pyproject.toml uv.lock ./
RUN mkdir -p src

RUN uv sync --locked

# Dateien der Plugins vorab laden, damit der erste Start schneller ist
RUN uv run --module livekit.agents download-files

COPY . .

# --- Laufzeit: ohne Build-Werkzeuge, ohne Root-Rechte ---
FROM base

ARG UID=10001
RUN adduser \
    --disabled-password \
    --gecos "" \
    --home "/app" \
    --shell "/sbin/nologin" \
    --uid "${UID}" \
    appuser

COPY --from=build --chown=appuser:appuser /app /app

WORKDIR /app
USER appuser

CMD ["uv", "run", "src/agent.py", "start"]
