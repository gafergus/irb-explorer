"""Refuse an oversized request body while it is still arriving.

`modules/pack.py::write_capped` caps what the module-install route *writes*,
which stops the second copy and stops the install — and its docstring has said,
correctly and uselessly, that this is not the whole hole: **`UploadFile` spools
the entire request body to a temp file before a route body ever runs.** Starlette
reads until the client stops sending, python-multipart writes each part to a
`SpooledTemporaryFile` that rolls over to disk past a kilobyte or so, and by the
time `install_module_from_file` gets control the disk running the institution's
reviews is already full. FastAPI imposes no limit of its own; neither does
uvicorn.

Nothing inside a route can close that, because the route is downstream of it.
The cap has to sit on the transport, which is what this is: pure ASGI, wrapping
`receive`, counting `http.request` bodies and refusing the moment the count goes
over. The application below never asks for the next chunk, so the spool stops
growing where the counter stopped.

**Two refusals, deliberately, and they are not redundant:**

- A declared `Content-Length` over the cap is refused without invoking the
  application at all — the cheapest possible answer, and the one a well-behaved
  client gets.
- The running byte count is the one that matters. A hostile client is free to
  understate `Content-Length` or omit it entirely (`Transfer-Encoding: chunked`),
  which is the same reasoning `pack.py::_fetch_capped` gives for not trusting
  the header on the download side. The number that counts is what arrived.

**Why the cap here is LOOSER than `MAX_PACK_BYTES`.** They are caps on two
different things. `MAX_PACK_BYTES` is a cap on the pack — the file an
administrator chose — and refusing it produces the readable 422 that names the
limit and says nothing was installed. This one is a cap on the HTTP body, which
carries that file plus a multipart envelope. Setting them equal would mean a
pack of exactly the permitted size is refused at the transport with a bare 413,
so the administrator's answer would depend on which layer noticed first. The
allowance below is far larger than any envelope, which is the point: under
normal operation this cap never fires, and `write_capped` stays the thing that
answers an oversized pack.

**What this still does not do.** It does not bound memory inside a single
`http.request` message: a server that hands the application one 4 GB body in one
message has already read it. uvicorn and hypercorn both chunk, so the count
crosses the cap within one chunk of it. Nor does it help a deployment that
terminates TLS at a proxy — set `client_max_body_size` there too; a cap in the
application is the last line, not the first.
"""

from __future__ import annotations

import json

from fastapi import HTTPException, status
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from mlpacks.limits import MAX_ML_PACK_BYTES
from modules.pack import MAX_PACK_BYTES
from upload_limits import (
    MAX_AUDIO_BYTES,
    MAX_DEFAULT_BODY_BYTES,
    MAX_DOCUMENT_BATCH_BYTES,
    MAX_DOCUMENT_BYTES,
    MAX_KB_BUNDLE_BYTES,
    MULTIPART_ALLOWANCE_BYTES,
)

#: Room for the multipart envelope around a maximum-size pack: boundaries, part
#: headers, and any other form field on the request. Enormously more than one
#: needs, on purpose — see the module docstring on why this cap must not be the
#: one that answers an oversized pack.
_ENVELOPE_ALLOWANCE = 1 << 20

#: The largest request body this application will read, for any route.
#:
#: Derived from the largest upload the product legitimately accepts, which is
#: whichever of the two pack kinds is bigger. That used to say "the module-pack
#: cap, by a wide margin" and was wrong by a wide margin: a module pack is
#: source code, an ML pack carries torch and a layout model, and on 2026-09-13
#: the shipped docling packs were 1,076 MB and 1,264 MB uncompressed against a
#: 1,074.8 MB ceiling. Every one of them was refused with a bare 413 by a layer
#: that knows nothing about packs.
#:
#: A single number rather than a per-path table: a table is a place a new upload
#: route gets forgotten, and "forgotten" here means unbounded.
MAX_REQUEST_BODY_BYTES = max(MAX_PACK_BYTES, MAX_ML_PACK_BYTES) + _ENVELOPE_ALLOWANCE


