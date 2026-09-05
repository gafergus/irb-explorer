"""The screen an administrator switches a product on from.

**Who may use it is the first thing asserted.** Enabling a module IS the
commercial control (spec decision 10), and the plan assigned it to the vendor
super-admin — which predates the tier work. It is a **system administrator's**
action: an institution must not need the vendor on the phone to switch on a
product it bought, and the vendor axis is time-limited setup and diagnostics
that never reaches subject data.

**Two facts, shown as two facts.** `installed` (is the code here) and
`enabled` (is there an entitlement row) fail independently and have different
fixes — a deployment and a click. An operator debugging "why is Consent
missing" needs to know which one is false, and one combined status is exactly
what would hide it.
"""

from __future__ import annotations

import pytest

from auth.roles import Module, ModuleRole
from modules.entitlement import is_enabled

BOTH_MODULE_ADMIN = {Module.IRB_REVIEW: ModuleRole.ADMIN, Module.CONSENT: ModuleRole.ADMIN}
IRB_ADMIN = {Module.IRB_REVIEW: ModuleRole.ADMIN}


@pytest.fixture
def consent_code_absent(monkeypatch: pytest.MonkeyPatch) -> None:
    """Consent, entitled or not, with its code nowhere on disk.

    Both modules are bundled today, so the "enabled a module before deploying
    the image that carries it" case cannot be staged by deleting a directory —
    the code is in the release. `discover` is therefore patched at the two
    places that ask it, and it has to be both: `activation` decides the refusal
    and the API decides what the screen shows, so patching one would leave the
    other reporting the opposite of what the test is about.
    """
    from modules.registry import discover as real_discover

    def only_irb():
        return {m: d for m, d in real_discover().items() if m is not Module.CONSENT}

    monkeypatch.setattr("modules.activation.discover", only_irb)
    monkeypatch.setattr("api.admin.modules.discover", only_irb)


def _audit_types() -> list[str]:
    from db.models import AuditEvent
    from db.session import SessionLocal

    with SessionLocal() as session:
        return [e.event_type for e in session.query(AuditEvent).all()]


# --- who may use this --------------------------------------------------------


def test_an_admin_of_every_module_still_cannot_enable_one(client_factory) -> None:
    """The sentence the system tier exists to make true, at this endpoint.

    Holding `irb_review:admin` AND `consent:admin` is not administering the
    install, and enabling a product is an install-wide act.

    Mutation: move this router onto `require_any_module_admin` (which is what
    `require_install_admin` used to mean). This returns 200 and the structural
    test in `tests/auth/test_router_scoping.py` fails beside it.
    """
    client = client_factory(module_roles=BOTH_MODULE_ADMIN)
    assert client.post("/api/admin/modules/consent/enable").status_code == 403


def test_an_admin_of_every_module_cannot_even_read_the_list(client_factory) -> None:
    """Reading is gated too, and deliberately: this list names every module in
    the release, so it answers "what did this institution buy" — the fact
    `require_module_member`'s 404 keeps from an admin of another module.

    Mutation: move the GET onto the any-admin router "so admins can see what
    they have". A Consent-only admin then learns IRB Review is installed.
    """
    client = client_factory(module_roles=BOTH_MODULE_ADMIN)
    assert client.get("/api/admin/modules").status_code == 403


def test_a_vendor_super_admin_is_not_a_way_in(client_factory) -> None:
    """The separate axis, asserted as separate. Vendor elevation is setup and
    diagnostics; the institution's purchasing decisions are not it.

    Mutation: gate this router on `require_super_admin` as the plan said.
    """
    client = client_factory(is_super_admin=True)
    assert client.post("/api/admin/modules/consent/enable").status_code == 403


def test_a_system_admin_can_enable_a_module(client_factory, seeded_users) -> None:
    client = client_factory(is_system_admin=True)
    response = client.post("/api/admin/modules/consent/enable")
    assert response.status_code == 200
    assert response.json()["state"]["enabled"] is True
    assert is_enabled(Module.CONSENT) is True


# --- what the list says ------------------------------------------------------


def test_listing_shows_code_presence_and_entitlement_separately(
    client_factory, consent_code_absent
) -> None:
    """Both fields, and both directions.

    IRB Review is installed and off; Consent is neither. A screen showing one
    combined status could not distinguish "not deployed" from "not bought",
    which are the two states an operator is trying to tell apart.

    Mutation: report `installed = enabled`, or drop either field. One of the
    four assertions below fails whichever way it is collapsed.
    """
    client = client_factory(is_system_admin=True)
    listed = {m["id"]: m for m in client.get("/api/admin/modules").json()}

    assert listed["irb_review"]["installed"] is True
    assert listed["irb_review"]["enabled"] is False
    assert listed["consent"]["installed"] is False
    assert listed["consent"]["enabled"] is False


def test_a_module_with_no_code_is_still_listed(
    client_factory, consent_code_absent
) -> None:
    """It has to be, or "absent" and "off" are the same screen: a module that
    is missing because nobody deployed it would simply not appear, which is
    what "off" looks like too.

    Mutation: build the list from `discover()` instead of the `Module` enum.
    """
    client = client_factory(is_system_admin=True)
    assert [m["id"] for m in client.get("/api/admin/modules").json()] == [
        "irb_review",
        "consent",
    ]


