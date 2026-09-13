"""Catalog order is the resolution order, and it has to survive activation.

Packs vendor their own copies of shared dependencies, so when two are
installed the one earlier on `sys.path` decides which version everything sees.
That makes catalog order a real decision -- `docling-parser` is listed first
because its bundled `transformers` carries the tightest pin
(`tokenizers>=0.22.0,<=0.23.0`), and the version it ships satisfies every
other pack as well.

`sys.path.insert(0, d)` in a loop REVERSES that order: each insert goes ahead
of the previous one, so the last pack in the catalog ends up first on the path
and the first ends up last. Observed 2026-09-13 on a real install with docling,
whisper and the embedding pack side by side -- `embed-bge-small` (tokenizers
0.23.1) won, docling's transformers read the metadata, found a version outside
its pin, and every PDF failed to parse with:

    tokenizers>=0.22.0,<=0.23.0 is required for a normal functioning of this
    module, but found tokenizers==0.23.1
"""

from __future__ import annotations

import sys

from mlpacks import activate as activate_module


def test_packs_land_on_sys_path_in_catalog_order(monkeypatch, tmp_path) -> None:
    """First in the catalog must be first on the path, so the pin that is
    hardest to satisfy is the one that wins."""

    class _Spec:
        def __init__(self, ident: str) -> None:
            self.id = ident

    specs = [_Spec("docling-parser"), _Spec("whisper-small-en"), _Spec("embed-bge-small")]
    dirs = {s.id: tmp_path / s.id for s in specs}
    for d in dirs.values():
        d.mkdir()

    monkeypatch.setattr(activate_module, "load_catalog", lambda: specs)
    monkeypatch.setattr(activate_module, "complete_marker", lambda s: _Marker())
    monkeypatch.setattr(activate_module, "pack_dir", lambda s: dirs[s.id])

    original = list(sys.path)
    try:
        activated = activate_module.activate_installed_packs()
        added = [p for p in sys.path if p in {str(v) for v in dirs.values()}]
        assert added == [str(dirs[s.id]) for s in specs], (
            "catalog order decides which vendored dependency wins; reversing it "
            "silently hands resolution to whichever pack happens to be last"
        )
        assert activated == [s.id for s in specs]
    finally:
        sys.path[:] = original


def test_activating_twice_does_not_duplicate_or_reorder(monkeypatch, tmp_path) -> None:
    """Idempotent: a second call must not shuffle what the first decided."""

    class _Spec:
        def __init__(self, ident: str) -> None:
            self.id = ident

    specs = [_Spec("a"), _Spec("b")]
    dirs = {s.id: tmp_path / s.id for s in specs}
    for d in dirs.values():
        d.mkdir()
    monkeypatch.setattr(activate_module, "load_catalog", lambda: specs)
    monkeypatch.setattr(activate_module, "complete_marker", lambda s: _Marker())
    monkeypatch.setattr(activate_module, "pack_dir", lambda s: dirs[s.id])

    original = list(sys.path)
    try:
        activate_module.activate_installed_packs()
        first = list(sys.path)
        activate_module.activate_installed_packs()
        assert sys.path == first
    finally:
        sys.path[:] = original


class _Marker:
    def exists(self) -> bool:
        return True
