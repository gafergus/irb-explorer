# syntax=docker/dockerfile:1.7
#
# IRB Explorer — single image, three stages:
#   1. frontend-builder  — npm ci + vite build → frontend/dist
#   2. python-builder    — pip install into a venv
#   3. runtime           — slim base, non-root user, copies venv + src + dist
#
# Result: `docker run irb-explorer:vX` serves both FastAPI and the React SPA
# from one process. `SERVE_FRONTEND=True` mounts the SPA at /; `/api/*` is
# the JSON surface.

# ─── 1. Frontend builder ───────────────────────────────────────────────────
FROM node:20-alpine AS frontend-builder

WORKDIR /build/frontend
COPY frontend/package.json frontend/package-lock.json* ./
RUN npm ci --include=dev
COPY frontend/ ./
RUN npm run build


# ─── 2. Python builder ─────────────────────────────────────────────────────
FROM python:3.12-slim AS python-builder

ENV PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PIP_NO_CACHE_DIR=1 \
    PYTHONUNBUFFERED=1

# Build deps for psycopg-binary and any wheels that need a compiler.
RUN apt-get update \
    && apt-get install -y --no-install-recommends build-essential \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /build
COPY pyproject.toml ./
COPY README.md ./

RUN python -m venv /opt/venv
ENV PATH="/opt/venv/bin:$PATH"
# Install the project deps via pyproject. We don't install the package
# itself yet — we want only its declared deps cached; src/ is copied in
# the runtime stage so a code change doesn't re-resolve dependencies.
#
# torch + torchvision are installed FIRST from the CPU-only PyTorch index
# so that when docling's transitive `torch` dep resolves later, pip finds
# the CPU build already satisfied and skips the multi-GB CUDA stack
# (cuda-toolkit, nvidia-cublas, nvidia-cudnn, triton, etc.). The runtime
# image doesn't need GPU; document parsing runs on CPU.
RUN pip install --upgrade pip setuptools wheel \
    && pip install --index-url https://download.pytorch.org/whl/cpu \
        torch torchvision \
    && pip install $(python -c "import tomllib,sys; \
        d=tomllib.loads(open('pyproject.toml','rb').read().decode()); \
        print(' '.join(d['project']['dependencies']))")


# ─── 3. Runtime ────────────────────────────────────────────────────────────
FROM python:3.12-slim AS runtime

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PATH="/opt/venv/bin:$PATH" \
    PYTHONPATH="/app/src" \
    SERVE_FRONTEND=True

# Runtime libs only — no compiler needed.
RUN apt-get update \
    && apt-get install -y --no-install-recommends libpq5 ca-certificates \
    && rm -rf /var/lib/apt/lists/* \
    && useradd --create-home --home-dir /home/app --shell /bin/bash --uid 1001 app

COPY --from=python-builder /opt/venv /opt/venv

WORKDIR /app
COPY --chown=app:app src/ ./src/
COPY --chown=app:app alembic/ ./alembic/
COPY --chown=app:app alembic.ini ./
COPY --chown=app:app --from=frontend-builder /build/frontend/dist ./frontend/dist

# Storage volume mount-point (used only when STORAGE_BACKEND=local; S3
# backend doesn't touch this).
RUN mkdir -p /var/lib/irb-explorer/data \
    && chown -R app:app /var/lib/irb-explorer /app

USER app
ENV STORAGE_DIR=/var/lib/irb-explorer/data

EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
    CMD python -c "import urllib.request, sys; \
        sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8000/api/healthz', timeout=3).status==200 else 1)" \
    || exit 1

CMD ["sh", "-c", "alembic upgrade head && uvicorn app:app --host 0.0.0.0 --port 8000"]
