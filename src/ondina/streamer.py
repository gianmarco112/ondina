"""Discovery and RAOP streaming on top of pyatv."""

from __future__ import annotations

import asyncio
import logging
import time
from random import randrange
from typing import Optional

import pyatv
from pyatv.const import Protocol
from pyatv.interface import MediaMetadata
from pyatv.protocols import raop as _raop
from pyatv.protocols.raop.audio_source import AudioSource
from pyatv.protocols.raop.protocols import StreamContext

_LOGGER = logging.getLogger(__name__)

DEFAULT_LATENCY_MS = 1500  # what pyatv uses: 22050 + 44100 frames

_latency_frames: Optional[int] = None

# One DACP identity for every session this process opens. Speakers use it to
# send remote commands (play/pause, next...) back to us; see remote.py.
DACP_ID = f"{randrange(2 ** 64):016X}"
ACTIVE_REMOTE = str(randrange(2 ** 32))

# Playback manager of each live session, by receiver IP address.
_managers: dict[str, object] = {}


def _install_hooks() -> None:
    """Teach pyatv a few things it does not do out of the box.

    1. Accept an already-open AudioSource (our live buffer) in stream_file().
       pyatv only takes file paths, URLs and byte readers that miniaudio decodes.
    2. Use a configurable receiver buffer. pyatv hard-codes 1.5 s of latency in
       StreamContext.reset(); the receiver plays each sample that long after the
       time announced in the sync packets.
    3. Keep a handle on each session (RTSP connection and stream client), to
       notice when a receiver closes it (pyatv keeps sending audio in that case
       and only fails at TEARDOWN) and to update the track title mid-stream.
    4. Use our own DACP identity, so remote commands reach remote.py.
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

    original_setup = _raop.RaopPlaybackManager.setup

    async def setup(self, *args, **kwargs):
        result = await original_setup(self, *args, **kwargs)
        rtsp = getattr(self, "_rtsp", None)
        if rtsp is not None:
            # No RTSP request has been sent yet at this point.
            rtsp.dacp_id = DACP_ID
            rtsp.active_remote = ACTIVE_REMOTE
        _managers[str(self.core.config.address)] = self
        return result

    _raop.RaopPlaybackManager.setup = setup

    # 5. Link quality: count the packets each speaker asks to have resent, and
    #    time the periodic /feedback request (a round trip to the speaker).
    from pyatv.protocols.raop import stream_client as _sc
    from pyatv.support import rtsp as _rtsp

    from . import quality

    original_resend = _sc.ControlClient._retransmit_lost_packets

    def resend(self, request, addr):
        try:
            quality.monitor(addr[0]).add_lost(int(request.lost_packets))
        except Exception:  # statistics must never break streaming
            pass
        return original_resend(self, request, addr)

    _sc.ControlClient._retransmit_lost_packets = resend

    original_feedback = _rtsp.RtspSession.feedback

    async def feedback(self, *args, **kwargs):
        start = time.perf_counter()
        result = await original_feedback(self, *args, **kwargs)
        try:
            quality.monitor(self.connection.remote_ip).add_rtt(
                (time.perf_counter() - start) * 1000)
        except Exception:
            pass
        return result

    _rtsp.RtspSession.feedback = feedback

    # 6. Low-latency (gaming) mode: pyatv tells AirPlay 2 receivers that the
    #    smallest buffer it will use is 11025 frames (250 ms). Announce our
    #    own buffer instead, so a receiver may accept less.
    original_rtsp_setup = _rtsp.RtspSession.setup

    async def rtsp_setup(self, headers=None, body=None):
        if (_latency_frames is not None and isinstance(body, dict)
                and isinstance(body.get("streams"), list)):
            for stream in body["streams"]:
                if "latencyMin" in stream:
                    stream["latencyMin"] = min(stream["latencyMin"], _latency_frames)
        if isinstance(body, dict) and isinstance(body.get("streams"), list):
            if _uses_alac(self.connection.remote_ip):
                for stream in body["streams"]:
                    if stream.get("ct") == CT_PCM:
                        stream["ct"] = CT_ALAC
                        stream["audioFormat"] = FORMAT_ALAC_44100_16_2
        return await original_rtsp_setup(self, headers=headers, body=body)

    _rtsp.RtspSession.setup = rtsp_setup

    # 8. ALAC for speakers that do not take raw PCM (Sonos, for example): wrap
    #    each packet in an uncompressed ALAC frame before it is encrypted.
    from pyatv.protocols.raop.protocols import airplayv2 as _ap2

    from . import alac

    original_send = _ap2.AirPlayV2.send_audio_packet

    async def send_audio_packet(self, transport, rtp_header, audio):
        if _uses_alac(self.rtsp.connection.remote_ip):
            audio = alac.encode(audio)
        return await original_send(self, transport, rtp_header, audio)

    _ap2.AirPlayV2.send_audio_packet = send_audio_packet
    _raop._ondina_hooked = True


# AirPlay 2 audio formats: "ct" (compression type) and audioFormat bit flags.
CT_PCM, CT_ALAC = 1, 2
FORMAT_PCM_44100_16_2 = 1 << 11
FORMAT_ALAC_44100_16_2 = 1 << 18

_alac_addresses: set[str] = set()


def _uses_alac(address: str) -> bool:
    return address in _alac_addresses


def pick_format(info: dict) -> str:
    """'pcm' or 'alac' for a speaker, from its /info card.

    Realtime streams are announced either as a bit mask
    (supportedFormats.audioStream) or as a list of bit numbers
    (supportedAudioFormatsExtended.audioStream). Prefer PCM when offered.
    """
    bits: set[int] = set()
    mask = (info.get("supportedFormats") or {}).get("audioStream")
    if isinstance(mask, int) and mask > 0:
        bits |= {b for b in range(64) if mask >> b & 1}
    extended = (info.get("supportedAudioFormatsExtended") or {}).get("audioStream")
    if isinstance(extended, list):
        bits |= {b for b in extended if isinstance(b, int)}
    if not bits or 11 in bits:
        return "pcm"  # nothing announced: keep pyatv's default
    if 18 in bits:
        return "alac"
    return "pcm"


async def read_info(address: str, port: int = 7000, timeout: float = 4.0) -> dict:
    """The speaker's /info card (capabilities); plays nothing."""
    import plistlib

    reader, writer = await asyncio.wait_for(
        asyncio.open_connection(address, port), timeout)
    try:
        writer.write(b"GET /info RTSP/1.0\r\nCSeq: 0\r\n"
                     b"User-Agent: AirPlay/550.10\r\n\r\n")
        await writer.drain()
        head = await asyncio.wait_for(reader.readuntil(b"\r\n\r\n"), timeout)
        length = 0
        for line in head.split(b"\r\n"):
            if line.lower().startswith(b"content-length:"):
                length = int(line.split(b":", 1)[1])
        body = await asyncio.wait_for(reader.readexactly(length), timeout)
        return plistlib.loads(body) if body else {}
    finally:
        writer.close()


