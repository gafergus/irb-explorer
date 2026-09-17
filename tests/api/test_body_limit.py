"""The request body is capped while it is arriving, not after it has landed.

`modules/pack.py::write_capped` capped what the module installer WRITES, and
said in its own docstring that this left the real hole open: `UploadFile`
spools the entire request body to a temp file before a route body runs, so the
disk is already full by the time anything can refuse. A route cannot close
that, because the route is downstream of it.

These tests drive the ASGI application directly for the mechanism and go
through `TestClient` for the integration, because the two answer different
questions. `TestClient` materialises the whole body and hands it over in one
`http.request` message, so it can show that the refusal happens — but it can
NOT show that the rest of the body was never read, which is the entire claim.
Only a hand-written `receive` can say how many chunks the application asked
for.
"""

from __future__ import annotations

import asyncio

from fastapi import FastAPI, File, UploadFile
from starlette.testclient import TestClient

from api.body_limit import (
    MAX_REQUEST_BODY_BYTES,
    BodySizeLimitMiddleware,
    request_body_limit,
)
from modules.pack import MAX_PACK_BYTES
from upload_limits import MAX_DEFAULT_BODY_BYTES, MAX_DOCUMENT_BYTES, MULTIPART_ALLOWANCE_BYTES

CAP = 4096
CHUNK = b"x" * 1024


class _Downstream:
    """A minimal ASGI app that reads the body to the end and records the read.

    Stands in for `UploadFile`'s spooling: `chunks_read` is how much would have
    been written to the temp file before anything got a chance to object.
    """

    def __init__(self) -> None:
        self.called = False
        self.chunks_read = 0

    async def __call__(self, scope, receive, send) -> None:
        self.called = True
        more = True
        while more:
            message = await receive()
            self.chunks_read += 1
            more = message.get("more_body", False)
        await send({"type": "http.response.start", "status": 200, "headers": []})
        await send({"type": "http.response.body", "body": b"ok"})


def _scope(content_length: int | None) -> dict:
    headers = [(b"content-type", b"application/octet-stream")]
    if content_length is not None:
        headers.append((b"content-length", str(content_length).encode()))
    return {
        "type": "http",
        "http_version": "1.1",
        "method": "POST",
        "path": "/upload",
        "raw_path": b"/upload",
        "root_path": "",
        "scheme": "http",
        "query_string": b"",
        "headers": headers,
        "client": ("127.0.0.1", 1234),
        "server": ("testserver", 80),
    }


def _drive(app, scope: dict, chunk_count: int) -> tuple[list[dict], int]:
    """Run one request, returning the messages sent and how many chunks the
    transport was asked for. The counter is the disk-fill measurement."""
    offered = 0
    sent: list[dict] = []

    async def receive() -> dict:
        nonlocal offered
        offered += 1
        return {
            "type": "http.request",
            "body": CHUNK,
            "more_body": offered < chunk_count,
        }

    async def send(message: dict) -> None:
        sent.append(message)

    asyncio.run(app(scope, receive, send))
    return sent, offered


def _status(sent: list[dict]) -> int:
    return next(m["status"] for m in sent if m["type"] == "http.response.start")


def test_the_body_stops_arriving_at_the_cap(monkeypatch):
    """THE assertion, and the one `TestClient` cannot make.

    Forty kilobytes are offered against a four-kilobyte cap with no
    `Content-Length` to warn anyone — the chunked case, which is what a client
    that means harm sends. The transport is asked for five chunks and then
    never again, so five kilobytes reach the spool instead of forty.

    Mutation: drop the `if received > self.max_bytes` branch from
    `counted_receive`. The status goes back to 200 and `offered` to 40 — which
    is the state this whole file exists to end: the bytes landed, and the cap
    that "prevented" them ran afterwards.
    """
    downstream = _Downstream()
    app = BodySizeLimitMiddleware(downstream, max_bytes=CAP)

    sent, offered = _drive(app, _scope(None), chunk_count=40)

    assert _status(sent) == 413
    assert offered == 5, "kept reading past the cap"
    assert downstream.chunks_read == 4, "handed the app more than the cap allows"


def test_a_declared_oversize_never_reaches_the_application_at_all():
    """The cheap refusal, for the client that says what it is about to send.

    Nothing downstream is constructed, no session is opened, no route is
    resolved. Mutation: delete the `_declared_length` short-circuit. This still
    refuses — via the counter — but `downstream.called` becomes True, and the
    work of standing a request up has been done on behalf of something that was
    never going to be allowed.
    """
    downstream = _Downstream()
    app = BodySizeLimitMiddleware(downstream, max_bytes=CAP)

    sent, offered = _drive(app, _scope(CAP + 1), chunk_count=1)

    assert _status(sent) == 413
    assert downstream.called is False
    assert offered == 0


