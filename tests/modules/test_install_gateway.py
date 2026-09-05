"""One door, enforced the way `record_event` is enforced.

`modules/pack.py::install_module_pack` is the only way a module's code reaches
disk, and that has to be a rule the build checks rather than a sentence in a
docstring — because the failure it prevents is not somebody deciding to skip
verification. It is a second install path, added later, that skips a check the
first one does. The ML-pack installer is the precedent: it destroyed a working
pack before validating its replacement for months, and nothing failed until it
happened to a customer.

The rails are asserted against the source by AST, the same posture
`tests/audit/test_scope.py` and `tests/modules/test_structural_rails.py` take:
they are claims about code that would be wrong silently.

**Fix the offending module when a rail fails. Never the rail** — and never by
adding a file to an allowlist without writing down, beside it, why that file is
a gateway.
"""

from __future__ import annotations

import ast
import pathlib

import pytest

SRC = pathlib.Path(__file__).resolve().parents[2] / "src"

#: The only files in `src/` that may drive archive extraction.
#:
#: `archives.py` IS the machinery — the shared, reviewed implementation of
#: verify → extract → validate → swap. `modules/pack.py` is the module gateway
#: this file exists to protect. `mlpacks/store.py` is the ML-pack gateway, the
#: same shape one product over; it is listed because ML packs predate this rule
#: and have their own tests (`tests/mlpacks/`, `tests/modules/test_pack_
#: safety.py`), not because a second door is acceptable in general.
ARCHIVE_GATEWAYS = {"archives.py", "mlpacks/store.py", "modules/pack.py"}

#: The only file that may put a path on `sys.path` for installed code. ML packs
#: are site-packages-style trees and are activated that way by design.
#: MODULES are deliberately NOT: `registry._load_installed` imports a pack by
#: file location precisely so a pack directory named `consent` cannot claim the
#: top-level name `consent` for the whole process — the same shadowing problem
#: `PYTHONPATH=src` and the `telemetry` rename exist to avoid. A module install
#: that reached for `sys.path` would be undoing that on purpose.
SYS_PATH_CALLERS = {"mlpacks/activate.py", "desktop/main.py"}

#: Names that mean "I am unpacking an archive myself".
_ARCHIVE_NAMES = {"tarfile", "zipfile", "install_archive", "extract", "extractall"}


def _python_files() -> list[pathlib.Path]:
    return [
        path
        for path in sorted(SRC.rglob("*.py"))
        if "egg-info" not in path.parts and "__pycache__" not in path.parts
    ]


def _rel(path: pathlib.Path) -> str:
    return str(path.relative_to(SRC))


