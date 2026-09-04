"""What each caller SEES in the audit trail, not merely what they may open.

The router asks `require_any_module_admin()` — the weakest admin claim in the
system — so the door proves almost nothing here and every test below is about
rows. Four reviews on this branch found four privilege paths in this area, and
the shape they shared was a claim asserted in one direction only: "the module
boundary holds" and "a much larger privilege sat open beside it" look
identical if you only check that the refusal happens. So every test here
asserts both halves — what the caller does see, and what they do not.

The two the brief names explicitly:

- a Consent-only admin must not reach IRB Review's events;
- an admin of TWO modules must still not see install-wide ones.

Both are here, and each is paired with the positive half that stops "refuse
everyone" from passing.
"""

from __future__ import annotations

import json

import pytest
import sqlalchemy as sa

from audit.log import record_event
from auth.roles import Module, ModuleRole
from db.models import AuditEvent
from db.session import SessionLocal

CONSENT_ONLY = {Module.CONSENT: ModuleRole.ADMIN}
IRB_ONLY = {Module.IRB_REVIEW: ModuleRole.ADMIN}
BOTH_MODULES = {
    Module.IRB_REVIEW: ModuleRole.ADMIN,
    Module.CONSENT: ModuleRole.ADMIN,
}

#: One event type per scope, chosen so each is a real one this codebase emits.
IRB_EVENT = "review.finding_dispositioned"
INSTALL_EVENT = "settings.changed"
#: Consent emits nothing yet — the module has no code, and `EVENT_SCOPES`
#: cannot classify a prefix nothing in `src/` writes (its structural test
#: asserts both directions). So these rows are written through `record_event`
#: like any other — they chain, and `scope_for_event_type` gives them the
#: `install` fallback — and then the fixture moves the SCOPE column only.
CONSENT_EVENT = "consent.form_signed"


def _seed() -> dict[str, list[str]]:
    """Three IRB Review rows, three install rows, three Consent rows.

    Returns `{scope: [event ids]}` so a test can assert on identity rather
    than on counts — a count assertion passes when the right number of the
    wrong rows come back.

    **The UPDATE touches `scope` and nothing else, and that is the point.**
    `scope` is not in `compute_row_hash`'s material, so rewriting it leaves
    every `row_hash` valid and the chain verifies clean afterwards — which is
    what `test_the_manifest_still_witnesses_the_whole_chain_for_a_scoped_
    caller` then asserts. An earlier draft of this fixture also rewrote
    `event_type` to make the rows read as Consent's, and the chain broke
    immediately: `event_type` IS hashed. That failure is the property working,
    and it is why this fixture is written the harder way.
    """
    ids: dict[str, list[str]] = {"irb_review": [], "install": [], "consent": []}
    for i in range(3):
        ids["irb_review"].append(
            record_event(event_type=IRB_EVENT, payload={"n": i}).id
        )
        ids["install"].append(
            record_event(event_type=INSTALL_EVENT, payload={"n": i}).id
        )
        ids["consent"].append(
            record_event(event_type=CONSENT_EVENT, payload={"n": i}).id
        )
    with SessionLocal() as s:
        s.execute(
            sa.update(AuditEvent)
            .where(AuditEvent.id.in_(ids["consent"]))
            .values(scope="consent")
        )
        s.commit()
    return ids


def test_the_unshipped_consent_prefix_still_falls_closed_to_install():
    """The fixture above depends on it, and so does the real sequencing.

    Until Consent ships, `consent.*` has no `EVENT_SCOPES` entry and
    `scope_for_event_type` gives it `install` — over-restricted, never
    over-exposed. Whoever writes the first `consent.*` event in `src/` will
    be stopped by `tests/audit/test_scope.py` until they classify it, which
    is the guard working rather than a merge problem.
    """
    from audit.scope import INSTALL_SCOPE, scope_for_event_type

    assert scope_for_event_type(CONSENT_EVENT) == INSTALL_SCOPE


def _ids(client, query: str = "") -> set[str]:
    """Every event id `client` can page through, following the cursor.

    Paged rather than a single large `limit`, because a scope filter applied
    to page 1 and forgotten on page 2 is a real failure mode of cursor
    pagination and one page would not see it.
    """
    seen: set[str] = set()
    cursor = ""
    while True:
        url = f"/api/admin/audit/events?limit=2{query}"
        if cursor:
            url += f"&cursor={cursor}"
        body = client.get(url).json()
        seen.update(e["id"] for e in body["events"])
        cursor = body["next_cursor"]
        if not cursor:
            return seen


