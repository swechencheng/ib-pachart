"""The HTTP side of the server: the page and its files, the drawings, the report about its health.

A request passes two gates here. The name it was sent to has to be one of ours, whatever it asks for. And what
changes something, or opens the WebSocket, has to come from a page of ours.
"""

from __future__ import annotations

import json
import logging
from collections.abc import Awaitable, Callable, Mapping
from pathlib import Path
from typing import Any, Final

from aiohttp import web

from pachart.clock import Clock
from pachart.errors import PachartError
from pachart.server.access import Access, Visitor, is_same_origin, security_headers
from pachart.server.drawings import MAX_BYTES, BadDrawings, DrawingStore, NoContractYet, OtherMonth
from pachart.server.webbuild import WebBuild
from pachart.server.ws import PageSockets

BUILD_CHECK_SECONDS: Final = 2.0

_CHECKED_HOST: Final = web.RequestKey("checked_host", str)
_ASK_AGAIN: Final = {"Cache-Control": "no-cache"}
_KEEP_FOR_EVER: Final = {"Cache-Control": "public, max-age=31536000, immutable"}
_DO_NOT_KEEP: Final = {"Cache-Control": "no-store"}
_NO_BUILD: Final = """<!doctype html>
<html lang="en">
<meta charset="utf-8">
<title>pachart</title>
<meta http-equiv="refresh" content="5">
<p>The page has not been built yet. In the folder <code>web</code> run
<code>npm ci &amp;&amp; npm run build</code>.</p>
</html>
"""

_log = logging.getLogger("pachart.server.http")

Handler = Callable[[web.Request], Awaitable[web.StreamResponse]]
Simulate = Callable[[str, Mapping[str, Any]], None]


