"""Tests for /api/admin/mlpacks/* — listing, file install, remove, auth.

Auth pattern mirrors test_admin_signal.py: AUTH_ENABLED=False +
BOOTSTRAP_ADMIN_EMAIL gives an admin dev user without a real IdP.
"""

from __future__ import annotations

import io
import tarfile
import zipfile
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from api.admin import router as admin_router
from auth.dependency import AuthUser, get_current_user
from auth.roles import Module, ModuleRole
from db.models import UserRole
from mlpacks import catalog

CATALOG = """\
packs:
  - id: demo-pack
    name: Demo pack
    kind: parser
    version: "1.0.0"
    platform: any
    import_check: demopack
  - id: unpinned-pack
    name: Published but unpinned
    kind: parser
    version: "1.0.0"
    platform: any
    url: "https://example.invalid/unpinned-1.0.0.tar.gz"
    import_check: demopack
"""


@pytest.fixture(autouse=True)
def _admin_dev_user(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("AUTH_ENABLED", "False")
    monkeypatch.setenv("BOOTSTRAP_ADMIN_EMAIL", "admin@dev.local")


@pytest.fixture(autouse=True)
def _catalog_and_packs_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    cat = tmp_path / "ml_packs.yaml"
    cat.write_text(CATALOG)
    monkeypatch.setattr(catalog, "CATALOG_FILE", cat)
    monkeypatch.setenv("MLPACKS_DIR", str(tmp_path / "packs"))


@pytest.fixture()
def app() -> FastAPI:
    a = FastAPI()
    a.include_router(admin_router)
    return a


@pytest.fixture()
def client(app: FastAPI) -> TestClient:
    return TestClient(app)


def _tar_gz() -> bytes:
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tar:
        body = b"X = 1\n"
        info = tarfile.TarInfo("demopack/__init__.py")
        info.size = len(body)
        tar.addfile(info, io.BytesIO(body))
    return buf.getvalue()


def _zip() -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("demopack/__init__.py", "X = 1\n")
    return buf.getvalue()


# --- listing ---------------------------------------------------------------


def test_list_reports_available_and_not_url_installable(client: TestClient) -> None:
    resp = client.get("/api/admin/mlpacks")
    assert resp.status_code == 200
    pack = next(p for p in resp.json() if p["id"] == "demo-pack")
    assert pack["status"] == "available"
    assert pack["installed"] is False
    # No URL + no checksum ⇒ the Download button must stay disabled.
    assert pack["url_installable"] is False
    assert pack["progress"] is None


# --- install from file -----------------------------------------------------


@pytest.mark.parametrize(
    ("filename", "payload"),
    [("pack.tar.gz", _tar_gz()), ("pack.zip", _zip())],
    ids=["targz", "zip"],
)
def test_install_from_file_accepts_tar_and_zip(
    client: TestClient, filename: str, payload: bytes
) -> None:
    resp = client.post(
        "/api/admin/mlpacks/demo-pack/install-file",
        files={"file": (filename, payload, "application/octet-stream")},
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["installed"] is True
    listed = next(p for p in client.get("/api/admin/mlpacks").json() if p["id"] == "demo-pack")
    assert listed["status"] == "installed"


def test_install_from_file_rejects_a_non_archive_with_422(client: TestClient) -> None:
    """A bad upload is the admin's mistake — 422 with a readable reason, not 500."""
    resp = client.post(
        "/api/admin/mlpacks/demo-pack/install-file",
        files={"file": ("notes.txt", b"not an archive", "text/plain")},
    )
    assert resp.status_code == 422
    assert ".zip" in resp.json()["detail"]


def test_install_from_file_rejects_a_traversal_tar_with_422(client: TestClient) -> None:
    """A hostile tar must not escape as an unhandled tarfile error (500)."""
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tar:
        info = tarfile.TarInfo("../escape.txt")
        info.size = 5
        tar.addfile(info, io.BytesIO(b"pwned"))
    resp = client.post(
        "/api/admin/mlpacks/demo-pack/install-file",
        files={"file": ("evil.tar.gz", buf.getvalue(), "application/gzip")},
    )
    assert resp.status_code == 422


def test_install_from_file_rejects_wrong_layout_with_422(client: TestClient) -> None:
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tar:
        info = tarfile.TarInfo("readme.txt")
        info.size = 4
        tar.addfile(info, io.BytesIO(b"nope"))
    resp = client.post(
        "/api/admin/mlpacks/demo-pack/install-file",
        files={"file": ("pack.tar.gz", buf.getvalue(), "application/gzip")},
    )
    assert resp.status_code == 422
    assert "demopack" in resp.json()["detail"]


# --- URL install gate ------------------------------------------------------


def test_url_install_refused_when_the_pack_has_no_url(client: TestClient) -> None:
    resp = client.post("/api/admin/mlpacks/demo-pack/install")
    assert resp.status_code == 409
    assert "download url" in resp.json()["detail"].lower()


def test_url_install_refused_without_a_pinned_checksum(client: TestClient) -> None:
    """Supply-chain guard: never fetch and execute code from an unpinned URL."""
    resp = client.post("/api/admin/mlpacks/unpinned-pack/install")
    assert resp.status_code == 409
    assert "checksum" in resp.json()["detail"].lower()


def test_unknown_pack_is_404(client: TestClient) -> None:
    assert client.delete("/api/admin/mlpacks/nope").status_code == 404


# --- remove ----------------------------------------------------------------


def test_remove_uninstalls(client: TestClient) -> None:
    client.post(
        "/api/admin/mlpacks/demo-pack/install-file",
        files={"file": ("pack.tar.gz", _tar_gz(), "application/gzip")},
    )
    resp = client.delete("/api/admin/mlpacks/demo-pack")
    assert resp.status_code == 200
    assert resp.json()["installed"] is False


# --- auth ------------------------------------------------------------------


def test_non_admin_gets_403(app: FastAPI) -> None:
    def _non_admin() -> AuthUser:
        return AuthUser(
            id="u-non-admin",
            subject_id="s-x",
            email="bystander@e.com",
            module_roles={Module.IRB_REVIEW: ModuleRole.ANALYST},
        )

    app.dependency_overrides[get_current_user] = _non_admin
    assert TestClient(app).get("/api/admin/mlpacks").status_code == 403
