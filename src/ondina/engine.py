"""Streaming engine that runs on its own asyncio thread.

The GUI (or any other front end) calls the thread-safe methods below and gets
events back through the `notify` callback, which is called on the engine
thread: the front end must hand them over to its own thread.

Once play() is called the engine keeps the stream going: if the speaker can't
be found, or the connection fails or drops, it retries with growing pauses
until stop() is called. The one exception is when the speaker itself closes
the session while it is reachable, which means another sender (an iPhone,
another PC) took it over: fighting for it would be rude, so Ondina stops.
"""

from __future__ import annotations

import asyncio
import logging
import threading
from concurrent.futures import Future
from dataclasses import dataclass
from typing import Callable, Optional

from .capture import LoopbackCapture, list_output_devices
from .source import LiveSource
from .streamer import (
    RaopSession,
    discover,
    find_device,
    receiver_connected,
    set_receiver_latency,
)

_LOGGER = logging.getLogger(__name__)

SAMPLE_RATE = 44100
RETRY_DELAYS = [2, 5, 10, 20, 30]  # seconds; the last one repeats

# Events sent to notify(event, data):
#   "receivers"  data = list of (name, address, model)
#   "state"      data = {"state": "idle"|"connecting"|"playing"|"waiting",
#                        "receiver": name, "retry_in": seconds (waiting only)}
#   "volume"     data = float 0-100
#   "stats"      data = {"pc_ms": float, "receiver_ms": int}
#   "error"      data = message (str); "receiver_closed" is a known code
Notify = Callable[[str, object], None]


@dataclass
class PlayRequest:
    receiver: str
    latency_ms: int
    volume: float
    source: Optional[str]


