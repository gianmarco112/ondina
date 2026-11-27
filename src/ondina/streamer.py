"""Discovery and RAOP streaming on top of pyatv."""

from __future__ import annotations

import asyncio
import logging
from typing import Optional

import pyatv
from pyatv.const import Protocol
from pyatv.protocols import raop as _raop
from pyatv.protocols.raop.audio_source import AudioSource
from pyatv.protocols.raop.protocols import StreamContext

_LOGGER = logging.getLogger(__name__)

DEFAULT_LATENCY_MS = 1500  # what pyatv uses: 22050 + 44100 frames

_latency_frames: Optional[int] = None


def _install_hooks() -> None:
    """Teach pyatv two things it does not do out of the box.

    1. Accept an already-open AudioSource (our live buffer) in stream_file().
       pyatv only takes file paths, URLs and byte readers that miniaudio decodes.
    2. Use a configurable receiver buffer. pyatv hard-codes 1.5 s of latency in
       StreamContext.reset(); the receiver plays each sample that long after the
       time announced in the sync packets.
    """
    if getattr(_raop, "_ondina_hooked", False):
        return
    original_open = _raop.open_source

    async def open_source(source, *args, **kwargs):
        if isinstance(source, AudioSource):
            return source
        return await original_open(source, *args, **kwargs)

    _raop.open_source = open_source

    original_reset = StreamContext.reset

    def reset(self: StreamContext) -> None:
        original_reset(self)
        if _latency_frames is not None:
            self.latency = _latency_frames

    StreamContext.reset = reset

    # 3. Remember the RTSP connection, so we can notice when the receiver closes
    #    the session (for example because another sender took the speaker).
    #    pyatv keeps sending audio in that case and only fails at TEARDOWN.
    original_setup = _raop.RaopPlaybackManager.setup

    async def setup(self, *args, **kwargs):
        result = await original_setup(self, *args, **kwargs)
        global _rtsp_connection
        _rtsp_connection = getattr(self, "_connection", None)
        return result

    _raop.RaopPlaybackManager.setup = setup
    _raop._ondina_hooked = True


_rtsp_connection = None


def receiver_connected() -> bool:
    """False once the receiver has closed the current RTSP session."""
    conn = _rtsp_connection
    return conn is None or getattr(conn, "transport", None) is not None


def set_receiver_latency(ms: int, sample_rate: int = 44100) -> None:
    global _latency_frames
    _latency_frames = int(sample_rate * ms / 1000)


async def discover(timeout: float = 4.0, hosts: Optional[list[str]] = None):
    """Return the devices that offer RAOP (AirPlay audio)."""
    loop = asyncio.get_running_loop()
    confs = await pyatv.scan(
        loop, timeout=timeout, hosts=hosts, protocol={Protocol.RAOP}
    )
    return sorted(confs, key=lambda c: c.name.lower())


async def find_device(name_or_ip: str, timeout: float = 4.0):
    """Find a device by IP address (unicast query) or by (partial) name."""
    parts = name_or_ip.split(".")
    if len(parts) == 4 and all(p.isdigit() for p in parts):
        confs = await discover(timeout, hosts=[name_or_ip])
        if confs:
            return confs[0]
        raise LookupError(f"No AirPlay receiver answered at {name_or_ip}")
    confs = await discover(timeout)
    wanted = name_or_ip.lower()
    exact = [c for c in confs if c.name.lower() == wanted]
    partial = [c for c in confs if wanted in c.name.lower()]
    match = exact or partial
    if not match:
        names = ", ".join(c.name for c in confs) or "none"
        raise LookupError(f"No receiver named {name_or_ip!r} (found: {names})")
    return match[0]


class RaopSession:
    """One connection to one receiver."""

    def __init__(self, conf) -> None:
        self.conf = conf
        self.atv = None

    async def connect(self) -> None:
        _install_hooks()
        loop = asyncio.get_running_loop()
        # Only RAOP: the AirPlay remote-control channel is refused by HomePods
        # for unpaired clients and is not needed for audio.
        self.atv = await pyatv.connect(self.conf, loop, protocol=Protocol.RAOP)

    async def stream(self, source: AudioSource) -> None:
        await self.atv.stream.stream_file(source)

    async def set_volume(self, pct: float) -> None:
        await self.atv.audio.set_volume(max(0.0, min(100.0, pct)))

    @property
    def volume(self) -> float:
        return self.atv.audio.volume

    def close(self) -> None:
        global _rtsp_connection
        _rtsp_connection = None
        if self.atv:
            self.atv.close()
            self.atv = None
