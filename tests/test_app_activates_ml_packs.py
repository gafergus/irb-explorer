"""``create_app`` must activate installed ML packs, not just the desktop app.

Pack activation lived only in ``desktop.main.prepare_data_dir``, so every
non-frozen way of running the product — ``make dev``, the Docker image,
``uvicorn app:app`` — booted with the packs installed on disk and none of them
importable. The visible symptom was a knowledge base that ingested documents
and then reported "Search is not available yet", because ``kb.embed`` raises
``EmbeddingUnavailable("installed but not importable")`` in exactly that state.

The activation must be non-fatal: a broken pack directory is a degraded
feature, never a server that will not start.
"""

from __future__ import annotations

import pytest

# Imported at module scope on purpose: ``app.py`` calls ``create_app()`` once at
# import time, and that call would otherwise land inside the first test and be
# counted twice.
import app as app_mod
import mlpacks.activate as activate_mod


def test_create_app_activates_installed_packs(monkeypatch: pytest.MonkeyPatch):
    called: list[bool] = []

    monkeypatch.setattr(
        activate_mod,
        "activate_installed_packs",
        lambda: called.append(True) or [],
    )

    app_mod.create_app()
    assert called == [True]


def test_pack_activation_failure_does_not_block_startup(
    monkeypatch: pytest.MonkeyPatch,
):
    def _boom() -> list[str]:
        raise RuntimeError("pack dir is a symlink to nowhere")

    monkeypatch.setattr(activate_mod, "activate_installed_packs", _boom)

    assert app_mod.create_app() is not None
