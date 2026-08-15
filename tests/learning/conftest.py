"""The learning loop is switched off in the product; these tests turn it on.

SME ask 4.2 (2026-08-15) declined calibration examples for v1, and
``learning.policy`` refuses every write path. The mechanism itself is not
deleted — the SME said "to start off", which is a door left open — so this
suite keeps exercising it, and the tests that prove the refusal live in
``test_disabled.py`` WITHOUT this fixture.

If the loop is ever re-enabled, delete this fixture and nothing else should
change.
"""

from __future__ import annotations

import pytest

from learning import policy


@pytest.fixture(autouse=True)
def _learning_enabled(monkeypatch: pytest.MonkeyPatch) -> None:
    """Enable the loop for this package's tests.

    Patches the module global rather than the function, so the real
    ``assert_learning_enabled`` still runs — a test that passes here would
    pass in production with the switch flipped.
    """
    monkeypatch.setattr(policy, "LEARNING_LOOP_ENABLED", True)
