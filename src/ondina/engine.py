"""Streaming engine that runs on its own asyncio thread.

The GUI (or any other front end) calls the thread-safe methods below and gets
events back through the `notify` callback, which is called on the engine
thread: the front end must hand them over to its own thread.

One capture feeds any number of speakers ("links"). Each link has its own
connection, jitter buffer and retry loop, so one speaker dropping out does not
stop the others. All links use the same receiver buffer and are fed the same
audio at the same moment, so they play roughly in sync (best effort: within a
few tens of milliseconds, depending on each speaker's own output delay).

Once play() is called a link keeps going: if its speaker can't be found, or
the connection fails or drops, it retries with growing pauses. The exception
is when a reachable speaker closes the session itself: another sender (an
iPhone, another PC) took it over, and Ondina lets it go.

Auto mode: the capture keeps running while idle; when the PC starts playing
sound the engine connects by itself, and after a configurable silence it
disconnects, freeing the speakers for other people.
"""

from __future__ import annotations

import array
import asyncio
import logging
import threading
import time
from concurrent.futures import Future
from dataclasses import dataclass, field
from typing import Callable, Optional

from pyatv.support.rtsp import FRAMES_PER_PACKET

from . import quality
from .capture import LoopbackCapture, list_output_devices
from .eq import Equalizer
from .source import LiveSource
from .streamer import (
    PairingRequired,
    RaopSession,
    begin_pairing,
    discover,
    find_device,
    finish_pairing,
    set_receiver_latency,
)

_LOGGER = logging.getLogger(__name__)

SAMPLE_RATE = 44100
RETRY_DELAYS = [2, 5, 10, 20, 30]  # seconds; the last one repeats
SOUND_THRESHOLD = 64  # int16 peak; anything quieter counts as silence
SOUND_HOLD_S = 0.4  # sound must last this long to trigger auto-connect
ADVICE_AFTER_S = 15  # weak link this long (s) before suggesting a longer delay

# Events sent to notify(event, data):
#   "receivers"    list of (name, address, model)
#   "state"        {"state": "idle"|"connecting"|"playing"|"waiting",
#                   "receivers": {name: link state}, "retry_in": seconds}
#   "volume"       float 0-100
#   "stats"        {"pc_ms": float, "receiver_ms": int}
#   "error"        (code or message, receiver name or None);
#                  codes: "receiver_closed", "receiver_lost", "pairing_failed"
#   "pairing"      receiver name: it needs a PIN (shown on the TV)
#   "paired"       (receiver name, credentials) to store
#   "auto"         "connect" | "release" (auto mode acted)
Notify = Callable[[str, object], None]


@dataclass
class Source:
    """What to capture: an output device, or one app (process loopback)."""

    device: Optional[str] = None
    process_name: Optional[str] = None  # e.g. "Spotify.exe"


@dataclass
class Link:
    name: str
    state: str = "connecting"
    session: Optional[RaopSession] = None
    source: Optional[LiveSource] = None
    task: Optional[asyncio.Task] = None
    retry_in: int = 0
    weak_for: int = 0  # consecutive seconds of weak quality
    advised: bool = False


@dataclass
class Settings:
    receivers: list[str] = field(default_factory=list)
    latency_ms: int = 500
    volume: float = 10.0
    source: Source = field(default_factory=Source)
    credentials: dict = field(default_factory=dict)  # receiver name -> creds
    gaming: bool = False  # lowest delay: small buffers everywhere
    eq: tuple = (0.0, 0.0, 0.0)  # bass, middle, treble in dB


# Gaming mode: capture every 5 ms and keep about two packets queued on the PC
# (normal mode: 10 ms capture, 20 ms queue). pyatv takes audio in packets of
# 352 frames (8 ms): a queue smaller than that runs dry all the time and the
# stream fills the gaps with silence, which is heard as constant dropouts.
# The receiver buffer comes from Settings.latency_ms.
CAPTURE_MS = {False: 10, True: 5}
PC_BUFFER_MS = {False: (20, 80), True: (16, 40)}  # (target, max)


