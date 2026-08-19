"""The checklist that tells a new install what it still needs.

"No one is sure how to use the app" — 2026-08-19. First-run setup covered the
admin account and the API key and then stopped, so everything past that was
folklore: nobody knew a document parser existed, or that the knowledge base
returns nothing at all until an embedding pack is installed.

Deliberately not a wizard. A wizard runs once in a fixed order, and a step
skipped at first launch is never offered again — which is precisely how the ML
packs stayed invisible. Every item is derived from live state on each request,
so it cannot drift from what is actually installed.
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app import create_app
from db.models import Study
from db.session import SessionLocal


@pytest.fixture
def client() -> TestClient:
    return TestClient(create_app())


def _status(client: TestClient) -> dict:
    r = client.get("/api/onboarding/status")
    assert r.status_code == 200, r.text
    return r.json()


def test_it_reports_every_step_with_a_verdict(client: TestClient) -> None:
    body = _status(client)
    assert body["steps"], "an empty checklist helps nobody"
    for step in body["steps"]:
        assert step["title"] and step["detail"]
        assert isinstance(step["done"], bool)


def test_incomplete_steps_say_where_to_go(client: TestClient) -> None:
    """A checklist that reports a gap without naming the fix is a complaint."""
    for step in _status(client)["steps"]:
        if not step["done"] and step["key"] != "account":
            assert step["action_href"], f"{step['key']} has no way to resolve it"
            assert step["action_label"]


def test_the_first_study_step_tracks_reality(client: TestClient) -> None:
    before = {s["key"]: s for s in _status(client)["steps"]}["first_study"]
    assert before["done"] is False

    with SessionLocal() as s:
        s.add(Study(title="A study", pi_name="Dr. Test"))
        s.commit()

    after = {s["key"]: s for s in _status(client)["steps"]}["first_study"]
    assert after["done"] is True, "the checklist must re-derive, not remember"


def test_packs_are_optional_not_required(client: TestClient) -> None:
    """No pack blocks a review — the product degrades instead of stopping.
    Marking them required would make the checklist cry wolf."""
    packs = [s for s in _status(client)["steps"] if s["key"].startswith("pack:")]
    assert packs, "the packs are the thing nobody could find; they must appear"
    assert all(p["required"] is False for p in packs)


def test_a_pack_step_says_what_is_lost_without_it(client: TestClient) -> None:
    """"Install embed-bge-small" means nothing to an IRB analyst. "Searches
    return nothing until this is installed" means something."""
    packs = {s["key"]: s for s in _status(client)["steps"]}
    kb = packs.get("pack:embed-bge-small")
    if kb and not kb["done"]:
        assert "search" in kb["detail"].lower()


def test_required_remaining_counts_only_blocking_items(client: TestClient) -> None:
    body = _status(client)
    expected = sum(1 for s in body["steps"] if s["required"] and not s["done"])
    assert body["required_remaining"] == expected


def test_the_endpoint_requires_a_signed_in_user() -> None:
    """Every route except healthz is gated (CLAUDE.md).

    Asserted on the handler's resolved type hints rather than by making a
    request: the test app runs with auth disabled, so an unauthenticated call
    would succeed here and prove nothing.
    """
    import typing

    import api.onboarding as mod
    from auth.dependency import AuthUser

    hints = typing.get_type_hints(mod.status, include_extras=True)
    assert any(
        AuthUser in typing.get_args(hint) for hint in hints.values()
    ), "the onboarding endpoint must depend on the signed-in user"