def test_a_content_length_that_lies_is_still_caught_by_the_counter():
    """The header is a claim, not a measurement — the same reasoning
    `pack.py::_fetch_capped` gives for not trusting it on the download side.

    Mutation: refuse on `Content-Length` ALONE and drop the running count. A
    client declaring 10 bytes and sending 40 kilobytes walks straight through,
    which is a one-line request to write.
    """
    downstream = _Downstream()
    app = BodySizeLimitMiddleware(downstream, max_bytes=CAP)

    sent, offered = _drive(app, _scope(10), chunk_count=40)

    assert _status(sent) == 413
    assert offered == 5


def test_a_body_within_the_cap_passes_through_untouched():
    """A cap that refuses everything is not a cap. Mutation: `>=` instead of
    `>` in `counted_receive` — a body of exactly the permitted size is refused,
    which is how an off-by-one in a limit reaches production."""
    downstream = _Downstream()
    app = BodySizeLimitMiddleware(downstream, max_bytes=CAP)

    sent, offered = _drive(app, _scope(CAP), chunk_count=4)

    assert _status(sent) == 200
    assert offered == 4
    assert downstream.chunks_read == 4


def test_fastapi_renders_the_refusal_instead_of_a_flat_500():
    """The integration half: a real upload route behind the real middleware.

    `fastapi/routing.py` wraps body parsing in `except Exception` and turns
    whatever comes out into a bare 400 "There was an error parsing the body" —
    with one carve-out, `except HTTPException: raise`, which is why the
    refusal is raised as one. Without that it would still refuse, but the
    administrator would read the wrong reason.

    Mutation: make `BodyTooLarge` a plain `Exception` rather than an
    `HTTPException` subclass. The status becomes 400 and the message becomes
    "There was an error parsing the body".
    """
    inner = FastAPI()
    ran = []

    @inner.post("/upload")
    async def _upload(file: UploadFile = File(...)) -> dict:  # noqa: B008
        ran.append(True)
        return {"size": len(await file.read())}

    client = TestClient(BodySizeLimitMiddleware(inner, max_bytes=CAP))
    resp = client.post("/upload", files={"file": ("big.bin", b"x" * 40_000)})

    assert resp.status_code == 413, resp.text
    assert "larger than" in resp.json()["detail"]
    assert ran == [], "the route ran on a body that was refused"


def test_a_small_upload_still_reaches_the_route():
    inner = FastAPI()

    @inner.post("/upload")
    async def _upload(file: UploadFile = File(...)) -> dict:  # noqa: B008
        return {"size": len(await file.read())}

    client = TestClient(BodySizeLimitMiddleware(inner, max_bytes=CAP))
    resp = client.post("/upload", files={"file": ("small.bin", b"x" * 100)})

    assert resp.status_code == 200
    assert resp.json() == {"size": 100}


def test_the_app_actually_installs_the_cap():
    """A middleware nobody mounted protects nothing.

    Mutation: delete the `add_middleware` call from `create_app`. Every test
    above still passes — they construct the middleware themselves — and the
    product is back where it started.
    """
    from app import create_app

    installed = [
        m for m in create_app().user_middleware if m.cls is BodySizeLimitMiddleware
    ]
    assert len(installed) == 1
    assert installed[0].kwargs == {}


def test_route_specific_limits_do_not_give_json_the_pack_ceiling():
    ordinary = _scope(None)
    ordinary["path"] = "/api/auth/local/login"
    document = _scope(None)
    document["path"] = "/api/admin/kb/documents"

    assert request_body_limit(ordinary) == MAX_DEFAULT_BODY_BYTES
    assert request_body_limit(document) == MAX_DOCUMENT_BYTES + MULTIPART_ALLOWANCE_BYTES


def test_the_transport_cap_is_looser_than_the_pack_cap():
    """So an oversized PACK gets the readable 422 that names the limit and says
    nothing was installed, not a bare 413 from a layer that has never heard of
    a module pack. Equal caps would make the administrator's answer depend on
    which layer noticed first, and the multipart envelope decides that.

    Mutation: set `MAX_REQUEST_BODY_BYTES = MAX_PACK_BYTES`. The upload path's
    422 becomes unreachable for any body large enough to matter.
    """
    assert MAX_REQUEST_BODY_BYTES > MAX_PACK_BYTES