def request_body_limit(scope: Scope) -> int:
    """Return the smallest legitimate ceiling for this request path.

    The previous single 4 GiB ceiling was sized for an optional ML-pack upload
    and therefore applied 4 GiB to login JSON, audio and ordinary documents too.
    Route handlers still enforce the file limit; this table prevents the
    multipart spool from receiving more than that route can ever use.
    """
    if scope.get("method", "GET").upper() not in {"POST", "PUT", "PATCH"}:
        return MAX_DEFAULT_BODY_BYTES
    path = scope.get("path", "")
    if path.startswith("/api/admin/mlpacks/") and path.endswith("/install-file"):
        return MAX_ML_PACK_BYTES + MULTIPART_ALLOWANCE_BYTES
    if path.startswith("/api/admin/modules/") and path.endswith("/install-file"):
        return MAX_PACK_BYTES + MULTIPART_ALLOWANCE_BYTES
    if path == "/api/admin/kb/documents/import":
        return MAX_KB_BUNDLE_BYTES + MULTIPART_ALLOWANCE_BYTES
    if path == "/api/admin/kb/documents":
        return MAX_DOCUMENT_BYTES + MULTIPART_ALLOWANCE_BYTES
    if path.startswith("/api/studies/") and path.endswith("/documents"):
        return MAX_DOCUMENT_BYTES + MULTIPART_ALLOWANCE_BYTES
    if path.startswith("/api/submissions/") and path.endswith(
        "/determination/revision/pi-response"
    ):
        return MAX_DOCUMENT_BATCH_BYTES + MULTIPART_ALLOWANCE_BYTES
    if path.startswith("/api/submissions/") and path.endswith("/feedback/transcribe"):
        return MAX_AUDIO_BYTES + MULTIPART_ALLOWANCE_BYTES
    return MAX_DEFAULT_BODY_BYTES


def _detail(limit: int) -> str:
    return (
        f"refusing this request: its body is larger than {limit} bytes. "
        "Nothing was read."
    )


class BodyTooLarge(HTTPException):
    """413, raised from inside `receive` while the body is still arriving.

    A subclass rather than a bare `HTTPException` so the middleware can catch
    back exactly its own refusal and not a 413 some route raised for reasons of
    its own. FastAPI's body parser re-raises `HTTPException` and its subclasses
    untouched, and Starlette's exception middleware resolves a handler by MRO,
    so being a subclass costs nothing on the way out.
    """

    def __init__(self, limit: int) -> None:
        super().__init__(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail=_detail(limit),
        )


def _declared_length(scope: Scope) -> int | None:
    """The request's own claim about its size, if it makes one and it parses."""
    for name, value in scope.get("headers", ()):
        if name.lower() != b"content-length":
            continue
        try:
            return int(value)
        except ValueError:
            return None
    return None


async def _refuse(send: Send, limit: int) -> None:
    """Answer 413 without the application below ever being called."""
    body = json.dumps({"detail": _detail(limit)}).encode()
    await send(
        {
            "type": "http.response.start",
            "status": status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            "headers": [
                (b"content-type", b"application/json"),
                (b"content-length", str(len(body)).encode()),
                # The client is mid-upload and will not be told to stop any
                # other way; without this it keeps sending into a socket
                # nobody is reading.
                (b"connection", b"close"),
            ],
        }
    )
    await send({"type": "http.response.body", "body": body})


class BodySizeLimitMiddleware:
    """Cap the request body at `max_bytes`, counted as it arrives.

    Pure ASGI rather than `BaseHTTPMiddleware`: the latter reads the request
    into its own stream to hand downstream, which is the exact behaviour being
    prevented.
    """

    def __init__(self, app: ASGIApp, max_bytes: int | None = None) -> None:
        self.app = app
        self.max_bytes = max_bytes

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        limit = self.max_bytes if self.max_bytes is not None else request_body_limit(scope)
        declared = _declared_length(scope)
        if declared is not None and declared > limit:
            await _refuse(send, limit)
            return

        received = 0
        started = False

        async def counted_receive() -> Message:
            nonlocal received
            message = await receive()
            if message.get("type") == "http.request":
                received += len(message.get("body", b""))
                if received > limit:
                    # An `HTTPException` on purpose, and it is FastAPI's:
                    # `fastapi/routing.py` re-raises exactly this type out of
                    # body parsing ("If a middleware raises an HTTPException,
                    # it should be raised again") and turns everything else
                    # into a flat 400. The exception handlers below then render
                    # it as the same JSON shape every other refusal uses.
                    raise BodyTooLarge(limit)
            return message

        async def watched_send(message: Message) -> None:
            nonlocal started
            if message.get("type") == "http.response.start":
                started = True
            await send(message)

        try:
            await self.app(scope, counted_receive, watched_send)
        except BodyTooLarge:
            # Reached only if something below swallowed the handlers — a route
            # with a broad `except`, or an app with no exception middleware.
            # Re-raised rather than guessed at once a response has begun: the
            # status line is already on the wire and cannot be taken back.
            if started:
                raise
            await _refuse(send, limit)
