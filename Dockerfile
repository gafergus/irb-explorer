# syntax=docker/dockerfile:1.7
#
# VIA — single image, three stages:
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
COPY pyproject.toml uv.lock ./
COPY README.md ./

RUN python -m venv /opt/venv
ENV PATH="/opt/venv/bin:$PATH"
# Export the universal lock for this Linux build. ``--frozen`` makes a stale
# pyproject/lock pair a build failure instead of silently re-resolving newer
# packages in production.
RUN pip install --upgrade "pip==26.2" "uv==0.9.8" setuptools wheel \
    && uv export --frozen --no-dev --no-emit-project --no-hashes \
        --output-file /tmp/requirements.txt \
    && grep -E '^(torch|torchvision)==' /tmp/requirements.txt \
        > /tmp/torch-requirements.txt \
    && grep -Ev '^(cuda-|nvidia-|triton==)' /tmp/requirements.txt \
        > /tmp/cpu-requirements.txt

# torch + torchvision are installed FIRST from the CPU-only PyTorch index
# so that when docling's transitive `torch` dep resolves later, pip finds
# the CPU build already satisfied and skips the multi-GB CUDA stack
# (cuda-toolkit, nvidia-cublas, nvidia-cudnn, triton, etc.). The runtime
# image doesn't need GPU; document parsing runs on CPU.
RUN pip install --no-deps --index-url https://download.pytorch.org/whl/cpu \
        -r /tmp/torch-requirements.txt \
    && pip install -r /tmp/cpu-requirements.txt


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
# The pinned regulatory corpus. NOT optional: `resource_root()` resolves to
# /app here, and every review check, jurisdictional gate and letter citation
# loads its text through corpus/loader.py. Without it the image starts and
# serves, then fails on the first check with SectionNotFound — hard
# constraint #1 (no unresolved citations) is unenforceable.
#
# It was missing entirely. Nobody noticed because the image build itself had
# never succeeded, so no one got as far as running a review in a container.
#
# corpus/protocols (test PDFs) is excluded via .dockerignore; what ships is
# 45 CFR 46, 21 CFR 50/56/312/812, the OHRP guidance and the YAML registries.
COPY --chown=app:app corpus/ ./corpus/
COPY --chown=app:app --from=frontend-builder /build/frontend/dist ./frontend/dist

# Storage volume mount-point (used only when STORAGE_BACKEND=local; S3
# backend doesn't touch this).
#
# It is ALSO where installed module packs live. `modules.registry.
# installed_root()` resolves to `$STORAGE_DIR/modules` on Linux, so a pack an
# administrator installs lands inside this directory and survives an image
# update along with everything else here — `docker-compose.yml` already mounts
# `app_storage` at exactly this path.
#
# Deliberately NOT a second `VOLUME` on `.../data/modules`, which is what the
# module plan called for: a nested anonymous volume would be mounted OVER the
# operator's bind or named mount of the parent, so installed packs would land
# somewhere the operator never mounted and disappear on the next `docker
# compose up` that recreated the container. One volume, at the directory the
# deployment already persists.
#
# A BUNDLED module needs none of this. Its code is under /app/src/modules,
# copied above with the rest of `src/`, and `registry.discover()` finds it with
# no installer involved — which is the point of the two delivery routes: an
# image update IS the install.
RUN mkdir -p /var/lib/irb-explorer/data \
    && chown -R app:app /var/lib/irb-explorer /app

USER app
ENV STORAGE_DIR=/var/lib/irb-explorer/data
VOLUME /var/lib/irb-explorer/data

EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
    CMD python -c "import urllib.request, sys; \
        sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8000/api/healthz', timeout=3).status==200 else 1)" \
    || exit 1

CMD ["sh", "-c", "alembic upgrade head && uvicorn app:app --host 0.0.0.0 --port 8000"]