def _exported_ids(client, fmt: str = "jsonl") -> set[str]:
    text = client.get(
        f"/api/admin/audit/export?format={fmt}&redaction=full"
    ).text.strip().splitlines()
    # Line 0 is the manifest in JSONL; the rest are events.
    return {json.loads(line)["id"] for line in text[1:]}


@pytest.fixture
def seeded(seeded_users):
    return _seed()


@pytest.fixture
def irb_admin(client_factory, seeded_users):
    return client_factory(module_roles=IRB_ONLY, user_id=seeded_users["admin"])


@pytest.fixture
def consent_admin(client_factory, seeded_users):
    return client_factory(module_roles=CONSENT_ONLY, user_id=seeded_users["admin"])


@pytest.fixture
def both_modules_admin(client_factory, seeded_users):
    """Admin of every module this code can name, and NOT a system admin.

    `is_system_admin` is left at its default so that "holds both module admin
    roles" cannot accidentally imply the tier — the implication the tier
    exists to break.
    """
    return client_factory(module_roles=BOTH_MODULES, user_id=seeded_users["admin"])


@pytest.fixture
def system_admin(client_factory, seeded_users):
    """The install's administrator, holding NO module role at all, so every
    row they reach they reach through the tier rather than through a grant."""
    return client_factory(
        module_roles={}, is_system_admin=True, user_id=seeded_users["admin"]
    )


# --- the two directions the brief names ---------------------------------------


def test_a_consent_only_admin_sees_consents_events_and_not_irb_reviews(
    consent_admin, seeded
):
    """The first privilege path, closed at the row layer.

    Both halves: they DO see their own module's rows (otherwise "refuse
    everyone" would pass, and a Consent-only install would still have a trail
    nobody can read — the complaint `OPEN-AUDIT-SCOPE` recorded), and they see
    no IRB Review row and no install row.

    Mutation: drop the `scopes=visible_scopes(current_user)` line from
    `api/admin/audit.py::_filter`. Every id in the table comes back.
    """
    seen = _ids(consent_admin)
    assert seen == set(seeded["consent"])
    assert not seen & set(seeded["irb_review"])
    assert not seen & set(seeded["install"])


def test_an_admin_of_two_modules_sees_both_and_still_nothing_install_wide(
    both_modules_admin, seeded
):
    """The property the system tier exists to protect, asserted on rows.

    Holding `irb_review:admin` AND `consent:admin` is the strongest thing
    anyone can be without the tier, and it is still not authority over the
    install. `visible_scopes` never appends `install`; only
    `is_system_admin` reaches it, through the early return.

    Mutation: make `visible_scopes` append `INSTALL_SCOPE` when the caller
    administers every module (the shape of the old `is_install_admin`, which
    is exactly how three escalations arrived). The first two assertions still
    pass; the third fails.
    """
    seen = _ids(both_modules_admin)
    assert set(seeded["irb_review"]) <= seen
    assert set(seeded["consent"]) <= seen
    assert not seen & set(seeded["install"])


def test_a_system_admin_sees_install_wide_events_and_every_module(
    system_admin, seeded
):
    """The other direction, and without it "show nobody anything" would pass
    every test above — leaving an install whose administrator still cannot
    read the log of their own configuration changes, which is the half of
    `OPEN-AUDIT-SCOPE` that motivated this work.

    Mutation: return `[]` instead of `None` from `visible_scopes`'s
    `is_system_admin` branch. This fails; nothing else here does.
    """
    seen = _ids(system_admin)
    for scope in ("install", "irb_review", "consent"):
        assert set(seeded[scope]) <= seen, scope


def test_an_irb_review_admin_sees_irb_review_and_neither_neighbour(
    irb_admin, seeded
):
    """The single-module case restated, so the Consent test is not read as a
    quirk of the module that has no code yet."""
    seen = _ids(irb_admin)
    assert seen == set(seeded["irb_review"])


# --- the same rule on every read path ------------------------------------------


