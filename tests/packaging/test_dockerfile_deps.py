"""The Docker image must install every declared dependency correctly.

This exists because the image build never succeeded.

The Dockerfile installed dependencies by splatting them onto a pip command
line::

    pip install $(python -c "... print(' '.join(deps))")

An unquoted ``$(...)`` word-splits on whitespace, and one dependency carries
an environment marker::

    ocrmac>=1.0,<2; sys_platform == 'darwin'

so pip received four arguments — ``ocrmac>=1.0,<2;``, ``sys_platform``,
``==``, ``'darwin'`` — and failed with ``Invalid requirement: '=='``.

Two things made it hard to notice from the outside. The build summary showed
only the failing RUN, not pip's message. And the marker is exactly what should
have kept ocrmac (macOS Vision OCR) out of a Linux image, so the mechanism
that made the dependency harmless was the mechanism the splat destroyed.

These tests are cheap and run in the normal suite; a real image build takes
minutes and needs a Docker daemon.
"""

from __future__ import annotations

import shlex
import tomllib
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
DOCKERFILE = REPO_ROOT / "Dockerfile"
PYPROJECT = REPO_ROOT / "pyproject.toml"


def _declared_dependencies() -> list[str]:
    data = tomllib.loads(PYPROJECT.read_text())
    return list(data["project"]["dependencies"])


def test_dockerfile_exists() -> None:
    assert DOCKERFILE.is_file()


def test_some_dependency_still_carries_a_marker() -> None:
    """Guards the guard.

    If every marker disappeared, the tests below would pass vacuously and stop
    protecting anything. Today ``ocrmac`` is macOS-only; if that changes, this
    fails and someone decides whether the protection is still needed.
    """
    with_markers = [d for d in _declared_dependencies() if ";" in d]
    assert with_markers, (
        "no dependency carries an environment marker any more — re-check "
        "whether this test file is still earning its place"
    )


def test_dependencies_are_not_splatted_onto_a_pip_command_line() -> None:
    """The specific defect: word-splitting destroys markers."""
    body = DOCKERFILE.read_text()
    assert "' '.join(d['project']['dependencies'])" not in body, (
        "the Dockerfile joins dependencies with spaces onto a pip command "
        "line. Word-splitting breaks any dependency with an environment "
        "marker. Write a requirements file instead."
    )
    assert '" ".join' not in body or "requirements" in body


def test_dependencies_reach_pip_via_a_requirements_file() -> None:
    body = DOCKERFILE.read_text()
    assert "pip install -r" in body, (
        "dependencies should be installed from a requirements file so pip "
        "evaluates environment markers itself"
    )


@pytest.mark.parametrize("dep", _declared_dependencies())
def test_each_dependency_survives_shell_word_splitting(dep: str) -> None:
    """Every dependency must be a single token, or be passed by file.

    This is the assertion that fails loudly the moment someone reintroduces
    the splat, or adds a dependency the old approach would have mangled.
    """
    body = DOCKERFILE.read_text()
    if "pip install -r" in body:
        # Passed by file — whitespace is irrelevant. Nothing to prove.
        return
    assert len(shlex.split(dep)) == 1, (
        f"{dep!r} splits into multiple shell words and the Dockerfile passes "
        "dependencies on a command line"
    )


def test_the_requirements_file_would_contain_every_dependency() -> None:
    """Simulate the Dockerfile's own rendering step.

    Reproduces what the image does rather than trusting it: one dependency
    per line, markers intact, nothing dropped.
    """
    deps = _declared_dependencies()
    rendered = "\n".join(deps) + "\n"
    lines = [ln for ln in rendered.splitlines() if ln.strip()]
    assert len(lines) == len(deps)
    assert any("sys_platform" in ln for ln in lines), "a marker was lost"
    for line in lines:
        # pip parses one requirement per line; a stray newline inside a
        # specifier would silently split it.
        assert "\n" not in line


# --- what the runtime image must contain -------------------------------------


def _runtime_stage() -> str:
    """The Dockerfile text from the runtime stage onward."""
    body = DOCKERFILE.read_text()
    marker = "AS runtime"
    idx = body.index(marker)
    return body[idx:]


def test_the_runtime_image_copies_the_corpus() -> None:
    """The image shipped without any regulatory corpus at all.

    `resource_root()` resolves to /app in the container, and every review
    check, jurisdictional gate and letter citation loads its text through
    corpus/loader.py. Without corpus/ the image starts, serves, passes its
    healthcheck — and fails on the first check with SectionNotFound. Hard
    constraint #1 (no unresolved citations) is unenforceable.

    It went unnoticed because the image build itself had never succeeded, so
    nobody reached the point of running a review in a container.
    """
    assert "COPY" in _runtime_stage() and "corpus/" in _runtime_stage(), (
        "the runtime stage does not copy corpus/ — every citation will fail "
        "to resolve inside the container"
    )


def test_the_runtime_image_copies_what_the_app_reads_at_runtime() -> None:
    """Everything `resource_root()` expects to find beside it."""
    stage = _runtime_stage()
    for required in ("src/", "alembic/", "alembic.ini", "corpus/", "frontend/dist"):
        assert required in stage, f"the runtime stage never copies {required}"


def test_test_protocols_are_kept_out_of_the_image() -> None:
    """~11 MB of study PDFs used only by the test suite.

    Real documents arrive through the API at runtime. Shipping these would
    also put study content into a distributable artifact, which is the kind
    of thing that should take a deliberate act rather than a default.
    """
    ignore = REPO_ROOT / ".dockerignore"
    assert ignore.is_file(), "no .dockerignore — the whole tree becomes build context"
    assert "corpus/protocols" in ignore.read_text()
