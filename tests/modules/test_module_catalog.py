"""The catalog: what the vendor offers, and how a new offer reaches an install.

The catalog is the only vendor-configurable thing in the module system, and it
is deliberately inert: it names modules, download URLs and pinned checksums,
and confers nothing. Every test here is about one of two properties — that a
refresh can change what is OFFERED, and that a broken or hostile catalog cannot
take the admin screen down or install anything.
"""

from __future__ import annotations

import io
from pathlib import Path

import pytest
import yaml
from pydantic import ValidationError

from modules import catalog


@pytest.fixture
def cache(modules_root: Path) -> Path:
    return modules_root / ".catalog.yaml"


def _write(path: Path, modules: list[dict]) -> None:
    path.write_text(yaml.safe_dump({"modules": modules}))


def _urlopen_returning(body: bytes):
    class _Response(io.BytesIO):
        def __enter__(self):
            return self

        def __exit__(self, *exc):
            self.close()
            return False

    return lambda url, timeout=None: _Response(body)


# --- the release's own catalog ----------------------------------------------


def test_the_committed_catalog_validates_and_names_every_module(monkeypatch) -> None:
    """The bundled file is release-managed and hand-edited, so a typo in it is
    a real possibility and would otherwise surface as an empty admin screen.

    Mutation: add an unrecognised key to `corpus/module_catalog.yaml`.
    `extra="forbid"` rejects the entry, `load_catalog` falls back to nothing,
    and this fails — which is the point of validating a committed file in CI.
    """
    monkeypatch.setenv("MODULE_CATALOG_URL", "")
    ids = {spec.id for spec in catalog.load_catalog()}
    assert {"irb_review", "consent"} <= ids


def test_the_committed_catalog_pins_no_unchecked_download() -> None:
    """A published URL without a checksum is the one catalog state that would
    quietly disable the supply-chain guard — `install_from_url` refuses it, so
    the button would simply never work, and nobody would know why.

    Mutation: publish a `url` and leave `sha256` empty. This names the entry.
    """
    unpinned = [s.id for s in catalog.load_catalog() if s.url and not s.sha256]
    assert unpinned == []


# --- which source wins -------------------------------------------------------


def test_a_refreshed_catalog_wins_over_the_release_default(cache: Path) -> None:
    """The whole reason for a catalog URL: offer a module without shipping a
    release.

    Mutation: read the bundled file first. A refresh then changes nothing and
    the vendor cannot announce anything between releases.
    """
    _write(cache, [{"id": "billing", "name": "Billing"}])
    assert [s.id for s in catalog.load_catalog()] == ["billing"]


def test_an_unparseable_cache_falls_back_instead_of_blanking_the_screen(
    cache: Path,
) -> None:
    """The admin screen is also how an administrator switches a module back
    ON, so a corrupt catalog must not be the thing that takes it away. Same
    posture `registry.py` takes toward a pack that will not import.

    Mutation: let the YAML error propagate. `GET /api/admin/modules` 500s and
    the recovery path goes with it.
    """
    cache.write_text("modules: [oh no: :\n")
    assert {s.id for s in catalog.load_catalog()} >= {"irb_review", "consent"}


def test_a_cache_with_an_unknown_field_is_rejected_whole(cache: Path) -> None:
    """`extra="forbid"`: a catalog that has grown a field nobody implemented is
    a load error, not a default nobody chose. A `price` or `entitlement` key
    silently ignored is exactly how a catalog starts looking authoritative
    about something it does not control.

    Mutation: set `extra="ignore"` on `ModulePackSpec`. The bad entry loads,
    the unknown field vanishes, and this fails.
    """
    _write(cache, [{"id": "billing", "name": "Billing", "entitled": True}])
    assert {s.id for s in catalog.load_catalog()} >= {"irb_review", "consent"}


# --- the URL, and refreshing from it -----------------------------------------


def test_the_catalog_url_can_be_pointed_at_an_internal_mirror(monkeypatch) -> None:
    monkeypatch.setenv("MODULE_CATALOG_URL", "https://mirror.example.test/c.yaml")
    assert catalog.catalog_url() == "https://mirror.example.test/c.yaml"


def test_an_install_with_no_catalog_url_refuses_rather_than_fetching(
    monkeypatch,
) -> None:
    """The air-gapped install. It refreshes from nothing and installs from
    files, and that is a supported configuration rather than an error.

    Mutation: default to some hardcoded vendor URL when the setting is empty.
    An air-gapped install then makes an outbound request nobody configured.
    """
    monkeypatch.setenv("MODULE_CATALOG_URL", "")
    with pytest.raises(ValueError, match="no module catalog URL"):
        catalog.refresh_catalog()


