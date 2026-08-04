"""Recorded LLM responses, so the harness can run in CI for free.

Every provider call is keyed by ``input_hash`` — the SHA-256 over
``{system, messages}`` that ``llm.client.call`` already computes for the audit
log. That key is doing real work here: **any prompt change automatically
invalidates the fixture**, so a stale recording cannot silently score a prompt
that no longer exists. A missing key in replay mode is an error, not a
fall-through to a live call.

Two modes:

``replay`` (default)
    A ``Provider`` that serves recorded responses. No network, no cost, runs in
    CI on every push.

``record``
    Real provider calls, written to ``fixtures/calls/``. Operator-invoked,
    before a demo or a release.

Fixtures are tracked in git and cover **synthetic submissions only**. A real
institution protocol never enters this directory.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

# Deliberately the PRIVATE helper: the replay key must be byte-identical to
# what llm.client hashes into input_hash. Re-implementing the serialization
# here would let the two drift silently, and a drifted key looks exactly like a
# missing recording.
from llm.client import _serialize_messages
from llm.providers.base import ProviderName, ProviderResult

FIXTURE_DIR = Path(__file__).parent / "fixtures" / "calls"


class MissingRecording(KeyError):
    """Replay was asked for a call that was never recorded.

    Usually means a prompt changed and the fixtures need re-recording — which
    is the mechanism working, not a bug.
    """


def call_key(system: str, messages: list[dict[str, Any]]) -> str:
    """The same hash ``llm.client`` writes to ``llm_calls.input_hash``."""
    import hashlib

    blob = _serialize_messages(messages, system)
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()


def _path_for(key: str) -> Path:
    return FIXTURE_DIR / f"{key}.json"


@dataclass
class Recording:
    text: str
    input_tokens: int | None
    output_tokens: int | None
    model: str
    provider: str

    def to_json(self) -> dict:
        return {
            "text": self.text,
            "input_tokens": self.input_tokens,
            "output_tokens": self.output_tokens,
            "model": self.model,
            "provider": self.provider,
        }


def load_recording(key: str) -> Recording | None:
    path = _path_for(key)
    if not path.exists():
        return None
    raw = json.loads(path.read_text())
    return Recording(**raw)


def save_recording(key: str, recording: Recording) -> Path:
    FIXTURE_DIR.mkdir(parents=True, exist_ok=True)
    path = _path_for(key)
    path.write_text(json.dumps(recording.to_json(), indent=2, sort_keys=True))
    return path


class ReplayProvider:
    """Serves recorded responses. Raises rather than guessing."""

    def __init__(self, *, provider: ProviderName) -> None:
        self._provider = provider
        self.served = 0

    def send(
        self,
        *,
        system: str,
        messages: list[dict[str, Any]],
        model: str,
        max_tokens: int,
    ) -> ProviderResult:
        key = call_key(system, messages)
        recording = load_recording(key)
        if recording is None:
            raise MissingRecording(
                f"no recording for {self._provider} call {key[:12]}… "
                "Prompts have probably changed. Re-record with "
                "`python -m evals.head_to_head.run --mode=record`."
            )
        self.served += 1
        return ProviderResult(
            text=recording.text,
            input_tokens=recording.input_tokens,
            output_tokens=recording.output_tokens,
        )


class RecordingProvider:
    """Wraps the real provider and writes what it returns to disk."""

    def __init__(self, *, provider: ProviderName, model: str) -> None:
        self._provider = provider
        self._model = model
        self.recorded = 0

    def send(
        self,
        *,
        system: str,
        messages: list[dict[str, Any]],
        model: str,
        max_tokens: int,
    ) -> ProviderResult:
        from llm.client import _default_provider_factory

        real = _default_provider_factory(self._provider)
        result = real.send(
            system=system, messages=messages, model=model, max_tokens=max_tokens
        )
        save_recording(
            call_key(system, messages),
            Recording(
                text=result.text,
                input_tokens=result.input_tokens,
                output_tokens=result.output_tokens,
                model=model,
                provider=self._provider,
            ),
        )
        self.recorded += 1
        return result


def make_factory(mode: str, *, provider: ProviderName, model: str):
    """A ``provider_factory`` for ``llm.client.call``, per mode."""
    if mode == "record":
        instance = RecordingProvider(provider=provider, model=model)
    else:
        instance = ReplayProvider(provider=provider)

    def _factory(_name: ProviderName):
        return instance

    return _factory


def fixture_count() -> int:
    if not FIXTURE_DIR.exists():
        return 0
    return len(list(FIXTURE_DIR.glob("*.json")))


__all__ = [
    "FIXTURE_DIR",
    "MissingRecording",
    "Recording",
    "RecordingProvider",
    "ReplayProvider",
    "call_key",
    "fixture_count",
    "load_recording",
    "make_factory",
    "save_recording",
]
