"""Fixtures for the module system's tests.

`installed_root()` points at a real user directory on a developer's machine
(`~/Library/Application Support/IRB Explorer/modules` on macOS), so every test
in this package gets its own empty one. Without that, a developer who has
actually installed a module pack would watch "nothing is installed" tests fail
for a reason that has nothing to do with the code under test.
"""

from __future__ import annotations

import textwrap
from collections.abc import Callable
from pathlib import Path

import pytest


@pytest.fixture(autouse=True)
def modules_root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    root = tmp_path / "installed-modules"
    root.mkdir()
    monkeypatch.setenv("MODULES_DIR", str(root))
    return root


@pytest.fixture
def install_fake_module(modules_root: Path) -> Callable[..., Path]:
    """Write a minimal module package into `installed_root()/<id>/`.

    This is the shape a real pack has to take: a package exposing a single
    `DESCRIPTOR`, importing the descriptor types from the host. Nothing about
    the fake is special-cased in the registry.
    """

    def _install(module_id: str, *, display_name: str | None = None) -> Path:
        pkg = modules_root / module_id
        pkg.mkdir(parents=True, exist_ok=True)
        (pkg / "__init__.py").write_text(
            textwrap.dedent(
                f'''
                """A fake installed module, written by tests/modules/conftest.py."""

                from fastapi import APIRouter

                from auth.roles import Module
                from modules import ModuleDescriptor, NavEntry

                DESCRIPTOR = ModuleDescriptor(
                    id=Module("{module_id}"),
                    display_name="{display_name or module_id}",
                    routers=[APIRouter(prefix="/api/{module_id}")],
                    nav=[NavEntry(label="{display_name or module_id}",
                                  path="/{module_id}")],
                )
                '''
            ).lstrip()
        )
        return pkg

    return _install


@pytest.fixture
def fake_installed_module(install_fake_module: Callable[..., Path]) -> Path:
    """Consent, installed but bundled nowhere — the desktop pack case."""
    return install_fake_module("consent")
