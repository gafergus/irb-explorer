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
# Render the declared dependencies to a requirements FILE, one per line.
#
# This used to be `pip install $(python -c "... ' '.join(deps)")`, which
# word-splits on whitespace and therefore destroys any dependency carrying
# an environment marker. `ocrmac>=1.0,<2; sys_platform == 'darwin'` reached
# pip as four separate arguments —
#
#     ocrmac>=1.0,<2;   sys_platform   ==   'darwin'
#
# and the build died with `Invalid requirement: '=='`. The marker is also
# exactly what should have excluded ocrmac (macOS Vision OCR) from this
# Linux image, so the splat broke the mechanism that made it unnecessary.
#
# A requirements file needs no shell quoting and pip evaluates markers
# itself, so both problems go away and stay away.
RUN python - <<'PY'
import pathlib, tomllib

deps = tomllib.loads(pathlib.Path("pyproject.toml").read_text())["project"]["dependencies"]
pathlib.Path("/tmp/requirements.txt").write_text("\n".join(deps) + "\n")
print(f"wrote {len(deps)} dependencies")
PY

# torch + torchvision are installed FIRST from the CPU-only PyTorch index
# so that when docling's transitive `torch` dep resolves later, pip finds
# the CPU build already satisfied and skips the multi-GB CUDA stack
# (cuda-toolkit, nvidia-cublas, nvidia-cudnn, triton, etc.). The runtime
# image doesn't need GPU; document parsing runs on CPU.
RUN pip install --upgrade pip setuptools wheel \
    && pip install --index-url https://download.pytorch.org/whl/cpu \
        torch torchvision \
    && pip install -r /tmp/requirements.txt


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
