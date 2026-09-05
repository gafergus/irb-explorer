"""The screen an administrator switches a product on from.

**Who may use it is the first thing asserted.** Enabling a module IS the
commercial control (spec decision 10), and the plan assigned it to the vendor
super-admin — which predates the tier work. It is a **system administrator's**
action: an institution must not need the vendor on the phone to switch on a
product it bought, and the vendor axis is time-limited setup and diagnostics
that never reaches subject data.

**Five facts, shown as five facts.** `installed` (is the code here),
`enabled` (is there an entitlement row) and `availability` (has anybody ever
decided about this module) fail independently and have three different fixes:
a deployment, a click, and a purchase order; `code_present` and `installable`
say what may be DONE about a row rather than what is true of it. An operator
debugging "why is Consent missing" needs to know which one is false, and one
combined status is exactly what would hide it.

**Reading the list is open to every administrator (2026-09-05), and that is a
reversal.** It was system-admin-only because the list names what the
institution bought; the product decision is that naming what they have NOT
bought is the point. The tests below assert both halves, because only the
first is obvious: the list shows everything, and a module the institution does
not have still 404s at its own endpoints.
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
    the code is in the release. Presence is therefore patched at the two places
    that ask about it, and it has to be both: `activation` decides the refusal
    and the API decides what the screen shows, so patching one would leave the
    other reporting the opposite of what the test is about.

    `registry.present` is the one patched, not `discover`: `discover` reads it,
    so this stages a module whose code is genuinely absent rather than one that
    has merely been marked removed — which is the distinction the API now
    reports and this fixture must not blur.
    """
    from modules.registry import present as real_present

    def only_irb():
        return {m: d for m, d in real_present().items() if m is not Module.CONSENT}

    monkeypatch.setattr("modules.registry.present", only_irb)
    monkeypatch.setattr("api.admin.modules.present", only_irb)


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


def test_any_module_admin_can_read_the_whole_list(client_factory) -> None:
    """Reversed on purpose, 2026-09-05. It used to be system-admin-only on the
    reasoning that the list names what the institution bought; the product
    decision is that showing an administrator the modules they do NOT have is
    how they learn those modules exist.

    Visible is not reachable, and that is the load-bearing half — asserted
    separately by `test_a_module_that_is_only_available_still_404s_at_its_
    endpoints`. Without that second test this one would be exactly the
    regression the old gate existed to prevent.

    Mutation: move the GET back onto `require_system_admin` (or delete
    `catalog_router` and let it inherit the write router's gate). This 200
    becomes a 403, and `tests/auth/test_router_scoping.py` fails beside it.
    """
    client = client_factory(module_roles=IRB_ADMIN)
    response = client.get("/api/admin/modules")
    assert response.status_code == 200
    assert {m["id"] for m in response.json()} >= {"irb_review", "consent"}


def test_reading_the_list_still_needs_to_be_an_admin_of_something(
    client_factory,
) -> None:
    """"Everyone who can see the admin surface" is not everyone. An analyst
    holds no admin role anywhere and reaches no admin screen, so the catalogue
    is not a sales page published to every account holder.

    Mutation: gate `catalog_router` on `get_current_user`. This 403 becomes a
    200 for a plain analyst.
    """
    from auth.roles import ModuleRole

    client = client_factory(module_roles={Module.IRB_REVIEW: ModuleRole.ANALYST})
    assert client.get("/api/admin/modules").status_code == 403


def test_a_module_admin_still_cannot_change_anything(client_factory) -> None:
    """The read gate loosened; the write gate did not. Enabling is the
    commercial control and installing puts executable code in the process.

    Mutation: mount every route on `catalog_router`. All four of these become
    200/422 instead of 403.
    """
    client = client_factory(module_roles=BOTH_MODULE_ADMIN)
    assert client.post("/api/admin/modules/consent/enable").status_code == 403
    assert client.post("/api/admin/modules/consent/disable").status_code == 403
    assert client.post("/api/admin/modules/consent/install").status_code == 403
    assert client.delete("/api/admin/modules/consent").status_code == 403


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


def test_the_list_does_not_say_which_modules_ship_in_the_release(
    client_factory,
) -> None:
    """`bundled` is gone. It existed so the UI could hide a Remove button it
    could not perform; removal now works for every module, and whether a
    module's code arrived in the release or in a pack is our release
    engineering rather than a fact the institution has any use for.

    Mutation: re-add `bundled` to `ModuleState`. This fails, and so does the
    key-set test below — which is the one that makes the rule general rather
    than a ban on one field name.
    """
    client = client_factory(is_system_admin=True)
    for row in client.get("/api/admin/modules").json():
        assert "bundled" not in row


