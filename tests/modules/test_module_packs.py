"""Getting a module's code onto the machine, and refusing to.

A module pack is executable application code with its own alembic chain, so
every rule the ML-pack installer earned the hard way has to hold here too — and
harder. These tests are written against the seams that would fail QUIETLY: an
unpinned URL install (which looks like a working feature until somebody
intercepts a download), a wrapper directory (which installs "successfully" and
is then invisible), and a rejected archive destroying a working install (which
`tests/modules/test_pack_safety.py` records as a real incident on the ML side).
"""

from __future__ import annotations

import io
import tarfile
import zipfile
from pathlib import Path

import pytest

from archives import ArchiveError
from auth.roles import Module
from modules import pack
from modules.entitlement import is_enabled

#: The chain a pack ships: version scripts only, one root revision.
_C001 = '''
"""consent_documents.

Revision ID: c001
Revises:
"""

import sqlalchemy as sa

from alembic import op

revision = "c001"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "consent_documents",
        sa.Column("id", sa.String(), primary_key=True),
        sa.Column("title", sa.String(), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("consent_documents")
'''

_INIT = '''
"""A module pack, built by tests/modules/test_module_packs.py."""

from pathlib import Path

from fastapi import APIRouter

from auth.roles import Module
from modules import ModuleDescriptor, NavEntry

MARKER = "{marker}"

DESCRIPTOR = ModuleDescriptor(
    id=Module("consent"),
    display_name="Consent",
    routers=[APIRouter(prefix="/api/consent")],
    nav=[NavEntry(label="Consent", path="/consent")],
    migrations_dir=Path(__file__).resolve().parent / "migrations",
)
'''


def _pack_tree(root: Path, *, marker: str = "v1", migrations: bool = True) -> Path:
    """The pack layout, written out: `__init__.py` at the root plus its own
    `migrations/` holding version scripts and nothing else."""
    root.mkdir(parents=True, exist_ok=True)
    (root / "__init__.py").write_text(_INIT.format(marker=marker).lstrip())
    if migrations:
        (root / "migrations").mkdir(exist_ok=True)
        (root / "migrations" / "c001.py").write_text(_C001.lstrip())
    return root


def _targz(tmp_path: Path, tree: Path, *, name: str, wrap: bool = False) -> Path:
    """Archive the CONTENTS of ``tree`` — or, with ``wrap``, the directory
    itself, which is the `tar -czf pack.tgz consent/` mistake."""
    archive = tmp_path / name
    with tarfile.open(archive, "w:gz") as tar:
        if wrap:
            tar.add(tree, arcname="consent-0.1.0")
        else:
            for child in sorted(tree.iterdir()):
                tar.add(child, arcname=child.name)
    return archive


class _Served:
    """The bytes a catalog URL hands back, read in chunks like a real one.

    A file-like standing in for `urllib.request.urlopen`'s response, because
    the download is now streamed with a cap rather than handed to
    `urlretrieve` — and a cap that is only ever given a whole small file is a
    cap no test has watched work.
    """

    def __init__(self, payload: bytes) -> None:
        self._buffer = io.BytesIO(payload)

    def read(self, size: int = -1) -> bytes:
        return self._buffer.read(size)

    def __enter__(self) -> _Served:
        return self

    def __exit__(self, *exc: object) -> bool:
        return False


def _serving(monkeypatch, payload: bytes) -> None:
    monkeypatch.setattr("urllib.request.urlopen", lambda url, **kw: _Served(payload))


@pytest.fixture
def spec():
    from modules.catalog import ModulePackSpec

    return ModulePackSpec(id="consent", name="Consent", version="0.2.0")


@pytest.fixture
def good_archive(tmp_path: Path, spec) -> Path:
    return _targz(tmp_path, _pack_tree(tmp_path / "build"), name="consent.tar.gz")


@pytest.fixture
def consent_not_bundled(monkeypatch: pytest.MonkeyPatch) -> None:
    """Stop the release's own Consent from winning discovery.

    Bundled beats installed, deliberately and permanently (see
    `registry.discover`), so an installed pack for a bundled id can never be
    observed otherwise — and every install test would be asserting against the
    bundled copy while believing it had installed something.
    """
    from modules.registry import _bundled_descriptors as real

    monkeypatch.setattr(
        "modules.registry._bundled_descriptors",
        lambda: {m: d for m, d in real().items() if m is not Module.CONSENT},
    )


