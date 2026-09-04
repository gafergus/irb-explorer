"""The mock IdP's directory, in its own SQLite file.

`idp_users` deliberately does NOT live in the app database. That separation
is the whole point of the mock: a person is added to "the directory" without
touching app data, and the app learns about them only through claims --
exactly how the real integration will behave. Hence the separate
`DeclarativeBase` below; using `db.models.Base` would put this table in the
app's metadata, alembic would want to manage it, and the separation would be
a fiction.

Password hashing is `auth.local`'s scrypt hasher, not a second one. There is
no reason for the mock directory to store credentials differently from the
way the product does.
"""

from __future__ import annotations

import os
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from sqlalchemy import JSON, Engine, String, create_engine, select
from sqlalchemy.orm import (
    DeclarativeBase,
    Mapped,
    Session,
    mapped_column,
    sessionmaker,
)

from auth.local import hash_password, verify_password


class IdpBase(DeclarativeBase):
    """Its own metadata. Never `db.models.Base` -- see the module docstring."""


class IdpUser(IdpBase):
    __tablename__ = "idp_users"

    subject_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    email: Mapped[str] = mapped_column(String(320), unique=True, index=True)
    display_name: Mapped[str | None] = mapped_column(String(200), nullable=True)
    password_hash: Mapped[str] = mapped_column(String(400))
    #: The claim the app maps to module roles. A JSON list, because a
    #: directory group list is a list and flattening it to a string would
    #: mean parsing it back out at the one place it matters.
    groups: Mapped[list[str]] = mapped_column(JSON, default=list)


def idp_data_dir() -> Path:
    """Where the directory file lives.

    `DATA_DIR` first, then the desktop bundle's `IRB_DATA_DIR`, then
    `STORAGE_DIR` -- which every test already points somewhere temporary, so
    a suite that never mentions the mock IdP still cannot leave a directory
    file behind in the repo.
    """
    override = os.environ.get("DATA_DIR") or os.environ.get("IRB_DATA_DIR")
    if override:
        base = Path(override)
    else:
        from config import get_settings

        base = get_settings().storage_dir
    base.mkdir(parents=True, exist_ok=True)
    return base


def idp_db_path() -> Path:
    return idp_data_dir() / "mock-idp.db"


#: Keyed by path, so pointing `DATA_DIR` somewhere else gets a different
#: engine rather than a stale one against the previous file. That is what
#: keeps one test's directory users out of the next test's directory.
_engines: dict[str, Engine] = {}
_factories: dict[str, sessionmaker[Session]] = {}


def _factory() -> sessionmaker[Session]:
    key = str(idp_db_path())
    if key not in _factories:
        engine = create_engine(
            f"sqlite:///{key}", connect_args={"check_same_thread": False}, future=True
        )
        IdpBase.metadata.create_all(engine)
        _engines[key] = engine
        _factories[key] = sessionmaker(
            bind=engine, autoflush=False, expire_on_commit=False, future=True
        )
    return _factories[key]


def reset_idp_engines() -> None:
    """Drop every cached engine (tests, and the desktop app's data-dir swap)."""
    for engine in _engines.values():
        engine.dispose()
    _engines.clear()
    _factories.clear()


@contextmanager
def idp_session() -> Iterator[Session]:
    """A session against the directory database, never the app's."""
    session = _factory()()
    try:
        yield session
    finally:
        session.close()


def create_idp_user(
    *,
    subject_id: str,
    email: str,
    password: str,
    display_name: str | None = None,
    groups: list[str] | None = None,
) -> IdpUser:
    """Add a person to the directory. Nothing in the app database changes."""
    with idp_session() as session:
        row = IdpUser(
            subject_id=subject_id,
            email=email,
            display_name=display_name,
            password_hash=hash_password(password),
            groups=list(groups or []),
        )
        session.add(row)
        session.commit()
        session.expunge(row)
        return row


def find_idp_user(email: str) -> IdpUser | None:
    with idp_session() as session:
        row = session.scalar(select(IdpUser).where(IdpUser.email == email))
        if row is not None:
            session.expunge(row)
        return row


def list_idp_users() -> list[IdpUser]:
    """Everyone in the directory. The admin screen's read path."""
    with idp_session() as session:
        rows = list(session.scalars(select(IdpUser).order_by(IdpUser.email)))
        for row in rows:
            session.expunge(row)
        return rows


def delete_idp_user(subject_id: str) -> IdpUser | None:
    """Remove a person from the directory, or `None` if there is no such
    person. Purely a directory edit -- any `users` row the app already
    provisioned from an earlier sign-in is untouched, on the same table
    separation the module docstring describes. So is any `user_sessions`
    row already open for them: there is no back-channel logout, so they
    keep app access until that session expires on its own, and are refused
    only at their *next* login (`authenticate_idp_user` finds no row) --
    the same shape a real IdP with no back-channel logout has.
    """
    with idp_session() as session:
        row = session.get(IdpUser, subject_id)
        if row is None:
            return None
        session.delete(row)
        session.commit()
        session.expunge(row)
        return row


def authenticate_idp_user(email: str, password: str) -> IdpUser | None:
    """Verify a directory credential. `None` for both "no such person" and
    "wrong password" -- the mock does not enumerate users either."""
    row = find_idp_user(email)
    if row is None or not verify_password(password, row.password_hash):
        return None
    return row
