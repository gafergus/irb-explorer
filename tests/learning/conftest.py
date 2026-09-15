"""The learning loop is off by default; these tests turn it on.

SME ask 4.2 (2026-08-15) declined calibration examples and the loop was
hard-gated off. On 2026-09-14 the SME reversed that through the product
owner — see ``learning.policy`` and ``test_gate_reversed.py`` — and the gate
became ``LearningSettings.enabled``, still off by default. This fixture flips
the real setting, so the real ``assert_learning_enabled`` still runs: a test
that passes here passes in production with the switch on.

``test_gate_reversed.py`` opts out by overriding this fixture, because it
tests the OFF state and the switch itself.
"""

from __future__ import annotations

import pytest

from settings.models import LearningSettings
from settings.store import SettingsGroup, set_group


@pytest.fixture(autouse=True)
def _learning_enabled() -> None:
    set_group(SettingsGroup.LEARNING, LearningSettings(enabled=True))
