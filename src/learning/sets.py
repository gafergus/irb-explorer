"""Publishing calibration examples as a versioned, frozen prompt block.

Two properties, both structural rather than procedural.

**Frozen at publish.** ``rendered_block`` stores the exact text that goes into
the prompt, and ``content_sha256`` hashes that text. If the renderer changed
later — a different separator, an extra line — an old
``llm_calls.example_set_hash`` would stop corresponding to reproducible text
and the audit claim would quietly become false. Same reasoning that froze the
hashing in migration 0018. Rendering happens once, here.

**The PHI gate is re-checked.** ``publish_example_set`` refuses any candidate
whose ``phi_gate_passed`` is False, even though approval already ran the gate.
Two independent checks on the one boundary that matters: prose written about
one submission entering every future prompt.
"""

from __future__ import annotations

import hashlib
import logging
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from attribution import actor_display_name
from audit.log import record_event
from db.models import CandidateStatus, ExampleCandidate, ExampleSet, ExampleSetMember
from learning.policy import assert_learning_enabled

log = logging.getLogger(__name__)


class ExampleSetError(Exception):
    """A set could not be published as asked."""


def render_examples(candidates: list[ExampleCandidate]) -> str:
    """Render approved candidates into the block injected at prompt time.

    Called once at publish and never again — see the module docstring.

    Deliberately renders the EXAMPLES ONLY, not the guardrail preamble. That
    preamble ("...not precedent binding on this submission. Apply the criterion
    to THIS protocol on its own facts") lives in
    ``check_shared._EXAMPLES_FENCE``, so every consumer of the slot gets it
    whether or not they remember to, and so it ships to every institution as
    layer (b) rather than being frozen into each institution's layer-(a) block.

    Rendering it here as well would put it in the prompt twice.
    """
    if not candidates:
        return ""
    parts: list[str] = []
    for i, candidate in enumerate(candidates, start=1):
        parts.append(f"Example {i} ({candidate.kind}):")
        parts.append(f"  Situation: {candidate.situation.strip()}")
        parts.append(f"  Correct assessment: {candidate.correct_behavior.strip()}")
        parts.append("")
    return "\n".join(parts).rstrip()


def _next_version(session: Session, check_id: str) -> int:
    highest = session.scalar(
        select(ExampleSet.version)
        .where(ExampleSet.check_id == check_id)
        .order_by(ExampleSet.version.desc())
        .limit(1)
    )
    return (highest or 0) + 1


def publish_example_set(
    session: Session,
    *,
    check_id: str,
    candidate_ids: list[str],
    user_id: str | None = None,
    user_id_fk: str | None = None,
) -> ExampleSet:
    """Freeze approved candidates into an active set. Flushes; caller commits.

    Refuses on the first candidate that is not approved, not PHI-cleared, or
    belongs to a different check. Publishing deactivates the previous set —
    exactly one set per check is ever active.

    Refuses outright while the learning loop is disabled (SME ask 4.2).
    Publication is the act the SME declined — it is the point where words
    written about one submission enter every future review — so this is the
    gate that matters most.
    """
    assert_learning_enabled()
    if not candidate_ids:
        raise ExampleSetError("an example set needs at least one candidate")

    candidates: list[ExampleCandidate] = []
    for candidate_id in candidate_ids:
        candidate = session.get(ExampleCandidate, candidate_id)
        if candidate is None:
            raise ExampleSetError(f"no candidate with id {candidate_id!r}")
        if candidate.status != CandidateStatus.APPROVED.value:
            raise ExampleSetError(
                f"candidate {candidate_id} is {candidate.status}, not approved"
            )
        if not candidate.phi_gate_passed:
            # Unreachable through approve_candidate, which sets both together.
            # Kept as an independent check because this is the boundary where
            # local prose enters every future prompt.
            raise ExampleSetError(
                f"candidate {candidate_id} has not passed the PHI gate and "
                "cannot be published"
            )
        if candidate.check_id != check_id:
            raise ExampleSetError(
                f"candidate {candidate_id} belongs to check "
                f"{candidate.check_id!r}, not {check_id!r}"
            )
        candidates.append(candidate)

    rendered = render_examples(candidates)
    digest = hashlib.sha256(rendered.encode("utf-8")).hexdigest()

    for previous in session.scalars(
        select(ExampleSet).where(
            ExampleSet.check_id == check_id, ExampleSet.active.is_(True)
        )
    ).all():
        previous.active = False

    example_set = ExampleSet(
        check_id=check_id,
        version=_next_version(session, check_id),
        content_sha256=digest,
        rendered_block=rendered,
        example_count=len(candidates),
        active=True,
        published_by=user_id_fk,
        published_by_name=actor_display_name(session, user_id_fk),
        published_at=datetime.utcnow(),
    )
    session.add(example_set)
    session.flush()

    for seq, candidate in enumerate(candidates):
        session.add(
            ExampleSetMember(
                example_set_id=example_set.id, candidate_id=candidate.id, seq=seq
            )
        )
        candidate.promoted_to = "example_set"
        candidate.promoted_ref_id = example_set.id
    session.flush()

    record_event(
        event_type="learning.example_set_published",
        user_id=user_id,
        user_id_fk=user_id_fk,
        payload={
            "check_id": check_id,
            "example_set_version": str(example_set.version),
            "example_set_hash": digest,
            "count": len(candidates),
        },
        session=session,
    )
    return example_set


