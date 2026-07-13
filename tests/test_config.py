"""Settings.resolved_auth_mode — the dispatch point get_current_user reads.

auth_mode is the source of truth when set; auth_enabled is a back-compat
shim so existing deploys / the test suite's AUTH_ENABLED=True|False keep
working unchanged.
"""

from __future__ import annotations

from config import Settings


def test_explicit_auth_mode_wins(monkeypatch):
    monkeypatch.setenv("AUTH_MODE", "local")
    monkeypatch.setenv("AUTH_ENABLED", "true")  # would resolve to "oidc" alone
    assert Settings().resolved_auth_mode == "local"


def test_auth_enabled_true_resolves_to_oidc(monkeypatch):
    monkeypatch.delenv("AUTH_MODE", raising=False)
    monkeypatch.setenv("AUTH_ENABLED", "true")
    assert Settings().resolved_auth_mode == "oidc"


def test_auth_enabled_false_resolves_to_disabled(monkeypatch):
    monkeypatch.delenv("AUTH_MODE", raising=False)
    monkeypatch.setenv("AUTH_ENABLED", "false")
    assert Settings().resolved_auth_mode == "disabled"