def _names_used(tree: ast.AST) -> set[str]:
    """Every bare name, attribute and imported name a module refers to."""
    used: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Name):
            used.add(node.id)
        elif isinstance(node, ast.Attribute):
            used.add(node.attr)
        elif isinstance(node, ast.Import):
            used.update(alias.name.split(".")[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            used.update(alias.name for alias in node.names)
            if node.module:
                used.add(node.module.split(".")[0])
    return used


@pytest.fixture(scope="module")
def parsed() -> list[tuple[str, set[str]]]:
    out = []
    for path in _python_files():
        try:
            tree = ast.parse(path.read_text())
        except SyntaxError:  # pragma: no cover — a broken file fails elsewhere
            continue
        out.append((_rel(path), _names_used(tree)))
    return out


def test_the_rails_have_something_to_check(parsed) -> None:
    """The failure this file was written to avoid is its own vacuity.

    Every rail below is a "no file does X" assertion, and all three pass
    trivially if the scan finds nothing. A rename of `src/` or of the gateway
    would turn three enforced rules into three green tests enforcing nothing.
    """
    names = {rel for rel, _ in parsed}
    assert len(names) > 100, "the source scan found almost nothing"
    assert ARCHIVE_GATEWAYS <= names
    assert SYS_PATH_CALLERS <= names


def test_only_a_gateway_unpacks_an_archive(parsed) -> None:
    """Rail 1. `tarfile`, `zipfile` and `archives.install_archive` are how code
    lands on disk, and a module that reaches for one of them directly is a
    second install path that verifies whatever its author remembered to.

    Mutations, all of which must fail this:
      - `import tarfile` in `src/api/admin/modules.py` and extract there;
      - call `archives.install_archive` from `modules/activation.py`;
      - add a `modules/upgrade.py` that unpacks a pack "just for upgrades".
    """
    offenders = sorted(
        rel
        for rel, names in parsed
        if rel not in ARCHIVE_GATEWAYS and names & _ARCHIVE_NAMES
    )
    assert offenders == [], (
        "a module's code reaches disk through modules/pack.py::"
        f"install_module_pack and nowhere else. Offenders: {offenders}"
    )


def test_only_the_named_bootstraps_put_a_path_on_sys_path(parsed) -> None:
    """Rail 2. Activating code by `sys.path` is the other way an install can
    take effect, and for MODULES it is forbidden outright — `registry.
    _load_installed` imports by file location so a pack cannot claim a
    top-level name for the whole process.

    Mutation: have `modules/pack.py` insert the installed pack directory on
    `sys.path` "so imports work". Discovery stops being the only loader and a
    pack directory named `consent` shadows anything else called that.
    """
    offenders = []
    for path in _python_files():
        rel = _rel(path)
        if rel in SYS_PATH_CALLERS:
            continue
        for node in ast.walk(ast.parse(path.read_text())):
            if (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Attribute)
                and node.func.attr in {"insert", "append"}
                and isinstance(node.func.value, ast.Attribute)
                and node.func.value.attr == "path"
                and isinstance(node.func.value.value, ast.Name)
                and node.func.value.value.id == "sys"
            ):
                offenders.append(rel)
    assert sorted(set(offenders)) == []


def test_only_the_gateway_writes_into_the_modules_directory(parsed) -> None:
    """Rail 3. `installed_root()` is where module code lives, and the files
    that may name it are few enough to list: the gateway that writes packs
    there, the registry that reads them and records a removal, the catalog that
    caches beside them, and the package docstring that explains all three.

    Mutation: add a module that writes a pack directory itself — a migration
    helper, a desktop bootstrap "seeding" a module, a test utility promoted
    into `src/`. It appears here and has to justify itself.
    """
    allowed = {
        "modules/pack.py",  # the gateway
        "modules/registry.py",  # reads packs; writes only the removal marker
        "modules/catalog.py",  # caches the refreshed catalog beside them
        "modules/__init__.py",  # docstring only
    }
    offenders = sorted(
        rel for rel, names in parsed if "installed_root" in names and rel not in allowed
    )
    assert offenders == []


def test_the_gateway_hands_the_pinned_checksum_to_the_verifier() -> None:
    """Rail 4, and the one a behavioural test cannot quite reach: that the pin
    is passed on EVERY path rather than on the URL one.

    `test_a_hand_delivered_archive_is_still_checked_against_a_pin` proves the
    file path verifies today; this proves there is only one call site that
    could stop doing so, and that it passes `spec.sha256` rather than a
    conditional. A reinstall or an upgrade therefore re-verifies by
    construction — there is no branch in which it could not.

    Mutation: `sha256=spec.sha256 if archive is None else ""`. This fails on
    the node type, before any test has to think of the case.
    """
    tree = ast.parse((SRC / "modules" / "pack.py").read_text())
    calls = [
        node
        for node in ast.walk(tree)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id == "install_archive"
    ]
    assert len(calls) == 1, "there must be exactly one call into the verifier"
    pinned = [kw for kw in calls[0].keywords if kw.arg == "sha256"]
    assert len(pinned) == 1
    value = pinned[0].value
    assert isinstance(value, ast.Attribute) and value.attr == "sha256", (
        "the pinned checksum must be passed unconditionally — a conditional "
        "here is how a reinstall stops verifying"
    )
