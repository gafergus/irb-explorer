"""The Intel docling pack, and the three pins that make it possible.

Intel Macs had no docling pack at all. The catalog said so explicitly, on the
grounds that `docling-parse` "has no Intel macOS wheels at any version" — which
was simply not true. It publishes macOS x86_64 cp312 wheels through 4.7.2.

Verified on 2026-08-17 by building the stack under Rosetta and converting a
real PDF end to end: torch 2.2.2 + torchvision 0.17.2 + numpy 1.26.4 +
docling 2.73.1 + docling-parse 4.7.2 on genuine x86_64.

Three constraints fix the version, and each is a measured fact rather than a
guess. These tests pin them so a well-meaning version bump cannot quietly
produce a pack that installs and cannot parse.
"""

from __future__ import annotations

import pathlib

import pytest
import yaml

CATALOG = pathlib.Path(__file__).resolve().parents[2] / "corpus" / "ml_packs.yaml"
BUILDER = (
    pathlib.Path(__file__).resolve().parents[2] / "scripts" / "build_ml_pack.py"
)


def _entries(pack_id: str) -> list[dict]:
    packs = yaml.safe_load(CATALOG.read_text())["packs"]
    return [p for p in packs if p["id"] == pack_id]


def test_intel_macs_get_a_docling_pack() -> None:
    """The gap this closes: Intel had no entry, so the admin UI offered
    nothing — the UI lists only entries matching the running platform."""
    platforms = {p["platform"] for p in _entries("docling-parser")}
    assert "darwin-x86_64" in platforms, "Intel Macs need a docling pack entry"
    assert "darwin-arm64" in platforms


def test_the_intel_pack_pins_the_last_buildable_docling() -> None:
    """docling 2.74.0 raised its floor to `docling-parse>=5.3.2`, and
    docling-parse ships Intel wheels only through 4.7.2. 2.73.1 is therefore
    the newest docling that can be built for Intel at all.

    Raise this only alongside evidence that upstream shipped Intel wheels for
    a newer docling-parse — the ceiling is that C++ extension, not PyTorch.
    """
    (intel,) = [
        p for p in _entries("docling-parser") if p["platform"] == "darwin-x86_64"
    ]
    assert intel["version"] == "2.73.1"


def test_the_recipe_pins_numpy_below_2() -> None:
    """The pin that a smoke test would not catch.

    torch 2.2.2 was compiled against NumPy 1.x. With the NumPy 2.5.x the
    resolver picks by default, torch still imports and `torch.rand(2,2).sum()`
    still works — so an import check passes. `torch.from_numpy` and
    `Tensor.numpy()` raise "Numpy is not available", and docling then fails
    every page with "Unable to create tensor".

    A pack that imports cleanly and parses nothing is the worst artifact this
    build can produce, which is why the pin is asserted rather than trusted.
    """
    source = BUILDER.read_text()
    intel_branch = source.split('if target == "darwin-x86_64":', 1)[1].split(
        "return Recipe(", 1
    )[1][:700]
    assert "numpy<2" in intel_branch, (
        "the Intel docling recipe must bound numpy below 2, or the pack "
        "installs successfully and cannot parse a single page"
    )
    # WHERE the bound lives is the whole lesson. The first build of this pack
    # put it in `preinstall`; the requirements install re-resolved and shipped
    # NumPy 2.5.2 anyway. Only a constraints file survives every pip call.
    assert "constraints=" in intel_branch, (
        "numpy<2 must be a constraint, not a preinstall pin — a preinstall "
        "pin is re-resolved away by the requirements install"
    )
    cons = intel_branch.split("constraints=", 1)[1][:80]
    assert "numpy<2" in cons


def test_the_recipe_pins_docling_parse() -> None:
    """docling 2.73.1 asks for `>=4.7.0,<5.0.0`, but only 4.6.0-4.7.2 publish
    Intel wheels — the declared range is wider than what can install here."""
    source = BUILDER.read_text()
    intel_branch = source.split('if target == "darwin-x86_64":', 1)[1].split(
        "return Recipe(", 1
    )[1][:400]
    assert "docling-parse==4.7.2" in intel_branch


@pytest.mark.parametrize("field", ["url", "sha256"])
def test_the_intel_entry_is_unpublished_like_every_other(field: str) -> None:
    """Packs are built and installed locally; nothing is published yet.
    `sha256` must be filled before any pack URL goes out (CLAUDE.md)."""
    (intel,) = [
        p for p in _entries("docling-parser") if p["platform"] == "darwin-x86_64"
    ]
    assert intel[field] == ""
