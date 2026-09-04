"""Manage the mock IdP's directory: `idp_users`, not `users`.

**This is an operator API, not a screen (corrected 2026-09-04).** It said it
was a screen; there is none. Nothing in `frontend/src` calls `/mock-idp`, and
the only consumer is an operator with curl (or `tests/mockidp/
test_idp_admin.py`). The claim was written when a directory tab was the plan;
the tab was not built, and a docstring that describes an intention as a fact
is worse than no docstring, because the next person greps for the screen and
concludes the grep is broken.

**It stays an API rather than growing the tab**, deliberately. A screen has to
earn its place in an admin panel that has already been trimmed once for having
too many tabs (see `AdminPage.tsx`), and this one would appear only under
`MOCK_IDP_ENABLED` — a demo-only flag — while costing a permanent conditional
in the panel's nav. Preparing a demo directory is a scripted, one-off act, and
curl is the right shape for it. If a demo operator ever asks for the tab,
build it then; until then this file is 149 lines nobody has to maintain a UI
for.

What it does, and nothing more: it adds and removes rows in the mock's own
directory database (`src/mockidp/db.py`), the same table the login flow
reads. Adding someone here does NOT create an app `User` -- the app learns
about them only when they sign in and present claims, exactly how the real
integration behaves
(`tests/mockidp/test_idp_admin.py::test_adding_a_directory_user_creates_no_app_user`).
Symmetrically, deleting someone here does not touch any `User` row the app
already provisioned from an earlier sign-in: the two tables share nothing
but a subject id, and the app never re-reads the directory after login.

**Gated twice, on purpose.** The router mounts on the install-wide admin
router (`require_install_admin()`, declared once on `api/admin/__init__.py`'s
`router`) -- an analyst gets 403 from that alone, and
`tests/auth/test_router_scoping.py` is what keeps that true without anyone
re-declaring it here. On top of that, every route here depends on
`_require_mock_provider`, which 404s whenever `active_provider()` is not the
mock: shipping a way to mint directory identities into a customer deployment
would be a hole, and a 403 would tell a caller the surface exists at all.
`active_provider()` already requires both `AuthSettings.provider == "mock"`
and the `MOCK_IDP_ENABLED` env opt-in (see `auth/providers/active_provider`)
-- so reaching past this 404 needs the same two-part "say yes twice" this
project already settled on for directory-minting surfaces; nothing further
is added here.
"""

from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy.exc import IntegrityError

from audit.log import record_event
from auth.dependency import AuthUser, get_current_user
from mockidp.db import IdpUser, create_idp_user, delete_idp_user, list_idp_users


def _require_mock_provider() -> None:
    """404 whenever the mock is not the active provider.

    Mirrors `app.py`'s `_mock_idp_is_the_provider` fail-closed posture: if
    the provider can't even be read (no encryption key yet, an unmigrated
    database), the honest answer is "not mock", not a 500 that leaks that
    this surface exists.
    """
    try:
        from auth.providers import active_provider

        is_mock = active_provider().name == "mock"
    except Exception:  # noqa: BLE001 -- see docstring; never leak on doubt
        is_mock = False
    if not is_mock:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND)


router = APIRouter(
    prefix="/mock-idp",
    tags=["mock-idp"],
    dependencies=[Depends(_require_mock_provider)],
)


class DirectoryUserOut(BaseModel):
    subject_id: str
    email: str
    display_name: str | None
    groups: list[str]


class DirectoryUserCreate(BaseModel):
    email: str
    password: str
    display_name: str | None = None
    groups: list[str] = Field(default_factory=list)


def _to_out(row: IdpUser) -> DirectoryUserOut:
    return DirectoryUserOut(
        subject_id=row.subject_id,
        email=row.email,
        display_name=row.display_name,
        groups=list(row.groups or []),
    )


@router.get("/users", response_model=list[DirectoryUserOut])
def list_directory_users() -> list[DirectoryUserOut]:
    return [_to_out(row) for row in list_idp_users()]


@router.post("/users", status_code=status.HTTP_201_CREATED, response_model=DirectoryUserOut)
def add_directory_user(
    body: DirectoryUserCreate,
    current_user: Annotated[AuthUser, Depends(get_current_user)],
) -> DirectoryUserOut:
    """Add a person to the directory. This is the only thing it does --
    see the module docstring for what it deliberately does NOT do."""
    subject_id = f"mock:{uuid.uuid4().hex}"
    try:
        row = create_idp_user(
            subject_id=subject_id,
            email=body.email,
            password=body.password,
            display_name=body.display_name,
            groups=body.groups,
        )
    except IntegrityError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="A directory user with that email already exists",
        ) from exc
    record_event(
        event_type="mockidp.user_added",
        user_id=current_user.id,
        user_id_fk=current_user.id,
        payload={
            "subject_id": row.subject_id,
            "email": row.email,
            "display_name": row.display_name,
            "groups": list(row.groups or []),
        },
    )
    return _to_out(row)


@router.delete("/users/{subject_id}", status_code=status.HTTP_204_NO_CONTENT)
def remove_directory_user(
    subject_id: str,
    current_user: Annotated[AuthUser, Depends(get_current_user)],
) -> None:
    row = delete_idp_user(subject_id)
    if row is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="No such directory user"
        )
    record_event(
        event_type="mockidp.user_removed",
        user_id=current_user.id,
        user_id_fk=current_user.id,
        payload={"subject_id": row.subject_id, "email": row.email},
    )


__all__ = ["router"]
