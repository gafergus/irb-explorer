"""Who did it, recorded so it outlives the account.

Every table that names an actor stores two things at write time: the acting
``users.id`` and the display name that id resolved to *then* (the ``*_name``
columns migration 0031 added — see the module docstring in ``db/models.py``).
A finding therefore still says who made it after that account is deleted, and
deleting a person stops meaning "destroy the record of their work".

Snapshot, not cache. It is written once, by the writer that performs the
action, and is never refreshed: if someone's name changes afterwards, the row
keeps the name the decision was made under, which is what a review record is
supposed to say. Reads prefer the snapshot and fall back to the live ``users``
row only when the snapshot is empty (rows written before 0031's backfill saw
them, or an actor with no display name at all).

Top-level rather than under ``auth/`` on purpose: ``audit/log.py`` -- the
single sanctioned audit writer -- needs it, and ``auth/__init__`` imports
``auth.roles``, which imports ``audit.log``. Putting it inside the auth
package would make the audit gateway import a package that imports the audit
gateway. It is also the honest layering: this is about what a record says,
not about who is allowed to do anything.
"""

from __future__ import annotations

from sqlalchemy.orm import Session

from db.models import User


def display_name_of(user: User) -> str:
    """The name to show for ``user``, never empty.

    ``display_name`` is what the IdP (or local setup) called them; ``username``
    and ``email`` are the fallbacks for a directory that supplied neither. The
    id is the last resort — unhelpful to read, but it is still true, and a
    blank byline in an audit record is worse than an ugly one.
    """
    for candidate in (user.display_name, user.username, user.email):
        if candidate and candidate.strip():
            return candidate.strip()
    return user.id


def actor_display_name(session: Session, user_id: str | None) -> str | None:
    """Resolve the name to snapshot beside ``user_id``, or None.

    None for a missing id and None for an id with no ``users`` row behind it —
    the second is not an error here. Actor id columns carry no foreign key any
    more (see ``db/models.py``), so a write naming a user who has since been
    deleted, or a test passing an invented id, records the id alone rather
    than raising. What is written is what was knowable.
    """
    if not user_id:
        return None
    user = session.get(User, user_id)
    return None if user is None else display_name_of(user)


def attributed_name(snapshot: str | None, session: Session, user_id: str | None) -> str | None:
    """Read side of the same pair: the snapshot, else the live row, else None.

    The fallback exists for rows written before 0031 whose backfill found no
    user, and it is deliberately second: display must not depend on the
    ``users`` row existing.
    """
    if snapshot and snapshot.strip():
        return snapshot.strip()
    return actor_display_name(session, user_id)
