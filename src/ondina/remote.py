"""Remote commands from the speaker (DACP).

When you tap a HomePod, or use play/pause/next on its AirPlay controls, the
speaker sends the command back to the sender. It finds the sender through the
DACP-ID header that came with the stream: it looks up the Bonjour service
`iTunes_Ctrl_<DACP-ID>._dacp._tcp` and sends plain HTTP requests such as
`GET /ctrl-int/1/playpause`, with an `Active-Remote` header that must match
the one we sent.

This module runs that small HTTP server and announces it with zeroconf.
Commands are passed on as simple names: playpause, play, pause, stop, next,
previous, volumeup, volumedown, mute.
"""

from __future__ import annotations

import logging
import socket
from typing import Callable, Optional

from aiohttp import web

from .streamer import ACTIVE_REMOTE, DACP_ID

_LOGGER = logging.getLogger(__name__)

COMMANDS = {
    "playpause": "playpause",
    "play": "play",
    "pause": "pause",
    "stop": "stop",
    "nextitem": "next",
    "previtem": "previous",
    "volumeup": "volumeup",
    "volumedown": "volumedown",
    "mutetoggle": "mute",
    "beginff": None,  # fast-forward / rewind: nothing sensible to map to
    "beginrew": None,
    "playresume": "play",
}


def _local_ip() -> str:
    """The LAN address speakers can reach (the one used for outgoing traffic)."""
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("192.0.2.1", 9))  # TEST-NET address: nothing is sent
        return s.getsockname()[0]
    except OSError:
        return "127.0.0.1"
    finally:
        s.close()


class RemoteControlServer:
    def __init__(self, on_command: Callable[[str], None]) -> None:
        self._on_command = on_command
        self._runner: Optional[web.AppRunner] = None
        self._zc = None
        self._info = None
        self.port = 0

    async def start(self) -> None:
        if self._runner is not None:
            return
        app = web.Application()
        app.router.add_get("/ctrl-int/1/{command}", self._handle)
        app.router.add_get("/server-info", self._server_info)
        runner = web.AppRunner(app, access_log=None)
        await runner.setup()
        site = web.TCPSite(runner, host="0.0.0.0", port=0)
        await site.start()
        self.port = site._server.sockets[0].getsockname()[1]
        self._runner = runner
        await self._announce()

    async def _announce(self) -> None:
        from zeroconf import ServiceInfo
        from zeroconf.asyncio import AsyncZeroconf

        ip = _local_ip()
        self._info = ServiceInfo(
            "_dacp._tcp.local.",
            f"iTunes_Ctrl_{DACP_ID}._dacp._tcp.local.",
            addresses=[socket.inet_aton(ip)],
            port=self.port,
            properties={"txtvers": "1", "Ver": "131075", "DbId": DACP_ID,
                        "OSsi": "0x1F5"},
            server=f"ondina-{DACP_ID.lower()}.local.",
        )
        self._zc = AsyncZeroconf()
        await self._zc.async_register_service(self._info)
        _LOGGER.debug("DACP server on %s:%d", ip, self.port)

    async def stop(self) -> None:
        if self._zc is not None:
            try:
                await self._zc.async_unregister_service(self._info)
            finally:
                await self._zc.async_close()
            self._zc = None
        if self._runner is not None:
            await self._runner.cleanup()
            self._runner = None

    async def _server_info(self, _request: web.Request) -> web.Response:
        return web.Response(status=200)

    async def _handle(self, request: web.Request) -> web.Response:
        if request.headers.get("Active-Remote") != ACTIVE_REMOTE:
            return web.Response(status=403)
        name = COMMANDS.get(request.match_info["command"])
        _LOGGER.debug("Remote command %s -> %s", request.match_info["command"], name)
        if name:
            try:
                self._on_command(name)
            except Exception:
                _LOGGER.exception("remote command handler failed")
        return web.Response(status=204)
