"""`reviewer` was retired on purpose, and this is where that is recorded.

SME ask 4.3 Q2 (2026-08-15) asked whether the software should grow a
subject-matter reviewer distinct from a system administrator, and answered
"Yes" -- the reasoning being that at an IRB the person who administers the
software is not the person who decides what it is taught. The product owner
reversed that on 2026-09-03 after the constraint was put to them.

`tests/auth/test_reviewer_role.py` is deleted, and this replaces it. A deleted
test with no successor is how a decision quietly becomes an accident: six
months on, nothing would distinguish "we removed this deliberately" from "we
broke this and no test noticed".

**The consequence is live:** an institution admin now controls what the model
is taught. If the SMEs are still the owners of that question, it goes back to
them -- but it goes back as a decision to revisit, not as a bug.
"""

import pathlib

import pytest

SRC = pathlib.Path(__file__).resolve().parents[2] / "src"


def test_the_reviewer_role_no_longer_exists():
    from db.models import UserRole

    assert "reviewer" not in set(UserRole)


def test_nothing_in_src_still_gates_on_a_content_reviewer():
    offenders = [
        str(p.relative_to(SRC))
        for p in SRC.rglob("*.py")
        if "is_content_reviewer" in p.read_text()
        or "CONTENT_REVIEWER_ROLES" in p.read_text()
    ]
    assert offenders == []


@pytest.mark.parametrize("path", ["/api/admin/kb/capability", "/api/admin/learning/status"])
def test_the_surfaces_reviewer_used_to_hold_are_now_irb_admin(client_factory, path):
    """The knowledge base and calibration moved *up* to irb_review:admin.

    They did not become open. An analyst reaching them would be the actual
    regression this reversal could have caused.

    (The brief named `/api/admin/kb/settings` and `/api/admin/learning/policy`;
    neither route exists in `src/api/admin/kb.py` / `learning.py`. `/capability`
    and `/status` are the real routes on those same routers -- same gate
    (`require_module_admin(Module.IRB_REVIEW)` on the router, per
    `src/api/admin/__init__.py`), same question, and both return 200 for an
    admin with no fixture setup because neither reads anything beyond an
    empty, freshly-migrated database.)
    """
    from auth.roles import Module, ModuleRole

    analyst = client_factory(module_roles={Module.IRB_REVIEW: ModuleRole.ANALYST})
    assert analyst.get(path).status_code == 403

    admin = client_factory(module_roles={Module.IRB_REVIEW: ModuleRole.ADMIN})
    assert admin.get(path).status_code == 200
