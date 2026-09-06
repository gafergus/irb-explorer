"""Two documents parsing at once must both finish.

Each upload queues its own FastAPI BackgroundTask, and Starlette runs a sync
background task in a threadpool -- so adding two documents to a study gives two
concurrent `parse_pdf` calls. Docling's layout model (`rt_detr_v2`) goes
through TorchDynamo on first use, and two threads entering that compile do not
both come out.

Reproduced 2026-09-06 against the real Tulane pair: the consent form finished
in 36.8s while the application thread was still alive at 300s, having parsed in
45s on its own. With the lock both finish, together, in 89s.

This test does not need docling installed and does not parse anything. The
deadlock was in the shared conversion, so what must hold is that `parse_pdf`
serialises that call. A fake converter that notices overlap catches a removed
lock in milliseconds instead of minutes.
"""

from __future__ import annotations

import sys
import threading
import time
import types
from pathlib import Path

import pytest

from parsing import docling_parser


class _OverlapDetectingConverter:
    """Records the most callers that were ever inside `convert` at once."""

    inside = 0
    peak = 0
    guard = threading.Lock()

    def convert(self, _path: str) -> None:
        with _OverlapDetectingConverter.guard:
            _OverlapDetectingConverter.inside += 1
            _OverlapDetectingConverter.peak = max(
                _OverlapDetectingConverter.peak, _OverlapDetectingConverter.inside
            )
        # Long enough that an unserialised second caller lands inside too.
        time.sleep(0.05)
        with _OverlapDetectingConverter.guard:
            _OverlapDetectingConverter.inside -= 1
        raise _Stop


class _Stop(Exception):
    """Ends parse_pdf after the conversion; the rest is not under test."""


@pytest.fixture
def fake_docling(monkeypatch: pytest.MonkeyPatch) -> None:
    """Stand in for docling so this runs without it and without a real parse."""
    _OverlapDetectingConverter.inside = 0
    _OverlapDetectingConverter.peak = 0

    conv_mod = types.ModuleType("docling.document_converter")
    conv_mod.DocumentConverter = _OverlapDetectingConverter  # type: ignore[attr-defined]
    docling_mod = types.ModuleType("docling")

    types_mod = types.ModuleType("docling_core.types.doc")
    for name in ("SectionHeaderItem", "TableItem", "TextItem"):
        setattr(types_mod, name, type(name, (), {}))
    core_mod = types.ModuleType("docling_core")
    core_types_mod = types.ModuleType("docling_core.types")

    monkeypatch.setitem(sys.modules, "docling", docling_mod)
    monkeypatch.setitem(sys.modules, "docling.document_converter", conv_mod)
    monkeypatch.setitem(sys.modules, "docling_core", core_mod)
    monkeypatch.setitem(sys.modules, "docling_core.types", core_types_mod)
    monkeypatch.setitem(sys.modules, "docling_core.types.doc", types_mod)


def test_two_documents_never_convert_at_the_same_time(
    fake_docling: None, tmp_path: Path
) -> None:
    """Delete the `with _DOCLING_LOCK:` in parse_pdf and this fails.

    Without it both threads enter `convert` together and `peak` reaches 2 --
    which in the real parser is the state that never comes back.
    """
    a, b = tmp_path / "a.pdf", tmp_path / "b.pdf"
    a.write_bytes(b"%PDF-1.4\n")
    b.write_bytes(b"%PDF-1.4\n")

    def run(p: Path) -> None:
        with pytest.raises(_Stop):
            docling_parser.parse_pdf(p)

    threads = [threading.Thread(target=run, args=(p,)) for p in (a, b)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=10)

    assert not any(t.is_alive() for t in threads), "a parse thread never finished"
    assert _OverlapDetectingConverter.peak == 1, (
        f"{_OverlapDetectingConverter.peak} conversions overlapped; docling's "
        "layout model deadlocks when two threads enter its torch compile"
    )


def test_the_lock_is_a_real_lock() -> None:
    """Names the thing the test above depends on, so replacing it with a
    no-op object fails here rather than silently passing there."""
    assert isinstance(docling_parser._DOCLING_LOCK, type(threading.Lock()))
