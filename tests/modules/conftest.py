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

    ``declared_id`` defaults to ``module_id`` -- the honest pack, filed under
    the id it claims. Passing a different value is what lets a test build the
    dishonest one: a directory named ``irb_review`` whose ``DESCRIPTOR.id`` is
    actually ``Module.CONSENT``. Without this parameter every fake this helper
    ever wrote had `id == directory name` by construction, which is exactly
    why `registry._load_installed`'s mismatch guard had nothing that could
    catch its own removal.

    ``skip_init`` writes the directory with no `__init__.py` at all, for
    exercising the "not even a package" branch.
    """

    def _install(
        module_id: str,
        *,
        display_name: str | None = None,
        declared_id: str | None = None,
        skip_init: bool = False,
    ) -> Path:
        pkg = modules_root / module_id
        pkg.mkdir(parents=True, exist_ok=True)
        if skip_init:
            return pkg
        id_value = declared_id or module_id
        (pkg / "__init__.py").write_text(
            textwrap.dedent(
                f'''
                """A fake installed module, written by tests/modules/conftest.py."""

                from fastapi import APIRouter

                from auth.roles import Module
                from modules import ModuleDescriptor, NavEntry

                DESCRIPTOR = ModuleDescriptor(
                    id=Module("{id_value}"),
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