# --- the pack layout ---------------------------------------------------------


def test_a_pack_installs_where_the_registry_looks_for_it(
    spec, good_archive, consent_not_bundled
) -> None:
    """The whole contract between the pack format and discovery: the archive
    holds the CONTENTS of a package directory, and it lands at
    `installed_root()/<module id>/`, which is what `_load_installed` imports.

    Mutation: extract to a version-scoped directory (as ML packs do, since they
    go on `sys.path`). Nothing is discovered, and the module reads as absent
    right after a successful install.
    """
    from modules.registry import discover

    pack.install_module_pack(spec, archive=good_archive)
    assert (pack.pack_dir("consent") / "__init__.py").is_file()
    assert Module.CONSENT in discover()


def test_a_wrapped_archive_is_lifted_rather_than_installed_one_level_deep(
    spec, tmp_path, consent_not_bundled
) -> None:
    """`tar -czf pack.tgz consent/` is what somebody building a pack by hand
    actually types. Without the lift the pack installs "successfully" and is
    then import-invisible, which is the worst possible failure: a green install
    and an absent module.

    Mutation: drop the `flatten_single_wrapper` call from
    `verify_module_layout`. This raises instead — which is itself an
    improvement on silence, and still not what the admin needs.
    """
    from modules.registry import discover

    archive = _targz(tmp_path, _pack_tree(tmp_path / "build"), name="w.tgz", wrap=True)
    pack.install_module_pack(spec, archive=archive)
    assert (pack.pack_dir("consent") / "__init__.py").is_file()
    assert Module.CONSENT in discover()


def test_an_archive_that_is_not_a_module_package_is_refused(spec, tmp_path) -> None:
    """No `__init__.py` at the root means it is not a package, so nothing could
    ever import it. Refused at install rather than discovered as "absent"
    later, because those two look identical on the screen.

    Mutation: return without raising when `__init__.py` is missing. The pack
    installs and the module silently never appears.
    """
    junk = tmp_path / "junk"
    junk.mkdir()
    (junk / "readme.txt").write_text("hello")
    archive = _targz(tmp_path, junk, name="junk.tar.gz")
    with pytest.raises(ArchiveError, match="__init__.py"):
        pack.install_module_pack(spec, archive=archive)
    assert not pack.is_pack_installed("consent")


def test_a_pack_carrying_its_own_alembic_env_is_refused(spec, tmp_path) -> None:
    """`test_structural_rails.py` asserts this for the modules in the source
    tree, where a reviewer is watching. This is the same rule for the ones that
    arrive at runtime, where nobody is: `modules/migrate.py` hands a module's
    env a live connection, so a pack's own `env.py` could stamp the CORE
    chain's `alembic_version` with whatever it liked.

    Mutation: delete the `FORBIDDEN_MIGRATION_FILES` loop. The pack installs
    and the next activation runs the pack's env against core's database.
    """
    tree = _pack_tree(tmp_path / "build")
    (tree / "migrations" / "env.py").write_text("# I would like a connection\n")
    archive = _targz(tmp_path, tree, name="evil.tar.gz")
    with pytest.raises(ArchiveError, match="env.py"):
        pack.install_module_pack(spec, archive=archive)
    assert not pack.is_pack_installed("consent")


def test_a_zip_pack_installs_too(spec, tmp_path, consent_not_bundled) -> None:
    """Finder's right-click → Compress produces a zip, and an administrator
    building an offline pack reaches for whatever is closest."""
    from modules.registry import discover

    tree = _pack_tree(tmp_path / "build")
    archive = tmp_path / "consent.zip"
    with zipfile.ZipFile(archive, "w") as zf:
        for path in sorted(tree.rglob("*")):
            zf.write(path, path.relative_to(tree))
    pack.install_module_pack(spec, archive=archive)
    assert Module.CONSENT in discover()


# --- checksums and the network ----------------------------------------------


