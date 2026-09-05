.PHONY: install dev test fixtures refresh-corpus refresh-fda-corpus refresh-ohrp-guidance verify-corpus-current check-fedreg verify-brand-current verify-mcp db-upgrade db-revision lint clean

PYTHON ?= python3.12
VENV ?= .venv
PIP := $(VENV)/bin/pip
PY := $(VENV)/bin/python
UVICORN := $(VENV)/bin/uvicorn
PYTEST := $(VENV)/bin/pytest
ALEMBIC := $(VENV)/bin/alembic

# The spaCy model is a real dependency of de-identification, but it is not a
# pip dependency — it installs via spacy's own downloader. Leaving it out meant
# a fresh clone failed nine de-id tests with "No spaCy model available", while
# every machine that had ever run the app looked fine. en_core_web_sm is the
# floor the shipped app falls back to; en_core_web_lg is the preferred model and
# is delivered as an optional ML pack, so it is deliberately NOT installed here.
install:
	test -d $(VENV) || $(PYTHON) -m venv $(VENV)
	$(PIP) install --upgrade pip
	$(PIP) install -e ".[dev]"
	$(PY) -m spacy download en_core_web_sm

dev:
	AUTH_ENABLED=false BOOTSTRAP_ADMIN_EMAIL=dev@local $(UVICORN) app:create_app --factory --reload --host 127.0.0.1 --port 8000 --app-dir src

test:
	PYTHONPATH=src $(PYTEST)

# Run the SAME suite against Postgres. Both backends are supported and both
# must stay green: SQLite ships in the desktop app, Postgres in the Docker
# deployment. Until 2026-08 only SQLite was ever exercised, which hid four real
# bugs — see docs/postgres.md.
PG_TEST_URL ?= postgresql+psycopg://irb:irbtest@localhost:55432/irb_test

pg-up:
	docker run -d --rm --name irb-pg-test 		-e POSTGRES_PASSWORD=irbtest -e POSTGRES_USER=irb -e POSTGRES_DB=irb_test 		-p 55432:5432 postgres:17-alpine
	@echo "waiting for postgres…"
	@for i in $$(seq 1 30); do 		docker exec irb-pg-test pg_isready -U irb -d irb_test >/dev/null 2>&1 && break; 		sleep 1; 	done
	@echo "postgres ready on :55432"

pg-down:
	-docker stop irb-pg-test

test-pg:
	PYTHONPATH=src TEST_DATABASE_URL=$(PG_TEST_URL) REQUIRE_POSTGRES=1 $(PYTEST)

# One command: bring Postgres up, run the suite, tear it down either way.
test-pg-docker: pg-up
	@$(MAKE) test-pg; status=$$?; $(MAKE) pg-down; exit $$status

test-both: test test-pg

fixtures:
	$(PY) scripts/fetch_fixtures.py

refresh-corpus:
	PYTHONPATH=src $(PY) scripts/refresh_corpus.py

# 21 CFR 50 / 56 / 312 / 812 — in scope since SME ask 2.3 (2026-08-15).
# Same refresh-only rule as refresh-corpus: never a runtime path.
refresh-fda-corpus:
	PYTHONPATH=src $(PY) scripts/fetch_fda_corpus.py

# The SME-approved OHRP guidance set. Operator-driven; hhs.gov rejects
# non-browser clients and some networks outright, so this may need running
# from a machine that can reach it.
refresh-ohrp-guidance:
	PYTHONPATH=src $(PY) scripts/fetch_ohrp_guidance.py

verify-corpus-current:
	PYTHONPATH=src $(PY) scripts/verify_corpus_current.py

# Comparison-only: has the Federal Register published anything citing 45 CFR
# 46 / 21 CFR 50 / 21 CFR 56 since the corpus was pinned? Also runs as part
# of verify-corpus-current. Always exits 0 — informational, never failing.
check-fedreg:
	PYTHONPATH=src $(PY) scripts/check_federal_register.py

verify-brand-current:
	PYTHONPATH=src $(PY) scripts/verify_brand_current.py

verify-mcp:
	PYTHONPATH=src $(PY) scripts/verify_mcp.py

# --- Optional ML packs -----------------------------------------------------
# Build a distributable pack archive for THIS machine's platform. Install the
# result via Admin → Components → "Install from file…".
#   make build-ml-pack PACK=docling-parser
list-ml-packs:
	PYTHONPATH=src $(PY) scripts/build_ml_pack.py --list

build-ml-pack:
	PYTHONPATH=src $(PY) scripts/build_ml_pack.py $(PACK)

# Intel (x86_64) pack, cross-built under Rosetta from an Apple Silicon Mac —
# same mechanism as scripts/build_intel_app.sh. Note PyTorch's last macOS
# x86_64 wheel is 2.2.2, so the Intel docling pack pins an older torch.
build-ml-pack-intel:
	PYTHONPATH=src $(PY) scripts/build_ml_pack.py $(PACK) --arch x86_64

# Build + pin url/sha256/size_bytes into corpus/ml_packs.yaml, then print the
# `gh release upload` line. Pinning a checksum is what enables the in-app
# Download button. Run once per platform (arm64 + x86_64).
#   make publish-ml-pack PACK=docling-parser TAG=ml-packs-v1
publish-ml-pack:
	PYTHONPATH=src $(PY) scripts/build_ml_pack.py $(PACK) --release-tag $(TAG)

db-upgrade:
	$(ALEMBIC) -c alembic.ini upgrade head

db-revision:
	$(ALEMBIC) -c alembic.ini revision --autogenerate -m "$(MSG)"

lint:
	$(VENV)/bin/ruff check src tests
	$(VENV)/bin/mypy src

clean:
	rm -rf $(VENV) .pytest_cache .ruff_cache .mypy_cache __pycache__ src/**/__pycache__ tests/**/__pycache__
