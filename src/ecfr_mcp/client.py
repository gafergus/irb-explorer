"""Stdio MCP client wrapper used by the corpus-refresh script.

Per design.md §14 and CLAUDE.md, the MCP integration is **refresh-only**.
This module is invoked from `scripts/refresh_corpus.py` and CI drift
checks — not from any FastAPI request handler, not as an LLM tool.

The Anthropic Messages API never sees these wrappers. Keeping that
boundary intact is a hard constraint.
"""

from __future__ import annotations

import asyncio
import sys
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from typing import Any, TypeVar

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

T = TypeVar("T")

DEFAULT_ECFR_COMMAND = "uvx"
DEFAULT_ECFR_ARGS: tuple[str, ...] = ("ecfr-mcp",)

# eCFR returns these transient HTTP errors under load (the content service
# 503s while structure/titles stay up). They are safe to retry; the server
# itself tells us to "Retry after a short backoff". Matched case-insensitively
# against the error payload text. Everything else (404, 400, …) fails fast.
_TRANSIENT_MARKERS: tuple[str, ...] = (
    "http 429",
    "http 502",
    "http 503",
    "http 504",
    "too many requests",
    "service unavailable",
    "bad gateway",
    "gateway time-out",
    "gateway timeout",
    "retry after",
)

# Retry defaults for `call_tool`. 4 attempts with base 1.0s exponential
# backoff capped at 30s → waits of 1, 2, 4s between the 4 tries (~7s total)
# before giving up on a persistently-down endpoint.
DEFAULT_MAX_ATTEMPTS = 4
DEFAULT_BASE_DELAY = 1.0
DEFAULT_MAX_DELAY = 30.0


def _error_text(content: Any) -> str:
    """Flatten an MCP error `content` payload to a single searchable string."""
    if content is None:
        return ""
    if isinstance(content, str):
        return content
    if isinstance(content, (list, tuple)):
        parts = [t for block in content if (t := getattr(block, "text", None))]
        if parts:
            return " ".join(parts)
    return repr(content)


def _is_transient_error(content: Any) -> bool:
    """True if an MCP error payload looks like a retryable transient failure."""
    text = _error_text(content).lower()
    return any(marker in text for marker in _TRANSIENT_MARKERS)


@asynccontextmanager
async def open_ecfr_session(
    *,
    command: str = DEFAULT_ECFR_COMMAND,
    args: tuple[str, ...] = DEFAULT_ECFR_ARGS,
) -> AsyncIterator[ClientSession]:
    """Open a stdio MCP session against `ecfr-mcp` (or any compatible server)."""
    params = StdioServerParameters(command=command, args=list(args))
    async with stdio_client(params) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()
            yield session


async def call_tool(
    session: ClientSession,
    name: str,
    arguments: dict[str, Any] | None = None,
    *,
    max_attempts: int = DEFAULT_MAX_ATTEMPTS,
    base_delay: float = DEFAULT_BASE_DELAY,
    max_delay: float = DEFAULT_MAX_DELAY,
    sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
) -> Any:
    """Call an MCP tool and return the unwrapped content payload.

    The MCP `CallToolResult` wraps content blocks; for our refresh path we
    care about the first text block. If a tool returns structured JSON
    inside that text block, callers parse it themselves (see
    `mcp.ecfr.get_cfr_structure`).

    Transient eCFR failures (503/502/504/429 — see `_TRANSIENT_MARKERS`) are
    retried with bounded exponential backoff so a single flaky section can't
    abort a whole corpus walk. Non-transient errors (404, 400, …) raise
    immediately — retrying them only wastes the operator's time.
    """
    for attempt in range(1, max_attempts + 1):
        result = await session.call_tool(name, arguments or {})
        if not result.isError:
            if not result.content:
                return None
            block = result.content[0]
            text = getattr(block, "text", None)
            return text if text is not None else block

        if attempt >= max_attempts or not _is_transient_error(result.content):
            raise RuntimeError(f"MCP tool {name!r} returned error: {result.content!r}")

        delay = min(base_delay * 2 ** (attempt - 1), max_delay)
        print(
            f"  eCFR transient error on {name!r} (attempt {attempt}/{max_attempts}); "
            f"retrying in {delay:g}s",
            file=sys.stderr,
        )
        await sleep(delay)

    # Unreachable: the final attempt always raises above. Guards max_attempts<1.
    raise RuntimeError(f"MCP tool {name!r} exhausted retries with no result")


def run_sync(coro_factory: Callable[[], Awaitable[T]]) -> T:
    """Run an async MCP interaction from a sync caller (the refresh script)."""
    return asyncio.run(coro_factory())
