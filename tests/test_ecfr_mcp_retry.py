"""Retry/backoff behavior for the eCFR MCP `call_tool` chokepoint.

The eCFR content service returns transient HTTP 503/502/504/429 errors
under load (it even tells us to "Retry after a short backoff"). A single
transient blip must not abort a 50-section corpus walk, so `call_tool`
retries transient errors with bounded exponential backoff and fails fast
on genuine (non-transient) errors. See `scripts/refresh_corpus.py`.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import pytest

from ecfr_mcp.client import _is_transient_error, call_tool


@dataclass
class _Block:
    text: str | None


@dataclass
class _Result:
    isError: bool
    content: list[_Block]


@dataclass
class _FakeSession:
    """Returns queued results in order; records each call."""

    results: list[_Result]
    calls: int = field(default=0)

    async def call_tool(self, name: str, arguments: dict | None = None) -> _Result:
        self.calls += 1
        return self.results[min(self.calls - 1, len(self.results) - 1)]


def _ok(text: str) -> _Result:
    return _Result(isError=False, content=[_Block(text=text)])


def _err(text: str) -> _Result:
    return _Result(isError=True, content=[_Block(text=text)])


_TRANSIENT_503 = (
    "Error executing tool get_cfr_content: HTTP 503: eCFR server error. "
    "503 Service Unavailable. Retry after a short backoff."
)


@pytest.mark.parametrize(
    "text",
    [
        _TRANSIENT_503,
        "HTTP 502: Bad Gateway",
        "HTTP 504: Gateway Timeout",
        "HTTP 429: Too Many Requests",
        "Service Unavailable",
    ],
)
def test_is_transient_error_matches_transient(text: str) -> None:
    assert _is_transient_error([_Block(text=text)]) is True


@pytest.mark.parametrize(
    "text",
    [
        "Error executing tool get_cfr_content: HTTP 404: section not found",
        "HTTP 400: bad request",
        "no such section 46.999",
    ],
)
def test_is_transient_error_rejects_permanent(text: str) -> None:
    assert _is_transient_error([_Block(text=text)]) is False


@pytest.mark.asyncio
async def test_retries_transient_then_succeeds() -> None:
    session = _FakeSession([_err(_TRANSIENT_503), _err(_TRANSIENT_503), _ok("hello")])
    delays: list[float] = []

    async def fake_sleep(d: float) -> None:
        delays.append(d)

    out = await call_tool(session, "get_cfr_content", base_delay=1.0, sleep=fake_sleep)

    assert out == "hello"
    assert session.calls == 3
    assert delays == [1.0, 2.0]  # exponential backoff between the 3 attempts


@pytest.mark.asyncio
async def test_fails_fast_on_permanent_error() -> None:
    session = _FakeSession([_err("HTTP 404: section not found")])
    delays: list[float] = []

    async def fake_sleep(d: float) -> None:
        delays.append(d)

    with pytest.raises(RuntimeError, match="404"):
        await call_tool(session, "get_cfr_content", sleep=fake_sleep)

    assert session.calls == 1  # no retry on a permanent error
    assert delays == []


@pytest.mark.asyncio
async def test_exhausts_retries_on_persistent_transient() -> None:
    session = _FakeSession([_err(_TRANSIENT_503)])
    delays: list[float] = []

    async def fake_sleep(d: float) -> None:
        delays.append(d)

    with pytest.raises(RuntimeError, match="503"):
        await call_tool(
            session, "get_cfr_content", max_attempts=4, base_delay=1.0, sleep=fake_sleep
        )

    assert session.calls == 4  # initial + 3 retries
    assert len(delays) == 3


@pytest.mark.asyncio
async def test_success_first_try_no_sleep() -> None:
    session = _FakeSession([_ok("hi")])
    delays: list[float] = []

    async def fake_sleep(d: float) -> None:
        delays.append(d)

    out = await call_tool(session, "get_latest_date", sleep=fake_sleep)

    assert out == "hi"
    assert session.calls == 1
    assert delays == []


@pytest.mark.asyncio
async def test_delay_is_capped() -> None:
    session = _FakeSession([_err(_TRANSIENT_503)])
    delays: list[float] = []

    async def fake_sleep(d: float) -> None:
        delays.append(d)

    with pytest.raises(RuntimeError):
        await call_tool(
            session,
            "get_cfr_content",
            max_attempts=6,
            base_delay=1.0,
            max_delay=4.0,
            sleep=fake_sleep,
        )

    assert delays == [1.0, 2.0, 4.0, 4.0, 4.0]  # capped at max_delay