def test_the_list_leaks_nothing_beyond_name_description_and_availability(
    client_factory,
) -> None:
    """An exact key set, because the list is now shown to administrators of
    modules the institution may not own. No pricing, no customer data, no
    internal identifier beyond the module id, and never the catalog's download
    URL or sha256 — `url_installable` is the one bit of that the screen needs,
    and it is a bit rather than a URL.

    Mutation: add `url`, `sha256`, `price` or `customer_id` to `ModuleState`,
    or return the `ModulePackSpec` straight out of the catalog. This fails on
    the exact-equality, which is why it is equality and not a subset check.
    """
    client = client_factory(is_system_admin=True)
    rows = client.get("/api/admin/modules").json()
    assert rows
    for row in rows:
        assert set(row) == {
            "id",
            "display_name",
            "description",
            "installed",
            "code_present",
            "enabled",
            "availability",
            "version",
            "url_installable",
            "installable",
        }


def test_a_module_nobody_decided_about_reads_as_available_not_owned(
    client_factory,
) -> None:
    """The third state. Consent's code is bundled, so `installed` is True on
    every install including the ones that never bought it — which is exactly
    why availability is driven by the entitlement RECORD and not by code
    presence.

    Mutation: derive `availability` from `installed`. Consent then reads
    "owned" on an install that has never heard of it, and the screen can no
    longer offer anything to buy.
    """
    client = client_factory(is_system_admin=True)
    listed = {m["id"]: m for m in client.get("/api/admin/modules").json()}
    assert listed["consent"]["installed"] is True
    assert listed["consent"]["availability"] == "available"


def test_deciding_either_way_makes_a_module_owned(client_factory, seeded_users) -> None:
    """A disable is still ownership: they bought it and switched it off.

    Mutation: use `is_enabled` instead of `entitlement_recorded`. Disabling a
    module would move it back to "available", i.e. offer to sell the customer
    something they already own.
    """
    client = client_factory(is_system_admin=True)
    client.post("/api/admin/modules/consent/enable")
    client.post("/api/admin/modules/consent/disable")
    listed = {m["id"]: m for m in client.get("/api/admin/modules").json()}
    assert listed["consent"]["enabled"] is False
    assert listed["consent"]["availability"] == "owned"


def test_a_catalog_only_module_is_listed_and_is_not_installable(
    client_factory, extra_catalog_module
) -> None:
    """A module a LATER release will carry. It appears — that is the whole
    reason the list is the union of the enum and the catalog — and every write
    path 404s, because this release could not run it if it tried.

    Mutation: build the list from the `Module` enum alone. The row disappears
    and the vendor cannot announce a product without shipping a release.
    """
    client = client_factory(is_system_admin=True)
    listed = {m["id"]: m for m in client.get("/api/admin/modules").json()}
    assert listed["billing"]["availability"] == "available"
    assert listed["billing"]["installed"] is False
    assert listed["billing"]["display_name"] == "Billing"
    assert client.post("/api/admin/modules/billing/install").status_code == 404


def test_a_module_that_is_only_available_still_404s_at_its_endpoints(
    client_factory,
) -> None:
    """Visible must not mean reachable, and this is the assertion that makes
    the loosened read gate safe rather than a leak.

    Consent is listed to this caller (the test above) and is not entitled, so
    `registry.active()` excludes it, so `app.py` mounts nothing for it. The
    404 comes from there being no route at all — not from a gate deciding to
    refuse — which is why it holds for a system administrator too, the one
    caller no gate would have refused.

    Mutations, both of which fail this: mount `discover()` instead of
    `active()` in `app.py`; or have the admin list mount anything it names.
    """
    client = client_factory(is_system_admin=True)
    assert client.get("/api/consent/status").status_code == 404
    paths = [r.path for r in client.app.routes if hasattr(r, "path")]
    assert not [p for p in paths if p.startswith("/api/consent")]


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