async def choose_format(conf) -> str:
    """Look up the speaker's formats and remember whether it needs ALAC."""
    address = str(conf.address)
    port = next((s.port for s in conf.services if s.protocol.name == "RAOP"), 7000)
    try:
        fmt = pick_format(await read_info(address, port))
    except Exception:  # no /info: keep the default
        _LOGGER.debug("Reading /info from %s failed", address, exc_info=True)
        fmt = "pcm"
    if fmt == "alac":
        _alac_addresses.add(address)
    else:
        _alac_addresses.discard(address)
    return fmt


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


class PairingRequired(Exception):
    """The receiver wants a PIN (Apple TV with access control)."""


async def begin_pairing(conf):
    """Start pairing; the receiver shows a PIN. Returns the pairing handler."""
    loop = asyncio.get_running_loop()
    handler = await pyatv.pair(conf, Protocol.RAOP, loop)
    await handler.begin()
    return handler


async def finish_pairing(handler, pin: str) -> Optional[str]:
    """Finish pairing with the PIN; returns credentials to store, or None."""
    try:
        handler.pin(int(pin))
        await handler.finish()
        if handler.has_paired:
            return handler.service.credentials
        return None
    finally:
        await handler.close()


class RaopSession:
    """One connection to one receiver."""

    def __init__(self, conf, credentials: Optional[str] = None) -> None:
        self.conf = conf
        self.atv = None
        if credentials:
            conf.set_credentials(Protocol.RAOP, credentials)

    @property
    def address(self) -> str:
        return str(self.conf.address)

    async def connect(self) -> None:
        _install_hooks()
        self.audio_format = await choose_format(self.conf)
        loop = asyncio.get_running_loop()
        # Only RAOP: the AirPlay remote-control channel is refused by HomePods
        # for unpaired clients and is not needed for audio.
        try:
            self.atv = await pyatv.connect(self.conf, loop, protocol=Protocol.RAOP)
        except pyatv.exceptions.AuthenticationError as ex:
            raise PairingRequired(str(ex)) from ex

    async def stream(self, source: AudioSource, metadata=None) -> None:
        try:
            await self.atv.stream.stream_file(source, metadata=metadata)
        except pyatv.exceptions.AuthenticationError as ex:
            raise PairingRequired(str(ex)) from ex
        except pyatv.exceptions.HttpError as ex:
            if "403" in str(ex) or "470" in str(ex) or "401" in str(ex):
                raise PairingRequired(str(ex)) from ex
            raise

    async def set_volume(self, pct: float) -> None:
        await self.atv.audio.set_volume(max(0.0, min(100.0, pct)))

    async def set_metadata(self, title: str, artist: str, album: str) -> None:
        """Update the track shown/announced by the receiver while streaming."""
        manager = _managers.get(self.address)
        client = getattr(manager, "_stream_client", None)
        context = getattr(manager, "_context", None)
        if client is None or context is None:
            return
        meta = MediaMetadata(title=title, artist=artist, album=album, duration=0.0)
        client._metadata = meta  # keeps pyatv's own playback_info in step
        await client.rtsp.set_metadata(
            context.rtsp_session, context.rtpseq, context.rtptime, meta
        )

    @property
    def connected(self) -> bool:
        """False once the receiver has closed the RTSP session."""
        manager = _managers.get(self.address)
        conn = getattr(manager, "_connection", None)
        return conn is None or getattr(conn, "transport", None) is not None

    @property
    def volume(self) -> float:
        return self.atv.audio.volume

    def close(self) -> None:
        from . import quality

        _managers.pop(self.address, None)
        quality.forget(self.address)  # next connection starts fresh counters
        if self.atv:
            self.atv.close()
            self.atv = None
