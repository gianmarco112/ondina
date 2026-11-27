"""Streaming engine that runs on its own asyncio thread.

The GUI (or any other front end) calls the thread-safe methods below and gets
events back through the `notify` callback, which is called on the engine
thread: the front end must hand them over to its own thread.
"""

from __future__ import annotations

import asyncio
import logging
import threading
from concurrent.futures import Future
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

# Events sent to notify(event, data):
#   "receivers"  data = list of (name, address, model)
#   "state"      data = {"state": "idle"|"connecting"|"playing", "receiver": name}
#   "volume"     data = float 0-100
#   "stats"      data = {"pc_ms": float, "receiver_ms": int}
#   "error"      data = message (str)
Notify = Callable[[str, object], None]


class Engine:
    def __init__(self, notify: Notify) -> None:
        self._notify = notify
        self._loop = asyncio.new_event_loop()
        self._thread = threading.Thread(
            target=self._loop.run_forever, name="ondina-engine", daemon=True
        )
        self._thread.start()
        self._receivers: dict = {}  # name -> pyatv config
        self._session: Optional[RaopSession] = None
        self._capture: Optional[LoopbackCapture] = None
        self._source: Optional[LiveSource] = None
        self._task: Optional[asyncio.Task] = None
        self._latency_ms = 500
        self.state = "idle"
        self.receiver_name: Optional[str] = None
        self.volume = 10.0

    # ---- thread-safe API ------------------------------------------------

    def refresh(self) -> Future:
        return self._submit(self._refresh())

    def play(
        self, receiver: str, latency_ms: int, volume: float, source: Optional[str]
    ) -> Future:
        return self._submit(self._play(receiver, latency_ms, volume, source))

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

    def _set_state(self, state: str) -> None:
        self.state = state
        self._notify("state", {"state": state, "receiver": self.receiver_name})

    async def _refresh(self) -> None:
        confs = await discover(4.0)
        self._receivers = {c.name: c for c in confs}
        rows = []
        for c in confs:
            model = c.device_info.model_str if c.device_info else ""
            rows.append((c.name, str(c.address), model))
        self._notify("receivers", rows)

    async def _play(self, receiver, latency_ms, volume, source_name) -> None:
        await self._stop()
        self.receiver_name = receiver
        self._latency_ms = latency_ms
        self._set_state("connecting")
        try:
            conf = self._receivers.get(receiver) or await find_device(receiver)
            set_receiver_latency(latency_ms, SAMPLE_RATE)
            src = LiveSource(SAMPLE_RATE, 2, target_ms=20, max_ms=80)
            session = RaopSession(conf)
            await session.connect()
            capture = LoopbackCapture(src.write, device=source_name)
            capture.start()
            await session.set_volume(volume)
        except BaseException:
            self._set_state("idle")
            raise
        self._session, self._capture, self._source = session, capture, src
        self.volume = volume
        self._notify("volume", volume)
        self._task = asyncio.create_task(self._run(session, capture, src))
        self._set_state("playing")

    async def _run(self, session, capture, src) -> None:
        watchdog = asyncio.create_task(self._watch(src))
        reason = None
        try:
            await session.stream(src)
        except Exception as ex:
            if not receiver_connected():
                reason = "receiver_closed"
            else:
                reason = str(ex) or type(ex).__name__
        finally:
            if watchdog.done() and watchdog.result() == "receiver_closed":
                reason = "receiver_closed"
            watchdog.cancel()
            capture.stop()
            session.close()
            if self._session is session:
                self._session = self._capture = self._source = None
                self._task = None
                self._set_state("idle")
            if reason:
                self._notify("error", reason)

    async def _watch(self, src: LiveSource) -> Optional[str]:
        while True:
            await asyncio.sleep(1.0)
            if not receiver_connected():
                src.close_stream()
                return "receiver_closed"
            lv = src.stats.level_samples[-200:]
            buf_ms = sum(lv) / len(lv) / SAMPLE_RATE * 1000 if lv else 0.0
            self._notify(
                "stats", {"pc_ms": 10 + buf_ms, "receiver_ms": self._latency_ms}
            )

    async def _stop(self) -> None:
        task = self._task
        if task and self._source:
            self._source.close_stream()
            try:
                await asyncio.wait_for(asyncio.shield(task), timeout=4)
            except Exception:
                pass

    async def _set_volume(self, pct: float) -> None:
        pct = max(0.0, min(100.0, pct))
        self.volume = pct
        if self._session and self.state == "playing":
            await self._session.set_volume(pct)
        self._notify("volume", pct)