def test_the_list_says_which_modules_ship_in_the_release(client_factory) -> None:
    """`bundled` is what the screen needs to know not to offer a removal it
    cannot perform. Both modules are bundled today, and that is the answer the
    UI is entitled to rather than one it infers.

    Mutation: hardcode `bundled: False`. `test_uninstalling_a_bundled_module_
    is_refused` still passes (the server checks the registry, not this field),
    and the UI would offer a button that always 409s — which is why this is
    asserted separately from the refusal.
    """
    client = client_factory(is_system_admin=True)
    listed = {m["id"]: m for m in client.get("/api/admin/modules").json()}
    assert listed["irb_review"]["bundled"] is True
    assert listed["consent"]["bundled"] is True


# --- enabling, disabling, and refusing ---------------------------------------


def test_enabling_a_module_with_no_code_is_refused(
    client_factory, consent_code_absent
) -> None:
    """The container operator who enabled Consent before deploying the image
    carrying it. Entitlement cannot mount what is not there, so the refusal
    happens here rather than at a boot that silently serves less.

    Mutation: have `enable` call `entitlement.set_enabled` directly instead of
    `activation.activate`. The row is then written for a module with no code,
    and this 422 becomes a 200.
    """
    client = client_factory(is_system_admin=True)
    response = client.post("/api/admin/modules/consent/enable")
    assert response.status_code == 422
    assert "no code is installed" in response.json()["detail"]
    assert is_enabled(Module.CONSENT) is False


def test_an_unknown_module_id_is_a_404(client_factory) -> None:
    client = client_factory(is_system_admin=True)
    assert client.post("/api/admin/modules/billing/enable").status_code == 404


def test_disabling_switches_it_off_and_keeps_its_tables(
    client_factory, seeded_users, db_engine
) -> None:
    """Deactivation is not retention. A module switched back on must find its
    records where it left them, so nothing here drops a table.

    Mutation: make `disable` drop the module's tables (or call a downgrade).
    `consent_documents` disappears and this fails — the assertion is what
    `modules/activation.py`'s structural no-drop test cannot make about the
    API layer.
    """
    import sqlalchemy as sa

    client = client_factory(is_system_admin=True)
    client.post("/api/admin/modules/consent/enable")
    response = client.post("/api/admin/modules/consent/disable")

    assert response.status_code == 200
    assert response.json()["state"]["enabled"] is False
    assert is_enabled(Module.CONSENT) is False
    assert "consent_documents" in sa.inspect(db_engine).get_table_names()


def test_the_response_says_a_restart_is_needed(client_factory, seeded_users) -> None:
    """`app.py` mounts `active()` once at construction, so an enable changes
    the entitlement now and the routes at the next process start. Saying so is
    the difference between a product with a documented step and one that looks
    broken when the admin refreshes.

    Mutation: hardcode `restart_required: True`. The second assertion — a
    second enable of an already-enabled module changes nothing and needs no
    restart — fails.
    """
    client = client_factory(is_system_admin=True)
    assert client.post("/api/admin/modules/consent/enable").json()["restart_required"]
    assert not client.post("/api/admin/modules/consent/enable").json()["restart_required"]


def test_uninstalling_a_bundled_module_is_refused(
    client_factory, seeded_users
) -> None:
    """A bundled module's code ships in the release and is still there
    afterwards, so an uninstall here would report a removal that did not
    happen. Refused with the alternative named, rather than performed as a
    silent disable.

    Mutations, both of which fail this: call `activation.uninstall`
    unconditionally; or drop the endpoint's `bundled` check and let the
    frontend decide (the API is what has to refuse — the button is not the
    control).
    """
    client = client_factory(is_system_admin=True)
    client.post("/api/admin/modules/consent/enable")

    response = client.delete("/api/admin/modules/consent")
    assert response.status_code == 409
    assert "cannot be removed here" in response.json()["detail"]
    # And it did not quietly disable the module on the way to refusing.
    assert is_enabled(Module.CONSENT) is True


# --- what the trail says -----------------------------------------------------


def test_enabling_and_disabling_are_audited(client_factory, seeded_users) -> None:
    """The commercial control leaves a trail, which is the whole reason this
    goes through `activation` rather than `entitlement.set_enabled` — that
    function writes no event by design.

    Mutation: call `set_enabled` from either endpoint. Its event disappears
    from this list.
    """
    client = client_factory(is_system_admin=True)
    client.post("/api/admin/modules/consent/enable")
    client.post("/api/admin/modules/consent/disable")

    types = _audit_types()
    assert "module.enabled" in types
    assert "module.disabled" in types


def test_a_refused_uninstall_writes_no_uninstalled_event(
    client_factory, seeded_users
) -> None:
    """A refusal is not an act. Mutation: record the event before the bundled
    check, and the trail claims a removal that never happened."""
    client = client_factory(is_system_admin=True)
    client.post("/api/admin/modules/consent/enable")
    client.delete("/api/admin/modules/consent")
    assert "module.uninstalled" not in _audit_types()