class Engine:
    def __init__(self, notify: Notify) -> None:
        self._notify = notify
        self._loop = asyncio.new_event_loop()
        self._thread = threading.Thread(
            target=self._loop.run_forever, name="ondina-engine", daemon=True
        )
        self._thread.start()
        self._receivers: dict = {}  # name -> pyatv config
        self._want: Optional[PlayRequest] = None
        self._supervisor: Optional[asyncio.Task] = None
        self._session: Optional[RaopSession] = None
        self._source: Optional[LiveSource] = None
        self.state = "idle"
        self.receiver_name: Optional[str] = None
        self.volume = 10.0

    # ---- thread-safe API ------------------------------------------------

    def refresh(self) -> Future:
        return self._submit(self._refresh())

    def play(
        self, receiver: str, latency_ms: int, volume: float, source: Optional[str]
    ) -> Future:
        req = PlayRequest(receiver, latency_ms, volume, source)
        return self._submit(self._play(req))

    def stop(self) -> Future:
        return self._submit(self._stop())

    def set_volume(self, pct: float) -> Future:
        return self._submit(self._set_volume(pct))

    def shutdown(self) -> None:
        try:
            self._submit(self._stop()).result(timeout=5)
        except Exception:  # best effort on exit
            pass
        self._loop.call_soon_threadsafe(self._loop.stop)

    @staticmethod
    def output_devices() -> list[str]:
        return list_output_devices()

    @property
    def active(self) -> bool:
        """True from play() until stop(), including while reconnecting."""
        return self._want is not None

    # ---- engine thread ----------------------------------------------------

    def _submit(self, coro) -> Future:
        fut = asyncio.run_coroutine_threadsafe(coro, self._loop)
        fut.add_done_callback(self._report_failure)
        return fut

    def _report_failure(self, fut: Future) -> None:
        if not fut.cancelled() and fut.exception():
            ex = fut.exception()
            _LOGGER.debug("Engine call failed", exc_info=ex)
            self._notify("error", str(ex) or type(ex).__name__)

    def _set_state(self, state: str, **extra) -> None:
        self.state = state
        self._notify("state", {"state": state, "receiver": self.receiver_name, **extra})

    async def _refresh(self) -> None:
        confs = await discover(4.0)
        self._receivers = {c.name: c for c in confs}
        rows = []
        for c in confs:
            model = c.device_info.model_str if c.device_info else ""
            rows.append((c.name, str(c.address), model))
        self._notify("receivers", rows)

    async def _play(self, req: PlayRequest) -> None:
        await self._stop()
        self._want = req
        self.receiver_name = req.receiver
        self.volume = req.volume
        self._supervisor = asyncio.create_task(self._supervise())

    async def _supervise(self) -> None:
        attempt = 0
        try:
            while self._want is not None:
                req = self._want
                self._set_state("connecting")
                try:
                    session, capture, src = await self._open(req)
                except asyncio.CancelledError:
                    raise
                except Exception as ex:
                    _LOGGER.debug("Connect failed", exc_info=True)
                    self._notify("error", str(ex) or type(ex).__name__)
                    attempt = await self._wait_retry(attempt)
                    continue
                attempt = 0
                reason = await self._run(session, capture, src)
                if self._want is None:
                    break
                if reason == "receiver_closed" and await self._still_reachable(req):
                    # Reachable but it closed on us: someone else is using it.
                    self._notify("error", reason)
                    self._want = None
                    break
                if reason == "receiver_closed":
                    reason = "receiver_lost"  # rebooting or off the network
                if reason:
                    self._notify("error", reason)
                attempt = await self._wait_retry(attempt)
        finally:
            self._supervisor = None
            self._set_state("idle")

    async def _still_reachable(self, req: PlayRequest) -> bool:
        conf = self._receivers.get(req.receiver)
        if conf is None:
            return False
        await asyncio.sleep(2)
        try:
            found = await discover(3.0, hosts=[str(conf.address)])
        except Exception:
            return False
        return bool(found)

    async def _wait_retry(self, attempt: int) -> int:
        delay = RETRY_DELAYS[min(attempt, len(RETRY_DELAYS) - 1)]
        self._set_state("waiting", retry_in=delay)
        await asyncio.sleep(delay)
        # Rescan before retrying: the speaker may have a new address.
        try:
            await self._refresh()
        except Exception:
            pass
        return attempt + 1

    async def _open(self, req: PlayRequest):
        conf = self._receivers.get(req.receiver) or await find_device(req.receiver)
        set_receiver_latency(req.latency_ms, SAMPLE_RATE)
        src = LiveSource(SAMPLE_RATE, 2, target_ms=20, max_ms=80)
        session = RaopSession(conf)
        try:
            await session.connect()
            capture = LoopbackCapture(src.write, device=req.source)
            capture.start()
        except BaseException:
            session.close()
            raise
        try:
            await session.set_volume(self.volume)
        except BaseException:
            capture.stop()
            session.close()
            raise
        return session, capture, src

    async def _run(self, session, capture, src) -> Optional[str]:
        """Stream until stopped or the connection ends; return why it ended."""
        self._session, self._source = session, src
        self._notify("volume", self.volume)
        self._set_state("playing")
        watchdog = asyncio.create_task(self._watch(src))
        reason = None
        try:
            await session.stream(src)
        except asyncio.CancelledError:
            raise
        except Exception as ex:
            reason = None if receiver_connected() else "receiver_closed"
            reason = reason or str(ex) or type(ex).__name__
        finally:
            if watchdog.done() and not watchdog.cancelled() and watchdog.result():
                reason = watchdog.result()
            watchdog.cancel()
            capture.stop()
            session.close()
            self._session = self._source = None
        return reason

    async def _watch(self, src: LiveSource) -> Optional[str]:
        while True:
            await asyncio.sleep(1.0)
            if not receiver_connected():
                src.close_stream()
                return "receiver_closed"
            lv = src.stats.level_samples[-200:]
            buf_ms = sum(lv) / len(lv) / SAMPLE_RATE * 1000 if lv else 0.0
            self._notify(
                "stats",
                {"pc_ms": 10 + buf_ms, "receiver_ms": self._want.latency_ms
                 if self._want else 0},
            )

    async def _stop(self) -> None:
        self._want = None
        task = self._supervisor
        if task is None:
            return
        if self._source is not None:
            # Let pyatv finish cleanly (it sends TEARDOWN) instead of cancelling.
            self._source.close_stream()
            try:
                await asyncio.wait_for(asyncio.shield(task), timeout=4)
                return
            except Exception:
                pass
        task.cancel()
        try:
            await task
        except BaseException:
            pass

    async def _set_volume(self, pct: float) -> None:
        pct = max(0.0, min(100.0, pct))
        self.volume = pct
        if self._session and self.state == "playing":
            await self._session.set_volume(pct)
        self._notify("volume", pct)
