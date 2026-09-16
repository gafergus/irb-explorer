"""The body a write returns is the state it wrote.

Functional test W4 (2026-09-15): three calls to
``POST .../determination/stipulations``, three stale bodies -- the first
said ``[]`` while the database held one row, the next two named the
stipulation the call before had written. The next ``GET`` was right every
time. A panel rendering the response would show the analyst their old
stipulations after saving new ones.

The cause is the session, not the route's logic. ``det.stipulations`` is a
relationship collection, loaded once when the route lists it to delete the
old rows. Deleting through ``session.delete`` does not take a row out of a
collection it is already in, ``session.add(Stipulation(...))`` does not put
the new row into one, and with ``expire_on_commit=False`` (the repo's
default) the commit does not expire it either -- so ``build_state`` read the
same list the route started with.
"""

from __future__ import annotations

from auth.roles import Module, ModuleRole
from tests.determination.test_r6 import _complete_review

MEMBER = {Module.IRB_REVIEW: ModuleRole.ANALYST}


def _stips(*texts: str) -> dict:
    return {
        "stipulations": [
            {"seq": i, "text": t, "citation_section_id": "45_CFR_46.116"}
            for i, t in enumerate(texts, start=1)
        ]
    }


def _set(client, sub_id: str, *texts: str) -> dict:
    r = client.post(f"/api/submissions/{sub_id}/determination/stipulations", json=_stips(*texts))
    assert r.status_code == 200, r.text
    return r.json()


def _get(client, sub_id: str) -> dict:
    r = client.get(f"/api/submissions/{sub_id}/determination")
    assert r.status_code == 200, r.text
    return r.json()


def test_the_post_body_is_what_the_next_get_returns(client_factory) -> None:
    c = client_factory(module_roles=MEMBER)
    sub_id = _complete_review(with_major_finding=True)
    assert c.post(f"/api/submissions/{sub_id}/determination/run").status_code == 200

    # Exactly the three-call sequence the functional test ran.
    first = _set(c, sub_id, "Revise the consent form.")
    assert [s["text"] for s in first["stipulations"]] == ["Revise the consent form."]
    assert first["stipulations"] == _get(c, sub_id)["stipulations"]

    second = _set(c, sub_id, "Add a data-security plan.")
    assert [s["text"] for s in second["stipulations"]] == ["Add a data-security plan."]
    assert second["stipulations"] == _get(c, sub_id)["stipulations"]
    assert second["stipulations"][0]["id"] != first["stipulations"][0]["id"]

    third = _set(c, sub_id, "One.", "Two.")
    assert [s["text"] for s in third["stipulations"]] == ["One.", "Two."]
    assert third["stipulations"] == _get(c, sub_id)["stipulations"]


def test_clearing_the_list_returns_an_empty_list(client_factory) -> None:
    c = client_factory(module_roles=MEMBER)
    sub_id = _complete_review(with_major_finding=True)
    c.post(f"/api/submissions/{sub_id}/determination/run")
    _set(c, sub_id, "Something.")
    cleared = _set(c, sub_id)
    assert cleared["stipulations"] == []
    assert _get(c, sub_id)["stipulations"] == []


def test_the_other_writers_on_the_panel_answer_with_their_write(client_factory) -> None:
    """Same class of bug, the other two collections `build_state` reads:
    `det.letters` after a draft and `det.revisions` after a resubmission."""
    c = client_factory(module_roles=MEMBER)
    sub_id = _complete_review(with_major_finding=True)
    c.post(f"/api/submissions/{sub_id}/determination/run")
    _set(c, sub_id, "Revise the consent form.")
    r = c.post(
        f"/api/submissions/{sub_id}/determination/decision",
        json={"outcome": "contingent", "rationale": "deficient"},
    )
    assert r.status_code == 200, r.text

    drafted = c.post(f"/api/submissions/{sub_id}/determination/letter").json()
    assert drafted["letter"] is not None
    assert drafted["letter"] == _get(c, sub_id)["letter"]

    revised = c.post(
        f"/api/submissions/{sub_id}/determination/revision",
        json={"pi_response": "Revised as asked."},
    ).json()
    assert [rv["cycle"] for rv in revised["revisions"]] == [1]
    assert revised["revisions"] == _get(c, sub_id)["revisions"]
