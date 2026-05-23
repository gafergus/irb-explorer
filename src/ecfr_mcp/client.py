"""Stdio MCP client wrapper used by the corpus-refresh script.

Per design.md §14 and CLAUDE.md, the MCP integration is **refresh-only**.
This module is invoked from `scripts/refresh_corpus.py` and CI drift
checks — not from any FastAPI request handler, not as an LLM tool.

The Anthropic Messages API never sees these wrappers. Keeping that
boundary intact is a hard constraint.
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from typing import Any, TypeVar

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

T = TypeVar("T")

DEFAULT_ECFR_COMMAND = "uvx"
DEFAULT_ECFR_ARGS: tuple[str, ...] = ("ecfr-mcp",)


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
) -> Any:
    """Call an MCP tool and return the unwrapped content payload.

    The MCP `CallToolResult` wraps content blocks; for our refresh path we
    care about the first text block. If a tool returns structured JSON
    inside that text block, callers parse it themselves (see
    `mcp.ecfr.get_cfr_structure`).
    """
    result = await session.call_tool(name, arguments or {})
    if result.isError:
        raise RuntimeError(f"MCP tool {name!r} returned error: {result.content!r}")
    if not result.content:
        return None
    block = result.content[0]
    text = getattr(block, "text", None)
    return text if text is not None else block


def run_sync(coro_factory: Callable[[], Awaitable[T]]) -> T:
    """Run an async MCP interaction from a sync caller (the refresh script)."""
    return asyncio.run(coro_factory())