def test_a_url_install_without_a_pinned_checksum_is_refused(spec, tmp_path) -> None:
    """The supply-chain rule, and the reason this reuses the ML-pack machinery
    rather than paralleling it: a module is executable code, so an unpinned URL
    install is arbitrary code execution against the institution's own install.

    Mutation: drop the `if not spec.sha256` guard. The download proceeds and
    whatever answered the URL is imported at the next boot.
    """
    spec.url = "https://packs.example.test/consent.tar.gz"
    spec.sha256 = ""
    with pytest.raises(ArchiveError, match="pinned sha256"):
        pack.install_module_pack(spec)
    assert not pack.is_pack_installed("consent")


def test_a_url_install_with_a_matching_checksum_succeeds(
    spec, tmp_path, monkeypatch, consent_not_bundled
) -> None:
    from archives import sha256_of
    from modules.registry import discover

    archive = _targz(tmp_path, _pack_tree(tmp_path / "build"), name="c.tar.gz")
    spec.url = "https://packs.example.test/consent.tar.gz"
    spec.sha256 = sha256_of(archive)
    _serving(monkeypatch, archive.read_bytes())
    pack.install_module_pack(spec)
    assert Module.CONSENT in discover()


def test_a_url_install_with_a_wrong_checksum_installs_nothing(
    spec, tmp_path, monkeypatch
) -> None:
    """The pin has to be CHECKED, not merely required. Without this test the
    guard above passes for an implementation that demands a sha256 and never
    compares it — which is the failure that looks most like working software.
    """
    archive = _targz(tmp_path, _pack_tree(tmp_path / "build"), name="c.tar.gz")
    spec.url = "https://packs.example.test/consent.tar.gz"
    spec.sha256 = "0" * 64
    _serving(monkeypatch, archive.read_bytes())
    with pytest.raises(ArchiveError, match="checksum mismatch"):
        pack.install_module_pack(spec)
    assert not pack.is_pack_installed("consent")


def test_a_download_bigger_than_the_cap_is_refused_before_it_fills_the_disk(
    spec, tmp_path, monkeypatch, consent_not_bundled
) -> None:
    """The checksum cannot save the disk: it is computed from a file that has
    already been written. A URL that streams forever therefore fills the
    machine running the institution's reviews BEFORE anything gets to verify
    anything, and the pin the catalog publishes never gets a look in.

    Mutation: drop the cap from `pack._fetch_capped` (or check
    `Content-Length` instead of what was actually written — a hostile server
    is free to understate that header). The refusal disappears, and so does
    the scratch file: this test asserts both, because a cap that gives up
    while leaving a half-gigabyte temp file behind has only moved the problem.
    """
    import tempfile

    scratch = tmp_path / "scratch"
    scratch.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(scratch))
    monkeypatch.setattr(pack, "MAX_PACK_BYTES", 4096)

    spec.url = "https://packs.example.test/consent.tar.gz"
    spec.sha256 = "0" * 64
    _serving(monkeypatch, b"x" * 40_000)

    with pytest.raises(ArchiveError, match="larger than"):
        pack.install_module_pack(spec)
    assert not pack.is_pack_installed("consent")
    assert list(scratch.iterdir()) == []


def test_a_hand_delivered_archive_is_still_checked_against_a_pin(
    spec, tmp_path
) -> None:
    """The unpinned allowance is about the NETWORK, not about the checksum. An
    archive that disagrees with the published one is worth refusing whichever
    door it came through.

    Mutation: pass `sha256=""` from `install_from_file`. An admin can then
    hand-install a tampered copy of a pack the catalog pins.
    """
    archive = _targz(tmp_path, _pack_tree(tmp_path / "build"), name="c.tar.gz")
    spec.sha256 = "0" * 64
    with pytest.raises(ArchiveError, match="checksum mismatch"):
        pack.install_module_pack(spec, archive=archive)


