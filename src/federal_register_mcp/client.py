"""Stdio MCP client wrapper for `federal-register-mcp` (uvx-invoked).

Per design.md §14 and CLAUDE.md, MCP integrations in this codebase are
**refresh/comparison-only**. This module is invoked from
`scripts/check_federal_register.py` — not from any FastAPI request handler,
not as an LLM tool. It is the companion to src/ecfr_mcp/: eCFR is "what the
regulation currently says", federal-register-mcp is "what is changing" —
same publisher (1102tools), same invocation shape, same retry policy.

The Anthropic Messages API never sees these wrappers. Keeping that boundary
intact is a hard constraint. `federal_register_mcp` is excluded from the
PyInstaller bundle (IRB Explorer.spec) and never ships in the desktop app.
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

DEFAULT_FEDREG_COMMAND = "uvx"
DEFAULT_FEDREG_ARGS: tuple[str, ...] = ("federal-register-mcp",)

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
    text = _error_text(content).lower()
    return any(marker in text for marker in _TRANSIENT_MARKERS)


@asynccontextmanager
async def open_federal_register_session(
    *,
    command: str = DEFAULT_FEDREG_COMMAND,
    args: tuple[str, ...] = DEFAULT_FEDREG_ARGS,
) -> AsyncIterator[ClientSession]:
    """Open a stdio MCP session against `federal-register-mcp`."""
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

    Transient Federal Register API failures are retried with bounded
    exponential backoff; non-transient errors (404, 400, validation) raise
    immediately.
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
            f"  Federal Register transient error on {name!r} "
            f"(attempt {attempt}/{max_attempts}); retrying in {delay:g}s",
            file=sys.stderr,
        )
        await sleep(delay)

    raise RuntimeError(f"MCP tool {name!r} exhausted retries with no result")


def run_sync(coro_factory: Callable[[], Awaitable[T]]) -> T:
    """Run an async MCP interaction from a sync caller (the check script)."""
    return asyncio.run(coro_factory())