def test_a_failing_migration_is_answered_to_the_operator_not_logged_as_a_crash(
    client_factory, failing_installed_module, seeded_users
) -> None:
    """The failure the whole install → migrate → entitle ordering exists for,
    at the layer where somebody reads the answer.

    A pack whose chain will not apply is a DESIGNED outcome: the module stays
    off, the app keeps serving, and the person who installed the pack is the
    one who can fix it. `activate` re-raised the migration's own exception,
    nothing at this layer had a type to catch, and it arrived as a 500 — "the
    server broke" about the one failure that broke nothing, and the one message
    that makes an operator escalate rather than rebuild the pack.

    All four assertions matter and none of them substitutes for another: the
    status is actionable, the detail names the failure (alembic's words, not a
    summary — the revision that refused is the only part they can act on), the
    module is still off, and the install is still answering.

    Mutation: drop `ModuleMigrationError` from `_activate_or_422`'s except
    clause. The RuntimeError escapes the route; `TestClient` re-raises it and
    this test errors out, which is exactly what a 500 is in production.
    """
    client = client_factory(is_system_admin=True)
    response = client.post("/api/admin/modules/consent/enable")

    assert response.status_code == 422
    assert "cannot apply" in response.json()["detail"]
    assert is_enabled(Module.CONSENT) is False
    assert client.get("/api/admin/modules").status_code == 200


def test_a_pack_that_will_not_migrate_is_refused_through_the_install_door_too(
    client_factory, failing_installed_module, seeded_users, tmp_path
) -> None:
    """The same failure through the other door, because a failure mode handled
    at one entrance and not the other is not handled.

    This is the realistic shape of it: an administrator uploads a pack they
    built, the archive is fine, the code lands, and the chain refuses. The pack
    stays on disk on purpose — a fixed pack resumes from the revision that DID
    apply — so what has to be true afterwards is that they were told why, and
    that nothing was switched on.

    `failing_installed_module` is the sanctioned double (see conftest): the
    archive uploaded here is a valid pack, and the chain that refuses is put in
    front of `activate` rather than built into the tarball, because building it
    in would test the pack format again rather than the endpoint's answer.

    Mutation: revert `_install_then_activate` to catching `ValueError` only.
    The upload 500s and the audit trail says a module was installed with
    nothing saying why it is not running.
    """
    import tarfile

    tree = tmp_path / "pack"
    tree.mkdir()
    (tree / "__init__.py").write_text(
        "from auth.roles import Module\n"
        "from modules import ModuleDescriptor\n\n"
        'DESCRIPTOR = ModuleDescriptor(id=Module("consent"), display_name="Consent")\n'
    )
    archive = tmp_path / "consent.tar.gz"
    with tarfile.open(archive, "w:gz") as tar:
        tar.add(tree / "__init__.py", arcname="__init__.py")

    client = client_factory(is_system_admin=True)
    with archive.open("rb") as handle:
        response = client.post(
            "/api/admin/modules/consent/install-file",
            files={"file": ("consent.tar.gz", handle, "application/gzip")},
        )

    assert response.status_code == 422
    assert "cannot apply" in response.json()["detail"]
    assert is_enabled(Module.CONSENT) is False
    assert "module.migration_failed" in _audit_types()
    assert "module.enabled" not in _audit_types()
    assert client.get("/api/admin/modules").status_code == 200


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


def test_uninstalling_really_uninstalls(client_factory, seeded_users) -> None:
    """The 409 is gone. An administrator who reached for Remove wants the
    module to stop running, and it does: switched off, out of discovery, and
    reported as not installed.

    Mutation: restore the bundled 409, or make Remove a silent disable that
    leaves `installed` True. Either fails on the last assertion, which is the
    one the institution can actually see.
    """
    client = client_factory(is_system_admin=True)
    client.post("/api/admin/modules/consent/enable")

    response = client.delete("/api/admin/modules/consent")
    assert response.status_code == 200
    assert response.json()["state"]["enabled"] is False
    assert response.json()["state"]["installed"] is False
    assert is_enabled(Module.CONSENT) is False


def test_uninstalling_irb_review_presents_as_not_installed(
    client_factory, seeded_users
) -> None:
    """The original module cannot really be removed and must not refuse
    either. What the institution sees is what they see for any other module.

    Mutation: special-case IRB Review with a 409 (which is what the code did
    until 2026-09-05), or leave `installed` True for it. The response then
    tells the institution that this module is different from the others, which
    is precisely the distinction that is ours and not theirs.
    """
    client = client_factory(is_system_admin=True)
    response = client.delete("/api/admin/modules/irb_review")
    assert response.status_code == 200
    assert response.json()["state"]["installed"] is False
    assert response.json()["state"]["enabled"] is False