def test_a_rejected_archive_leaves_the_working_install_alone(
    spec, tmp_path, consent_not_bundled
) -> None:
    """The ML-pack incident, at the module layer, where the cost is a customer
    losing the product rather than a parser.

    Mutation: revert `archives.install_archive` to destroy-then-extract. The
    working pack is deleted by a failed install of a bad file.
    """
    pack.install_module_pack(spec, archive=_targz(tmp_path, _pack_tree(tmp_path / "b1"), name="a.tgz"))
    assert pack.is_pack_installed("consent")

    not_an_archive = tmp_path / "notes.json.gz"
    not_an_archive.write_bytes(b'{"nope": 1}')
    with pytest.raises(ArchiveError):
        pack.install_module_pack(spec, archive=not_an_archive)

    assert pack.is_pack_installed("consent")
    assert "MARKER" in (pack.pack_dir("consent") / "__init__.py").read_text()


def test_a_successful_reinstall_actually_replaces_the_tree(
    spec, tmp_path, consent_not_bundled
) -> None:
    """Validate-before-replace must not turn into never-replace."""
    pack.install_module_pack(
        spec,
        archive=_targz(tmp_path, _pack_tree(tmp_path / "b1", marker="v1"), name="a.tgz"),
    )
    pack.install_module_pack(
        spec,
        archive=_targz(tmp_path, _pack_tree(tmp_path / "b2", marker="v2"), name="b.tgz"),
    )
    assert 'MARKER = "v2"' in (pack.pack_dir("consent") / "__init__.py").read_text()


def test_a_reinstall_verifies_again_rather_than_trusting_the_last_one(
    spec, tmp_path, consent_not_bundled
) -> None:
    """Verification is per install, not per module and not per version. The
    tempting optimisation — "we already verified 0.2.0, skip it" — is how a
    tampered upgrade rides in behind a version string that matched.

    Mutation: have the gateway return early when `is_pack_installed(spec.id)`
    and the version is unchanged. The second install below then succeeds
    silently and the working tree is whatever the second archive contained.
    """
    from archives import sha256_of

    first = _targz(tmp_path, _pack_tree(tmp_path / "b1", marker="v1"), name="a.tgz")
    spec.sha256 = sha256_of(first)
    pack.install_module_pack(spec, archive=first)

    tampered = _targz(tmp_path, _pack_tree(tmp_path / "b2", marker="v2"), name="b.tgz")
    with pytest.raises(ArchiveError, match="checksum mismatch"):
        pack.install_module_pack(spec, archive=tampered)
    assert 'MARKER = "v1"' in (pack.pack_dir("consent") / "__init__.py").read_text()


# --- the endpoint, and the ordering it must keep -----------------------------


def _upload(client, archive: Path, module_id: str = "consent"):
    with open(archive, "rb") as fh:
        return client.post(
            f"/api/admin/modules/{module_id}/install-file",
            files={"file": (archive.name, fh, "application/gzip")},
        )


def test_installing_from_a_file_installs_migrates_then_entitles(
    client_factory, seeded_users, good_archive, consent_not_bundled, db_engine
) -> None:
    """The ordering `activation.py` exists to enforce, exercised end to end
    through the endpoint an administrator actually uses.

    Mutation: have the endpoint flip entitlement before running the module's
    migrations. `consent_documents` would not exist yet while `enabled` was
    already True — the state the ordering exists to make unreachable.
    """
    import sqlalchemy as sa

    client = client_factory(is_system_admin=True)
    response = _upload(client, good_archive)

    assert response.status_code == 200, response.text
    assert response.json()["state"]["enabled"] is True
    assert response.json()["state"]["installed"] is True
    assert "consent_documents" in sa.inspect(db_engine).get_table_names()


def test_an_upload_bigger_than_the_cap_is_refused_before_it_fills_the_disk(
    client_factory, seeded_users, tmp_path, monkeypatch, consent_not_bundled
) -> None:
    """The URL path has capped since it was written; this door had nothing.

    `pack.py`'s own reasoning applies identically here — a checksum is
    computed from a file already on the disk, so it cannot refuse the bytes
    that filled it — and it applies MORE here, not less: this is the one door
    where an UNPINNED archive is allowed at all, and `UploadFile` spools to
    disk before the route body ever runs. FastAPI imposes no limit of its own,
    so a plain `copyfileobj` wrote whatever was sent.

    Mutation: put `shutil.copyfileobj(file.file, tmp)` back. The oversized
    upload lands, `install_module_pack` rejects it for being an unrecognised
    archive rather than for its size, and the disk it took is gone either way
    — so this asserts the scratch file too, not just the status code.
    """
    import tempfile as _tempfile

    scratch = tmp_path / "scratch"
    scratch.mkdir()
    monkeypatch.setattr(_tempfile, "tempdir", str(scratch))
    monkeypatch.setattr(pack, "MAX_PACK_BYTES", 4096)

    oversized = tmp_path / "big.tar.gz"
    oversized.write_bytes(b"x" * 40_000)

    client = client_factory(is_system_admin=True)
    response = _upload(client, oversized)

    assert response.status_code == 422, response.text
    assert "larger than" in response.json()["detail"]
    assert not pack.is_pack_installed("consent")
    assert list(scratch.iterdir()) == []