class Site:
    def __init__(
        self,
        *,
        access: Access,
        build: WebBuild,
        sockets: PageSockets,
        drawings: DrawingStore,
        health: Callable[[Visitor], Mapping[str, Any]],
        clock: Clock,
        simulate: Simulate | None = None,
    ) -> None:
        """`simulate` takes the commands for the simulator; without a simulation there is no way to it."""
        self._access = access
        self._build = build
        self._sockets = sockets
        self._drawings = drawings
        self._health = health
        self._clock = clock
        self._simulate = simulate

    def application(self) -> web.Application:
        app = web.Application(middlewares=[self._check_host], client_max_size=MAX_BYTES)
        app.on_response_prepare.append(_add_security_headers)
        app.on_shutdown.append(self._say_goodbye)
        app.router.add_get("/", self._serve_page)
        app.router.add_get("/assets/{name}", self._serve_asset)
        app.router.add_get("/health", self._report_health)
        app.router.add_get("/ws", self._open_socket, allow_head=False)
        app.router.add_get("/api/drawings/{family}", self._read_drawings)
        app.router.add_put("/api/drawings/{family}", self._write_drawings)
        if self._simulate is not None:
            app.router.add_post("/api/sim", self._command_simulator)
        app.router.add_get("/{name}", self._serve_extra)
        return app

    async def watch_build(self) -> None:
        """A page compares its build with ours when it connects. So after a new build, all connect again."""
        known = self._build.id
        while True:
            await self._clock.sleep(BUILD_CHECK_SECONDS)
            if self._build.id == known:
                continue
            known = self._build.id
            _log.info("the page has been built again, open pages reload themselves")
            await self._sockets.send_away("there is a new page")

    # --- gates ------------------------------------------------------------------------------------------

    @web.middleware
    async def _check_host(self, request: web.Request, handler: Handler) -> web.StreamResponse:
        host = request.headers.get("Host")
        if host is None or not self._access.is_known_host(host, self._visitor(request)):
            text = "unknown host name; open the page by address or add the name to server.allowed_hosts"
            raise web.HTTPForbidden(text=text)
        request[_CHECKED_HOST] = host
        return await handler(request)

    def _visitor(self, request: web.Request) -> Visitor:
        """The peer of the socket. Headers that claim another address are not looked at."""
        peer = request.get_extra_info("peername")
        return self._access.visitor(peer[0] if peer else None)

    def _trader(self, request: web.Request) -> Visitor:
        visitor = self._visitor(request)
        if not visitor.may_trade:
            raise web.HTTPForbidden(text="only for addresses in server.trading_clients")
        return visitor

    # --- the page ---------------------------------------------------------------------------------------

    async def _serve_page(self, _request: web.Request) -> web.StreamResponse:
        path = self._build.page()
        if path is None:
            return web.Response(status=503, text=_NO_BUILD, content_type="text/html", headers=_ASK_AGAIN)
        return web.FileResponse(path, headers=_ASK_AGAIN)

    async def _serve_asset(self, request: web.Request) -> web.StreamResponse:
        return _file(self._build.asset(request.match_info["name"]), _KEEP_FOR_EVER)

    async def _serve_extra(self, request: web.Request) -> web.StreamResponse:
        return _file(self._build.extra(request.match_info["name"]), _ASK_AGAIN)

    async def _open_socket(self, request: web.Request) -> web.StreamResponse:
        _require_own_page(request)
        return await self._sockets.handle(request, self._visitor(request))

    async def _say_goodbye(self, _app: web.Application) -> None:
        await self._sockets.close()

    async def _report_health(self, request: web.Request) -> web.StreamResponse:
        return web.json_response(self._health(self._visitor(request)), headers=_DO_NOT_KEEP)

    # --- drawings ---------------------------------------------------------------------------------------

    async def _read_drawings(self, request: web.Request) -> web.StreamResponse:
        self._trader(request)
        try:
            document = await self._drawings.read(self._family(request), request.query.get("month"))
        except NoContractYet as error:
            raise web.HTTPServiceUnavailable(text=str(error)) from error
        return web.json_response(document, headers=_DO_NOT_KEEP)

    async def _write_drawings(self, request: web.Request) -> web.StreamResponse:
        _require_own_page(request)
        self._trader(request)
        family = self._family(request)
        try:
            await self._drawings.write(family, await request.read())
        except BadDrawings as error:
            raise web.HTTPBadRequest(text=str(error)) from error
        except OtherMonth as error:
            raise web.HTTPConflict(text=str(error)) from error
        except NoContractYet as error:
            raise web.HTTPServiceUnavailable(text=str(error)) from error
        return web.Response(status=204)

    def _family(self, request: web.Request) -> str:
        family = request.match_info["family"]
        if family not in self._drawings:
            raise web.HTTPNotFound(text="there are no drawings under this name")
        return family

    # --- the simulator ----------------------------------------------------------------------------------

    async def _command_simulator(self, request: web.Request) -> web.StreamResponse:
        _require_own_page(request)
        self._trader(request)
        assert self._simulate is not None  # else there is no such route
        name, args = _parse_command(await request.read())
        try:
            self._simulate(name, args)
        except (ValueError, PachartError) as error:
            raise web.HTTPBadRequest(text=str(error)) from error
        return web.Response(status=204)


def _require_own_page(request: web.Request) -> None:
    if not is_same_origin(request.headers.get("Origin"), request[_CHECKED_HOST]):
        raise web.HTTPForbidden(text="only for pages of this server")


async def _add_security_headers(request: web.Request, response: web.StreamResponse) -> None:
    response.headers.update(security_headers(request.get(_CHECKED_HOST)))


def _file(path: Path | None, headers: Mapping[str, str]) -> web.StreamResponse:
    if path is None:
        raise web.HTTPNotFound
    return web.FileResponse(path, headers=headers)


def _parse_command(body: bytes) -> tuple[str, dict[str, Any]]:
    try:
        command = json.loads(body)
    except (ValueError, RecursionError) as error:
        raise web.HTTPBadRequest(text="not valid JSON") from error
    match command:
        case {"name": str(name), "args": dict(args)}:
            return name, args
    raise web.HTTPBadRequest(text='must be {"name": text, "args": object}')