def test_a_refresh_replaces_the_cache(monkeypatch, cache: Path) -> None:
    monkeypatch.setenv("MODULE_CATALOG_URL", "https://vendor.example.test/c.yaml")
    body = yaml.safe_dump({"modules": [{"id": "billing", "name": "Billing"}]}).encode()
    monkeypatch.setattr("urllib.request.urlopen", _urlopen_returning(body))

    specs = catalog.refresh_catalog()
    assert [s.id for s in specs] == ["billing"]
    assert [s.id for s in catalog.load_catalog()] == ["billing"]


def test_a_refresh_that_does_not_validate_leaves_the_old_catalog_in_place(
    monkeypatch, cache: Path
) -> None:
    """Validate-then-replace, the same rule `archives.install_archive` follows
    one layer down and for the same reason: a refresh that breaks the module
    screen is worse than a refresh that did not happen.

    Mutation: write the cache before parsing it. The install is left with a
    catalog it cannot read, which `load_catalog` then falls back past — so the
    vendor's new offer disappears AND the previous one does too.
    """
    _write(cache, [{"id": "consent", "name": "Consent"}])
    monkeypatch.setenv("MODULE_CATALOG_URL", "https://vendor.example.test/c.yaml")
    monkeypatch.setattr(
        "urllib.request.urlopen",
        _urlopen_returning(yaml.safe_dump({"modules": [{"name": "no id"}]}).encode()),
    )

    with pytest.raises(ValidationError):
        catalog.refresh_catalog()
    assert [s.id for s in catalog.load_catalog()] == ["consent"]


def test_an_oversized_catalog_is_refused_before_it_is_parsed(
    monkeypatch, cache: Path
) -> None:
    """A cap, because the response comes from a URL and `read()` with no bound
    is how a hostile or broken endpoint fills a disk.

    Mutation: `response.read()` with no argument. The body is materialised in
    full before anything decides it was too big.
    """
    monkeypatch.setenv("MODULE_CATALOG_URL", "https://vendor.example.test/c.yaml")
    monkeypatch.setattr(
        "urllib.request.urlopen",
        _urlopen_returning(b"x" * (catalog.MAX_CATALOG_BYTES + 10)),
    )
    with pytest.raises(ValueError, match="larger than"):
        catalog.refresh_catalog()


# --- the endpoint ------------------------------------------------------------


def test_refreshing_is_a_system_admin_action(client_factory) -> None:
    """A catalog URL decides where installable code is fetched FROM, so it sits
    with the tier that may install code — not with an admin of one module.

    Mutation: move the refresh route onto `catalog_router`. This 403 becomes a
    200 and a Consent admin can re-point the install's software source.
    """
    from auth.roles import Module, ModuleRole

    client = client_factory(
        module_roles={Module.IRB_REVIEW: ModuleRole.ADMIN, Module.CONSENT: ModuleRole.ADMIN}
    )
    assert client.post("/api/admin/modules/catalog/refresh").status_code == 403


def test_refreshing_with_no_url_is_a_422_not_a_500(
    client_factory, seeded_users, monkeypatch
) -> None:
    monkeypatch.setenv("MODULE_CATALOG_URL", "")
    client = client_factory(is_system_admin=True)
    response = client.post("/api/admin/modules/catalog/refresh")
    assert response.status_code == 422
    assert "catalog URL" in response.json()["detail"]


def test_a_refresh_is_audited(client_factory, seeded_users, monkeypatch) -> None:
    """It changes where this install would fetch code from, which is a
    configuration change worth a row. Mutation: drop the `record_event` call —
    the trail then cannot explain why a module appeared on the screen."""
    from db.models import AuditEvent
    from db.session import SessionLocal

    monkeypatch.setenv("MODULE_CATALOG_URL", "https://vendor.example.test/c.yaml")
    monkeypatch.setattr(
        "urllib.request.urlopen",
        _urlopen_returning(yaml.safe_dump({"modules": []}).encode()),
    )
    client = client_factory(is_system_admin=True)
    assert client.post("/api/admin/modules/catalog/refresh").status_code == 200

    with SessionLocal() as session:
        types = [e.event_type for e in session.query(AuditEvent).all()]
    assert "module.catalog_refreshed" in types