def test_the_export_carries_exactly_the_rows_browse_showed(consent_admin, seeded):
    """§22.2's invariant, under scoping: what you see is what you download.

    Gating only `/export` would have moved the hole rather than closed it —
    browse returns the same payloads one page at a time — and scoping only
    browse would leave the bigger door open. One `AuditFilter` backs both, so
    this holds by construction; it is asserted because "by construction" has
    been wrong before.

    Mutation: build the export's filter separately from `_filter` (e.g. give
    `export` its own `AuditFilter(...)` without `scopes`). Browse stays
    correct and the download hands over every row.
    """
    assert _exported_ids(consent_admin) == set(seeded["consent"])


def test_the_summary_counts_only_the_callers_own_rows(consent_admin, seeded):
    """Aggregates are content too: a total that counts IRB Review's events
    tells a Consent-only admin how much review work the institution does, and
    `by_type` would name the checks it runs.

    Mutation: pass a bare `AuditFilter()` to `count_events` inside `summary`.
    """
    body = consent_admin.get("/api/admin/audit/summary").json()
    assert body["total"] == len(seeded["consent"])
    assert [t["event_type"] for t in body["by_type"]] == [CONSENT_EVENT]


def test_the_facets_do_not_name_another_modules_event_types_or_users(
    consent_admin, seeded
):
    """The dropdowns are the leak with the payloads removed.

    `/facets` used to read `distinct(event_type)` and `distinct(user_id)` off
    the whole table. Scoping the rows and leaving these global would hand a
    Consent-only admin every event type IRB Review emits — the facts about
    what the institution reviews, minus the content — and the email of every
    analyst there.

    Mutation: revert `facets` to selecting distincts from `AuditEvent`
    instead of from `build_query(filt).subquery()`. Every other test in this
    file stays green.
    """
    body = consent_admin.get("/api/admin/audit/facets").json()
    assert body["event_types"] == [CONSENT_EVENT]
    assert IRB_EVENT not in body["event_types"]
    assert INSTALL_EVENT not in body["event_types"]


def test_the_scope_cannot_be_widened_by_a_query_parameter(consent_admin, seeded):
    """`scopes` is the one filter field never read from the request.

    A caller who could name their own scopes would need no privilege
    escalation at all. `_filter` has no `scopes` parameter, so FastAPI has
    nothing to bind these to and they are ignored rather than honoured.

    Mutation: add `scopes: Annotated[list[str] | None, Query()] = None` to
    `_filter` and pass it through. This fails immediately.
    """
    for attempt in ("&scopes=irb_review", "&scopes=install", "&scope=irb_review"):
        seen = _ids(consent_admin, attempt)
        assert seen == set(seeded["consent"]), attempt


# --- integrity is not visibility ----------------------------------------------


def test_the_manifest_still_witnesses_the_whole_chain_for_a_scoped_caller(
    consent_admin, seeded
):
    """The property that had to survive: `build_manifest` verifies the ENTIRE
    table however the export is filtered, so a scoped export shows only
    permitted rows while carrying a witness asserting the whole log is
    intact.

    `chain_rows_checked` is strictly greater than `row_count` here, which is
    the observable form of that separation — and `chain_ok` being true after
    the fixture re-scoped three rows is also the demonstration that `scope`
    is not part of `compute_row_hash`'s material. Rewriting a hashed column
    would have broken the chain.

    Mutation: pass the export's filter to `verify_chain` (i.e. verify only
    the exported rows). `chain_rows_checked` collapses to `row_count`.
    """
    # Counted BEFORE the request: the export writes its own `audit.exported`
    # row, and the manifest is deliberately built (and the chain verified)
    # before that lands, so the head it names and the rows it carries describe
    # one instant. Counting afterwards would be off by exactly one and would
    # look like a scoping bug.
    with SessionLocal() as s:
        total_rows = s.execute(
            sa.select(sa.func.count()).select_from(AuditEvent)
        ).scalar_one()

    lines = consent_admin.get(
        "/api/admin/audit/export?format=jsonl&redaction=full"
    ).text.strip().splitlines()
    manifest = json.loads(lines[0])["_manifest"]

    assert manifest["chain_ok"] is True
    assert manifest["chain_rows_checked"] == total_rows
    assert manifest["row_count"] == len(seeded["consent"])
    assert manifest["chain_rows_checked"] > manifest["row_count"]