def test_a_bad_archive_is_422_and_entitles_nothing(
    client_factory, seeded_users, tmp_path
) -> None:
    """A rejected upload must not leave the module switched on — and must not
    be a 500 either, because "unrecognised archive" is the administrator's
    mistake and they need to read it.

    Mutation: let `ArchiveError` escape the endpoint. FastAPI answers 500 and
    the message is in a log the admin cannot see.
    """
    bad = tmp_path / "nope.tar.gz"
    bad.write_bytes(b"not an archive")
    client = client_factory(is_system_admin=True)
    response = _upload(client, bad)
    assert response.status_code == 422
    assert is_enabled(Module.CONSENT) is False


def test_a_failed_install_is_audited_and_records_no_install(
    client_factory, seeded_users, tmp_path
) -> None:
    """A refusal is not an act. Mutation: record `module.installed` before the
    archive is validated, and the trail claims code that was never written."""
    from db.models import AuditEvent
    from db.session import SessionLocal

    bad = tmp_path / "nope.tar.gz"
    bad.write_bytes(b"not an archive")
    client = client_factory(is_system_admin=True)
    _upload(client, bad)

    with SessionLocal() as session:
        types = [e.event_type for e in session.query(AuditEvent).all()]
    assert "module.install_failed" in types
    assert "module.installed" not in types


def test_installing_a_module_this_release_cannot_run_is_a_404(
    client_factory, seeded_users, good_archive, extra_catalog_module
) -> None:
    """Listed for sale, and not installable here. The catalog can name a module
    a later release will carry; this one cannot mount it, so there is no
    resource at that path.

    Mutation: drop `_module_or_404` from the install endpoints. The archive is
    extracted into the data dir under a name `registry` will then warn about
    and skip forever.
    """
    client = client_factory(is_system_admin=True)
    assert _upload(client, good_archive, "billing").status_code == 404


def test_installing_an_older_version_refuses_before_the_pack_lands(
    client_factory, seeded_users, good_archive, consent_not_bundled, monkeypatch
) -> None:
    """The downgrade guard has to run before the code is written, not only
    before the switch is flipped.

    `activate` refuses a downgrade — but it runs after the install, so a
    refusal there leaves the OLDER code on disk beside the NEWER schema, which
    is the exact state "downgrading is how data disappears" describes. This
    asserts the working tree is untouched, which is the half a 422 alone does
    not prove.

    Mutation: delete the `refuse_downgrade` call from `_install_then_activate`.
    The status code stays 422 and the assertion below fails — which is why the
    marker, not the status, is what is checked.
    """
    from modules import pack as pack_module
    from modules.entitlement import set_enabled

    client = client_factory(is_system_admin=True)
    pack_module.install_module_pack(
        _spec("9.0.0"),
        archive=_targz(
            good_archive.parent, _pack_tree(good_archive.parent / "cur", marker="new"),
            name="cur.tgz",
        ),
    )
    set_enabled(Module.CONSENT, enabled=True, actor_id=None, version="9.0.0")

    response = _upload(client, good_archive)  # the fixture spec is 0.2.0
    assert response.status_code == 422
    assert "downgrading" in response.json()["detail"]
    assert 'MARKER = "new"' in (pack_module.pack_dir("consent") / "__init__.py").read_text()


def _spec(version: str):
    from modules.catalog import ModulePackSpec

    return ModulePackSpec(id="consent", name="Consent", version=version)