class Engine:
    def __init__(self, notify: Notify) -> None:
        self._notify = notify
        self._loop = asyncio.new_event_loop()
        self._thread = threading.Thread(
            target=self._loop.run_forever, name="ondina-engine", daemon=True
        )
        self._thread.start()
        self._receivers: dict = {}  # name -> pyatv config
        self._links: dict[str, Link] = {}
        self._capture: Optional[LoopbackCapture] = None
        self._capture_spec: Optional[Source] = None
        self._lock = threading.Lock()  # guards the list of sources fed by capture
        self._feeds: list[LiveSource] = []
        self.settings = Settings()
        self.state = "idle"
        self.volume = 10.0
        # Sound detection (written by the capture thread).
        self._last_sound = 0.0
        self._sound_since = 0.0
        # Auto mode.
        self.auto_connect = False
        self.auto_release_min = 0  # 0 = never
        self._auto_task: Optional[asyncio.Task] = None
        self._pairing: dict = {}  # receiver name -> pyatv pairing handler
        self._metadata = ("", "", "")
        self._eq = Equalizer()
        self._started_at = 0.0

    # ---- thread-safe API ------------------------------------------------

    def refresh(self) -> Future:
        return self._submit(self._refresh())

    def play(self, settings: Settings) -> Future:
        return self._submit(self._play(settings))

    def stop(self) -> Future:
        return self._submit(self._stop())

    def set_volume(self, pct: float) -> Future:
        return self._submit(self._set_volume(pct))

    def set_eq(self, bass_db: float, mid_db: float, treble_db: float) -> None:
        # Applied on the capture thread at the next block; no restart needed.
        self._eq.set(bass_db, mid_db, treble_db)
        self.settings.eq = self._eq.gains

    def set_metadata(self, title: str, artist: str, album: str) -> Future:
        return self._submit(self._set_metadata(title, artist, album))

    def set_auto(self, settings: Settings, connect: bool, release_min: int) -> Future:
        return self._submit(self._set_auto(settings, connect, release_min))

    def begin_pairing(self, receiver: str) -> Future:
        return self._submit(self._begin_pairing(receiver))

    def finish_pairing(self, receiver: str, pin: str) -> Future:
        return self._submit(self._finish_pairing(receiver, pin))

    def run(self, coro) -> Future:
        """Run any coroutine on the engine loop (used by add-ons)."""
        return self._submit(coro)

    def shutdown(self) -> None:
        try:
            self._submit(self._shutdown()).result(timeout=6)
        except Exception:  # best effort on exit
            pass
        self._loop.call_soon_threadsafe(self._loop.stop)

    @staticmethod
    def output_devices() -> list[str]:
        return list_output_devices()

    @property
    def active(self) -> bool:
        """True from play() until stop(), including while reconnecting."""
        return bool(self._links)

    @property
    def receiver_names(self) -> list[str]:
        return list(self._links)

    @property
    def loop(self) -> asyncio.AbstractEventLoop:
        return self._loop

    # ---- capture (shared by all links) ------------------------------------

    def _on_pcm(self, pcm: bytes) -> None:
        """Capture thread: detect sound and feed every link."""
        pcm = self._eq.process(pcm)  # no-op unless an equaliser band is moved
        samples = array.array("h", pcm)
        if samples:
            peak = max(max(samples), -min(samples))
            now = time.monotonic()
            if peak > SOUND_THRESHOLD:
                if not self._sound_since:
                    self._sound_since = now
                self._last_sound = now
            elif now - self._last_sound > SOUND_HOLD_S:
                self._sound_since = 0.0
        with self._lock:
            feeds = list(self._feeds)
        for src in feeds:
            src.write(pcm)

    def _ensure_capture(self, spec: Source) -> None:
        period = CAPTURE_MS[self.settings.gaming]
        if (self._capture is not None and self._capture_spec == spec
                and self._capture.period_ms == period):
            return
        self._stop_capture()
        pid = 0
        if spec.process_name:
            from .winsys import find_process

            pid = find_process(spec.process_name)
            if not pid:
                raise LookupError(f"{spec.process_name} is not running")
        cap = LoopbackCapture(
            self._on_pcm, device=spec.device, sample_rate=SAMPLE_RATE, process_id=pid,
            period_ms=period,
        )
        cap.start()
        self._capture, self._capture_spec = cap, spec

    def _stop_capture(self) -> None:
        if self._capture is not None:
            self._capture.stop()
        self._capture = None
        self._capture_spec = None

    def _maybe_stop_capture(self) -> None:
        if not self._links and not self.auto_connect:
            self._stop_capture()

    # ---- engine thread ----------------------------------------------------

    def _submit(self, coro) -> Future:
        fut = asyncio.run_coroutine_threadsafe(coro, self._loop)
        fut.add_done_callback(self._report_failure)
        return fut

    def _report_failure(self, fut: Future) -> None:
        if not fut.cancelled() and fut.exception():
            ex = fut.exception()
            _LOGGER.debug("Engine call failed", exc_info=ex)
            self._notify("error", (str(ex) or type(ex).__name__, None))

    def _publish_state(self) -> None:
        links = self._links.values()
        if not self._links:
            state = "idle"
        elif any(l.state == "playing" for l in links):
            state = "playing"
        elif any(l.state == "connecting" for l in links):
            state = "connecting"
        else:
            state = "waiting"
        self.state = state
        retry = min((l.retry_in for l in links if l.state == "waiting"), default=0)
        self._notify(
            "state",
            {"state": state,
             "receivers": {l.name: l.state for l in links},
             "retry_in": retry},
        )

    async def _refresh(self) -> None:
        confs = await discover(4.0)
        self._receivers = {c.name: c for c in confs}
        rows = []
        for c in confs:
            model = c.device_info.model_str if c.device_info else ""
            rows.append((c.name, str(c.address), model))
        self._notify("receivers", rows)

    async def _play(self, settings: Settings) -> None:
        await self._stop()
        if not settings.receivers:
            raise LookupError("no speaker selected")
        self.settings = settings
        self.volume = settings.volume
        self._eq.set(*settings.eq)
        self._started_at = time.monotonic()
        set_receiver_latency(settings.latency_ms, SAMPLE_RATE)
        self._ensure_capture(settings.source)
        from .winsys import high_res_timer

        high_res_timer(settings.gaming)
        for name in settings.receivers:
            link = Link(name)
            self._links[name] = link
            link.task = asyncio.create_task(self._supervise(link))
        self._publish_state()

    async def _supervise(self, link: Link) -> None:
        attempt = 0
        try:
            while link.name in self._links:
                link.state = "connecting"
                self._publish_state()
                try:
                    await self._open(link)
                except asyncio.CancelledError:
                    raise
                except PairingRequired:
                    self._notify("pairing", link.name)
                    break
                except Exception as ex:
                    _LOGGER.debug("Connect to %s failed", link.name, exc_info=True)
                    self._notify("error", (str(ex) or type(ex).__name__, link.name))
                    attempt = await self._wait_retry(link, attempt)
                    continue
                attempt = 0
                reason = await self._run(link)
                if link.name not in self._links:
                    break
                if reason == "pairing":
                    self._notify("pairing", link.name)
                    break
                if reason == "receiver_closed" and await self._still_reachable(link):
                    # Reachable but it closed on us: someone else is using it.
                    self._notify("error", (reason, link.name))
                    break
                if reason == "receiver_closed":
                    reason = "receiver_lost"  # rebooting or off the network
                if reason:
                    self._notify("error", (reason, link.name))
                attempt = await self._wait_retry(link, attempt)
        finally:
            if self._links.get(link.name) is link:
                del self._links[link.name]
            self._publish_state()
            self._maybe_stop_capture()

    async def _still_reachable(self, link: Link) -> bool:
        conf = self._receivers.get(link.name)
        if conf is None:
            return False
        await asyncio.sleep(2)
        try:
            found = await discover(3.0, hosts=[str(conf.address)])
        except Exception:
            return False
        return bool(found)

    async def _wait_retry(self, link: Link, attempt: int) -> int:
        delay = RETRY_DELAYS[min(attempt, len(RETRY_DELAYS) - 1)]
        link.state, link.retry_in = "waiting", delay
        self._publish_state()
        await asyncio.sleep(delay)
        # Rescan before retrying: the speaker may have a new address.
        try:
            await self._refresh()
        except Exception:
            pass
        return attempt + 1

    async def _open(self, link: Link) -> None:
        conf = self._receivers.get(link.name) or await find_device(link.name)
        session = RaopSession(conf, self.settings.credentials.get(link.name))
        await session.connect()
        try:
            await session.set_volume(self.volume)
        except BaseException:
            session.close()
            raise
        link.session = session

    async def _run(self, link: Link) -> Optional[str]:
        """Stream until stopped or the connection ends; return why it ended."""
        session = link.session
        target, most = PC_BUFFER_MS[self.settings.gaming]
        src = LiveSource(SAMPLE_RATE, 2, target_ms=target, max_ms=most)
        link.source = src
        with self._lock:
            self._feeds.append(src)
        link.state = "playing"
        self._publish_state()
        self._notify("volume", self.volume)
        watchdog = asyncio.create_task(self._watch(link))
        title, artist, album = self._metadata
        from pyatv.interface import MediaMetadata

        meta = MediaMetadata(title=title or "PC audio", artist=artist or "Windows",
                             album=album or None, duration=0.0)
        reason = None
        try:
            await session.stream(src, metadata=meta)
        except asyncio.CancelledError:
            raise
        except PairingRequired:
            reason = "pairing"
        except Exception as ex:
            reason = None if session.connected else "receiver_closed"
            reason = reason or str(ex) or type(ex).__name__
        finally:
            if watchdog.done() and not watchdog.cancelled() and watchdog.result():
                reason = watchdog.result()
            watchdog.cancel()
            with self._lock:
                if src in self._feeds:
                    self._feeds.remove(src)
            session.close()
            link.session = link.source = None
        return reason

    async def _watch(self, link: Link) -> Optional[str]:
        src, session = link.source, link.session
        started = time.monotonic()
        link.weak_for = 0
        link.advised = False
        while True:
            await asyncio.sleep(1.0)
            if not session.connected:
                src.close_stream()
                return "receiver_closed"
            lv = src.stats.level_samples[-200:]
            buf_ms = sum(lv) / len(lv) / SAMPLE_RATE * 1000 if lv else 0.0
            self._notify(
                "stats", {"pc_ms": 10 + buf_ms, "receiver_ms": self.settings.latency_ms}
            )
            self._check_quality(link, started)

    def _check_quality(self, link: Link, started: float) -> None:
        """Publish the link's quality; advise a longer delay if it stays weak."""
        session = link.session
        if session is None:
            return
        span = min(time.monotonic() - started, quality.LinkMonitor.WINDOW_S)
        packets = int(span * SAMPLE_RATE / FRAMES_PER_PACKET)
        q = quality.monitor(session.address).snapshot(packets)
        if src_stats := (link.source.stats if link.source else None):
            q_dict = q.as_dict()
            q_dict["underruns"] = src_stats.underruns
        else:
            q_dict = q.as_dict()
        self._notify("quality", (link.name, q_dict))
        current = self.settings.latency_ms
        too_short = q.suggested_ms > current and not self.settings.gaming
        if 0 <= q.bars <= 1 and (too_short or self.settings.gaming):
            link.weak_for += 1
        else:
            link.weak_for = 0
        # Weak for 15 s in a row: suggest once per connection.
        if link.weak_for >= ADVICE_AFTER_S and not link.advised:
            link.advised = True
            self._notify("advice", (link.name, q.suggested_ms, q_dict))

    # ---- connection test -------------------------------------------------------

    def link_test(self, receivers: list[str], deep: bool) -> Future:
        return self._submit(self._link_test(receivers, deep))

    async def _link_test(self, receivers: list[str], deep: bool) -> None:
        from . import linktest

        results: dict = {"pc": await asyncio.to_thread(linktest.pc_connection),
                         "speakers": {}, "deep": deep}
        if deep:
            await self._stop()  # the deep test needs the speakers to itself
        for name in receivers:
            self._notify("linktest_progress", name)
            try:
                conf = self._receivers.get(name) or await find_device(name)
                port = next((s.port for s in conf.services
                             if s.protocol.name == "RAOP"), 7000)
                res = await asyncio.to_thread(
                    linktest.quick_test, str(conf.address), port)
                if deep:
                    dq = await linktest.deep_test(
                        conf, self.settings.credentials.get(name))
                    res["deep"] = dq.as_dict()
                    # Real traffic counts more than pings: keep the worse of the two.
                    if 0 <= dq.bars < res["quality"]["bars"] or (
                            dq.suggested_ms > res["quality"]["suggested_ms"]):
                        res["quality"] = dq.as_dict()
            except Exception as ex:
                res = {"error": str(ex) or type(ex).__name__}
            results["speakers"][name] = res
        self._notify("linktest", results)

    async def _stop(self) -> None:
        links = list(self._links.values())
        self._links.clear()  # supervisors see this and finish
        for link in links:
            if link.source is not None:
                # Let pyatv finish cleanly (it sends TEARDOWN) instead of cancelling.
                link.source.close_stream()
        for link in links:
            if link.task is None:
                continue
            try:
                await asyncio.wait_for(asyncio.shield(link.task), timeout=4)
            except Exception:
                link.task.cancel()
        self._publish_state()
        self._maybe_stop_capture()
        from .winsys import high_res_timer

        high_res_timer(False)

    async def _shutdown(self) -> None:
        self.auto_connect = False
        if self._auto_task:
            self._auto_task.cancel()
        await self._stop()
        self._stop_capture()

    async def _set_volume(self, pct: float) -> None:
        pct = max(0.0, min(100.0, pct))
        self.volume = pct
        self.settings.volume = pct
        for link in list(self._links.values()):
            if link.session and link.state == "playing":
                try:
                    await link.session.set_volume(pct)
                except Exception:
                    _LOGGER.debug("set_volume on %s failed", link.name, exc_info=True)
        self._notify("volume", pct)

    async def _set_metadata(self, title: str, artist: str, album: str) -> None:
        self._metadata = (title, artist, album)
        for link in list(self._links.values()):
            if link.session and link.state == "playing":
                try:
                    await link.session.set_metadata(title, artist, album)
                except Exception:
                    _LOGGER.debug("metadata to %s failed", link.name, exc_info=True)

    # ---- auto mode -----------------------------------------------------------

    async def _set_auto(self, settings: Settings, connect: bool, release_min: int):
        self.settings = settings
        self.auto_connect = connect
        self.auto_release_min = release_min
        if connect:
            self._ensure_capture(settings.source)
        else:
            self._maybe_stop_capture()
        if self._auto_task is None and (connect or release_min):
            self._auto_task = asyncio.create_task(self._auto_loop())

    async def _auto_loop(self) -> None:
        try:
            while self.auto_connect or self.auto_release_min:
                await asyncio.sleep(0.5)
                now = time.monotonic()
                sounding = self._sound_since and now - self._sound_since >= SOUND_HOLD_S
                if self.auto_connect and not self._links and sounding:
                    if self.settings.receivers:
                        self._notify("auto", "connect")
                        await self._play(self.settings)
                elif self._links and self.auto_release_min and self.state == "playing":
                    quiet = now - max(self._last_sound, self._play_started())
                    if quiet >= self.auto_release_min * 60:
                        self._notify("auto", "release")
                        await self._stop()
                        # Do not reconnect on the leftover of the same silence.
                        self._sound_since = 0.0
        finally:
            self._auto_task = None

    def _play_started(self) -> float:
        # Silence is counted from when streaming started at the earliest.
        return self._started_at

    # ---- pairing (Apple TV) --------------------------------------------------

    async def _begin_pairing(self, receiver: str) -> None:
        conf = self._receivers.get(receiver) or await find_device(receiver)
        self._pairing[receiver] = await begin_pairing(conf)

    async def _finish_pairing(self, receiver: str, pin: str) -> None:
        handler = self._pairing.pop(receiver, None)
        if handler is None:
            raise RuntimeError("pairing was not started")
        creds = await finish_pairing(handler, pin)
        if not creds:
            self._notify("error", ("pairing_failed", receiver))
            return
        self.settings.credentials[receiver] = creds
        self._notify("paired", (receiver, creds))

    # ---- delay measurement -----------------------------------------------------

    def calibrate(self, receiver: str, mic: Optional[str], volume: float) -> Future:
        return self._submit(self._calibrate(receiver, mic, volume))

    async def _calibrate(self, receiver: str, mic: Optional[str], volume: float):
        from .calibrate import measure

        await self._stop()
        conf = self._receivers.get(receiver) or await find_device(receiver)
        lines: list[str] = []
        results = await measure(
            conf, self.settings.latency_ms, mic, volume, count=5,
            credentials=self.settings.credentials.get(receiver),
            report=lines.append,
        )
        self._notify("calibration", {"receiver": receiver,
                                     "latency_ms": self.settings.latency_ms,
                                     "results": results})