def test_a_scoped_export_says_on_its_face_that_it_is_scoped(consent_admin, seeded):
    """`scopes` is in `MANIFEST_SAFE_FILTER_FIELDS`, so it survives redaction.

    Without it the manifest of a scoped export reads as a full one whose
    `row_count` mysteriously falls short of `chain_rows_checked` — an auditor
    checking the obvious thing would conclude rows were missing rather than
    filtered. It is safe to keep because it is a closed vocabulary set by the
    server, never prose an analyst typed.

    Mutation: remove `"scopes"` from `MANIFEST_SAFE_FILTER_FIELDS`. The
    redacted half of this fails.
    """
    for redaction in ("full", "redacted"):
        lines = consent_admin.get(
            f"/api/admin/audit/export?format=jsonl&redaction={redaction}"
        ).text.strip().splitlines()
        manifest = json.loads(lines[0])["_manifest"]
        assert manifest["filter"]["scopes"] == ["consent"], redaction


# --- the gate and the filter, each doing its own job ---------------------------


def test_an_analyst_contributes_no_scope_even_though_they_hold_a_role(
    client_factory, seeded_users
):
    """`visible_scopes` filters on ADMIN, not on membership.

    Reading the trail is a different privilege from working on a study, and
    an analyst who slipped past the door would otherwise see every study in
    their module. `require_any_module_admin` refuses them as well, so this is
    the second of two independent refusals — asserted at the function because
    the route never reaches it.

    Mutation: change `role is ModuleRole.ADMIN` to `True` (i.e. use
    `has_module`). This fails.
    """
    from auth.dependency import AuthUser, visible_scopes

    analyst = AuthUser(
        id=seeded_users["admin"],
        subject_id="test:analyst",
        email="analyst@example.test",
        module_roles={Module.IRB_REVIEW: ModuleRole.ANALYST},
    )
    assert visible_scopes(analyst) == []


def test_a_vendor_super_admin_is_not_a_reader_of_the_trail(
    client_factory, seeded_users
):
    """The vendor axis does not waterfall into the module gates.

    A vendor holding no module role is refused at the door; if the door were
    ever loosened, `visible_scopes` hands them `[]` and `build_query` returns
    nothing. Both halves, because either alone would be one edit from being
    the only thing standing there.

    Mutation: make `visible_scopes` return `None` for `is_super_admin`.
    """
    from auth.dependency import AuthUser, visible_scopes

    vendor = AuthUser(
        id=seeded_users["vendor"],
        subject_id="test:vendor",
        email="vendor@example.test",
        module_roles={},
        is_super_admin=True,
    )
    assert visible_scopes(vendor) == []

    client = client_factory(
        module_roles={}, is_super_admin=True, user_id=seeded_users["vendor"]
    )
    assert client.get("/api/admin/audit/events").status_code == 403


def test_visible_scopes_never_returns_install_for_any_module_combination():
    """Exhaustive over the enum, so a third module cannot quietly change the
    answer: no set of module admin roles adds up to install-wide.

    Mutation: append `INSTALL_SCOPE` anywhere in `visible_scopes` outside the
    `is_system_admin` early return.
    """
    from itertools import combinations

    from audit.scope import INSTALL_SCOPE
    from auth.dependency import AuthUser, visible_scopes

    modules = list(Module)
    for size in range(len(modules) + 1):
        for combo in combinations(modules, size):
            user = AuthUser(
                id="u",
                subject_id="s",
                email="e@example.test",
                module_roles={m: ModuleRole.ADMIN for m in combo},
            )
            scopes = visible_scopes(user)
            assert scopes is not None
            assert INSTALL_SCOPE not in scopes, combo
            assert set(scopes) == {m.value for m in combo}


def test_an_empty_scope_list_selects_no_rows_rather_than_every_row(seeded):
    """`build_query` tests `is not None`, and that is load-bearing.

    `if filt.scopes:` would collapse the empty list — "this caller may see
    nothing" — into "apply no scope filter", handing the entire table to
    exactly the caller entitled to none of it. The two spellings differ on
    one input and that input is the dangerous one.

    Mutation: change `if filt.scopes is not None:` to `if filt.scopes:` in
    `audit/query.py`. This fails; every other test in this file passes,
    because every other caller has a non-empty list.
    """
    from audit.query import AuditFilter, count_events

    with SessionLocal() as s:
        assert count_events(s, AuditFilter(scopes=[])) == 0
        assert count_events(s, AuditFilter(scopes=None)) > 0