def test_a_download_that_cannot_happen_is_a_502_not_a_500(
    client_factory, seeded_users, monkeypatch, extra_catalog_module
) -> None:
    """A vendor URL that is down is a fault at the far end, and the
    administrator is the person who can act on it — retry, check the mirror,
    install from a file. A 500 puts that message in a log they cannot read.

    Mutation: catch only `ArchiveError` around the gateway. `urllib`'s
    `URLError` escapes and FastAPI answers 500.
    """
    import urllib.error

    import yaml

    from modules.catalog import cache_file

    cache_file().write_text(
        yaml.safe_dump(
            {"modules": [{"id": "consent", "name": "Consent", "version": "0.2.0",
                          "url": "https://packs.example.test/c.tgz",
                          "sha256": "a" * 64}]}
        )
    )

    def boom(*args, **kwargs):
        raise urllib.error.URLError("nobody home")

    monkeypatch.setattr("urllib.request.urlopen", boom)
    client = client_factory(is_system_admin=True)
    response = client.post("/api/admin/modules/consent/install")
    assert response.status_code == 502
    assert is_enabled(Module.CONSENT) is False


def test_uninstalling_a_pack_installed_module_really_deletes_its_code(
    client_factory, seeded_users, good_archive, consent_not_bundled, db_engine
) -> None:
    """Decision 2's actual claim: consent really uninstalls, the code is
    removed from disk. Nothing asserted it.

    Every other uninstall test runs against BUNDLED Consent, where
    `remove_pack` is deliberately a no-op and the assertion is
    `code_removed is False` — so `remove_pack` could `return False` and delete
    nothing at all, and the whole suite would stay green while the one
    behaviour the decision turns on had quietly stopped happening. This is the
    non-bundled case: a pack was installed through the endpoint an
    administrator uses, so there IS a directory, and it has to be gone.

    The second half is the rule that makes the first half safe. Module tables
    are never dropped, so a reinstall RESUMES rather than restarts — the data a
    determination relied on is still there to explain it. Retention governs how
    long anything is kept; uninstalling is not retention.

    Mutations, one for each half:
      - `remove_pack` returns False without deleting (or `shutil.rmtree` on a
        path that is not the pack). `pack_dir` survives and the first
        assertion fails — as does the audit payload, which would be claiming a
        deletion that never happened.
      - `uninstall` drops the module's tables, or runs a downgrade.
        `consent_documents` disappears and the second assertion fails.
    """
    import sqlalchemy as sa

    from db.models import AuditEvent
    from db.session import SessionLocal

    client = client_factory(is_system_admin=True)
    assert _upload(client, good_archive).status_code == 200
    assert pack.pack_dir("consent").is_dir()

    response = client.delete("/api/admin/modules/consent")

    assert response.status_code == 200
    assert not pack.pack_dir("consent").exists()
    assert response.json()["state"]["installed"] is False
    assert response.json()["state"]["code_present"] is False
    assert "consent_documents" in sa.inspect(db_engine).get_table_names()

    with SessionLocal() as session:
        row = (
            session.query(AuditEvent)
            .filter(AuditEvent.event_type == "module.uninstalled")
            .one()
        )
    assert row.payload["code_removed"] is True


def test_a_removed_pack_cannot_simply_be_switched_back_on(
    client_factory, seeded_users, good_archive, consent_not_bundled
) -> None:
    """The other side of `code_present`, and the reason it is not cosmetic.

    A BUNDLED module's removal is undone by a click — the code never left. A
    PACK's removal deleted the directory, so switching it on again finds
    nothing and says so, and the screen must not offer a button whose only
    outcome is this 422. Same word on the screen, two different remedies.

    Mutation: report `code_present` from the catalog, or from `installed`
    before the marker rather than after `remove_pack` ran. This row would then
    claim the module is one click from running, and the click would 422.
    """
    client = client_factory(is_system_admin=True)
    _upload(client, good_archive)
    client.delete("/api/admin/modules/consent")

    listed = {m["id"]: m for m in client.get("/api/admin/modules").json()}
    assert listed["consent"]["code_present"] is False

    response = client.post("/api/admin/modules/consent/enable")
    assert response.status_code == 422
    assert "no code is installed" in response.json()["detail"]