def active_members(session: Session, check_id: str) -> list[ExampleCandidate]:
    """The candidates behind the active set, in their published order."""
    example_set = active_set_for(session, check_id)
    if example_set is None:
        return []
    rows = session.execute(
        select(ExampleCandidate)
        .join(ExampleSetMember, ExampleSetMember.candidate_id == ExampleCandidate.id)
        .where(ExampleSetMember.example_set_id == example_set.id)
        .order_by(ExampleSetMember.seq)
    ).scalars()
    return list(rows)


def unpublished_approved(session: Session, check_id: str) -> list[ExampleCandidate]:
    """Approved, PHI-cleared candidates for a check that no set carries yet."""
    return list(
        session.scalars(
            select(ExampleCandidate)
            .where(
                ExampleCandidate.check_id == check_id,
                ExampleCandidate.status == CandidateStatus.APPROVED.value,
                ExampleCandidate.phi_gate_passed.is_(True),
                ExampleCandidate.promoted_to.is_(None),
            )
            .order_by(ExampleCandidate.created_at)
        ).all()
    )


def checks_with_unpublished_approvals(session: Session) -> list[str]:
    """Every check holding at least one approved, unpublished candidate."""
    return list(
        session.scalars(
            select(ExampleCandidate.check_id)
            .where(
                ExampleCandidate.status == CandidateStatus.APPROVED.value,
                ExampleCandidate.phi_gate_passed.is_(True),
                ExampleCandidate.promoted_to.is_(None),
                ExampleCandidate.check_id.is_not(None),
            )
            .distinct()
            .order_by(ExampleCandidate.check_id)
        ).all()
    )


def publish_approved(
    session: Session,
    *,
    check_id: str,
    user_id: str | None = None,
    user_id_fk: str | None = None,
) -> ExampleSet:
    """Publish the next version of a check's set: everything the active set
    already carries, plus every approved candidate not yet published.

    This is the step an approval implies. ``publish_example_set`` takes an
    explicit list and REPLACES the active set with exactly that list, which is
    the right primitive but the wrong default for "integrate this
    correction": an admin who approved one candidate should not have to
    re-select the twelve already live to keep them. Adding is the common
    case; pruning is still a deliberate act through the explicit route.
    """
    keep = [
        c
        for c in active_members(session, check_id)
        if c.status == CandidateStatus.APPROVED.value and c.phi_gate_passed
    ]
    new = unpublished_approved(session, check_id)
    if not new:
        raise ExampleSetError(
            f"nothing approved and unpublished for {check_id!r}; publishing "
            "would only re-issue the active set"
        )
    return publish_example_set(
        session,
        check_id=check_id,
        candidate_ids=[c.id for c in keep] + [c.id for c in new],
        user_id=user_id,
        user_id_fk=user_id_fk,
    )


def active_set_for(session: Session, check_id: str) -> ExampleSet | None:
    return session.scalars(
        select(ExampleSet).where(
            ExampleSet.check_id == check_id, ExampleSet.active.is_(True)
        )
    ).first()


def active_example_block(
    session: Session, check_id: str
) -> tuple[str, str | None, str | None]:
    """The block to inject plus its provenance.

    Returns ``(rendered_block, version, content_hash)``; ``("", None, None)``
    when no set is active — in which case no block is injected at all, never an
    empty labelled one.
    """
    example_set = active_set_for(session, check_id)
    if example_set is None:
        return "", None, None
    return (
        example_set.rendered_block,
        str(example_set.version),
        example_set.content_sha256,
    )


__all__ = [
    "ExampleSetError",
    "active_example_block",
    "active_members",
    "active_set_for",
    "checks_with_unpublished_approvals",
    "publish_approved",
    "publish_example_set",
    "render_examples",
    "unpublished_approved",
]