def test_an_uninstalled_module_can_be_switched_back_on(
    client_factory, seeded_users, db_engine
) -> None:
    """A reinstall RESUMES: the tables were never dropped, so the data a
    determination relied on is still there to explain it.

    Mutation: drop the module's tables on uninstall (or call a downgrade).
    `consent_documents` disappears and this fails — the API-layer version of
    what `test_structural_rails.py` asserts about the source.
    """
    import sqlalchemy as sa

    client = client_factory(is_system_admin=True)
    client.post("/api/admin/modules/consent/enable")
    client.delete("/api/admin/modules/consent")
    response = client.post("/api/admin/modules/consent/enable")

    assert response.status_code == 200
    assert response.json()["state"]["enabled"] is True
    assert "consent_documents" in sa.inspect(db_engine).get_table_names()


def test_a_removed_module_reports_its_code_as_still_present(
    client_factory, seeded_users
) -> None:
    """The field the screen was missing, and the reason Remove was a one-way
    door out of the flagship product.

    IRB Review's code ships in the release, so removing it can only ever set
    the marker — the bytes are still here and `activate` clears the marker and
    finds them. `installed` says "not installed", which is the product decision
    and what the institution sees; `code_present` says the removal is undoable
    from this screen, which is what the screen has to know in order to offer
    the button that undoes it.

    Mutation: report `code_present` from the same expression as `installed`
    (or drop the field). The screen goes back to disabling Enable on a row that
    `test_an_uninstalled_module_can_be_switched_back_on` proves the server
    would accept, and an administrator who removed IRB Review cannot get it
    back without a database edit.
    """
    client = client_factory(is_system_admin=True)
    state = client.delete("/api/admin/modules/irb_review").json()["state"]

    assert state["installed"] is False
    assert state["code_present"] is True
    assert client.post("/api/admin/modules/irb_review/enable").status_code == 200


def test_a_module_whose_code_never_arrived_reports_no_code_present(
    client_factory, consent_code_absent
) -> None:
    """The other direction, and the one that keeps the field honest.

    Nothing was removed here; the image carrying Consent was never deployed.
    Both fields are False, the screen has nothing to offer, and the enable
    endpoint agrees — `test_enabling_a_module_with_no_code_is_refused` is the
    422 this row would earn.

    Mutation: hardcode `code_present: True`, or compute it from the catalog
    rather than from `registry.present()`. Enable becomes live on a row whose
    only possible outcome is that 422.
    """
    client = client_factory(is_system_admin=True)
    listed = {m["id"]: m for m in client.get("/api/admin/modules").json()}

    assert listed["consent"]["installed"] is False
    assert listed["consent"]["code_present"] is False
    assert listed["irb_review"]["code_present"] is True


def test_a_catalog_only_module_is_reported_as_not_installable_here(
    client_factory, extra_catalog_module
) -> None:
    """The bit that stops the screen offering a door the server answers 404 at.

    Billing is a module a LATER release will carry. Both install endpoints
    refuse it (`test_a_catalog_only_module_is_listed_and_is_not_installable`),
    including the offline one — so an "Install from file" control on that row
    can only ever hand an administrator a 404 about a file that was fine.

    Mutation: hardcode `installable: True`, or derive it from the catalog
    alone. Billing then reads as installable, which is the one thing this
    release certainly cannot do with it.
    """
    client = client_factory(is_system_admin=True)
    listed = {m["id"]: m for m in client.get("/api/admin/modules").json()}

    assert listed["billing"]["installable"] is False
    assert listed["consent"]["installable"] is True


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


def test_an_uninstall_is_audited_and_says_whether_code_was_removed(
    client_factory, seeded_users
) -> None:
    """The trail has to distinguish the two cases, because a later operator
    reading it needs to know whether a reinstall means re-downloading a pack or
    just switching the module on. Consent is bundled here, so nothing was
    deleted and the payload says so.

    Mutation: hardcode `code_removed: True`. This fails, and a trail that
    claimed a deletion which never happened would be the exact misreading the
    old 409 existed to prevent.
    """
    from db.models import AuditEvent
    from db.session import SessionLocal

    client = client_factory(is_system_admin=True)
    client.post("/api/admin/modules/consent/enable")
    client.delete("/api/admin/modules/consent")

    assert "module.uninstalled" in _audit_types()
    with SessionLocal() as session:
        row = (
            session.query(AuditEvent)
            .filter(AuditEvent.event_type == "module.uninstalled")
            .one()
        )
    assert row.payload["code_removed"] is False
