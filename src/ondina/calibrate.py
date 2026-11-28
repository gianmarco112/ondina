"""Acoustic delay measurement: send clicks, hear them with a microphone.

The PC capture is bypassed (clicks go straight into the stream), so this
measures network + receiver buffer + speaker output. The microphone must be
close enough to the speaker to hear the clicks clearly.
"""

from __future__ import annotations

import array
import asyncio
import statistics
import threading
import time
from typing import Callable, Optional

from .source import LiveSource
from .streamer import RaopSession, set_receiver_latency

SAMPLE_RATE = 44100


def list_microphones() -> list[str]:
    import miniaudio

    return [d["name"] for d in miniaudio.Devices().get_captures()]


class MicRecorder:
    """Records a microphone with a timestamp per sample block."""

    def __init__(self, name: Optional[str]):
        import miniaudio

        dev_id = None
        if name:
            for d in miniaudio.Devices().get_captures():
                if name.lower() in d["name"].lower():
                    dev_id, name = d["id"], d["name"]
                    break
            else:
                raise LookupError(f"No microphone matching {name!r}")
        self.label = name or "default microphone"
        self.blocks: list[tuple[float, array.array]] = []
        self.lock = threading.Lock()
        self.dev = miniaudio.CaptureDevice(
            nchannels=1, sample_rate=SAMPLE_RATE, buffersize_msec=5, device_id=dev_id
        )

        def gen():
            while True:
                data = yield
                with self.lock:
                    self.blocks.append((time.perf_counter(), data))
                    if len(self.blocks) > 4000:
                        del self.blocks[:2000]

        g = gen()
        next(g)
        self.dev.start(g)

    def first_peak_after(self, t0: float, threshold: int) -> Optional[float]:
        """Time of the first sample louder than threshold after t0, or None."""
        with self.lock:
            blocks = list(self.blocks)
        for t_end, data in blocks:
            if t_end < t0:
                continue
            t_start = t_end - len(data) / SAMPLE_RATE
            for i, v in enumerate(data):
                ts = t_start + i / SAMPLE_RATE
                if ts >= t0 and abs(v) >= threshold:
                    return ts
        return None

    def noise_floor(self) -> int:
        with self.lock:
            tail = [abs(v) for _, d in self.blocks[-40:] for v in d]
        return int(statistics.median(tail)) if tail else 0

    def close(self) -> None:
        self.dev.close()


async def measure(
    conf,
    latency_ms: int,
    mic_name: Optional[str] = None,
    volume: float = 30.0,
    count: int = 5,
    threshold: int = 1500,
    credentials: Optional[str] = None,
    report: Callable[[str], None] = print,
) -> list[float]:
    """Return the delays (ms) of the clicks that were heard."""
    set_receiver_latency(latency_ms, SAMPLE_RATE)
    source = LiveSource(SAMPLE_RATE, 2, target_ms=0, max_ms=10_000)
    session = RaopSession(conf, credentials)
    await session.connect()
    mic = MicRecorder(mic_name)
    report(f"Receiver: {conf.name}  Microphone: {mic.label}")
    click = array.array("h", [20000] * 400 + [0] * 1000)  # ~4.5 ms pulse, stereo
    results: list[float] = []

    async def driver():
        await asyncio.sleep(3.0)  # let the stream and the mic settle
        for _ in range(count):
            limit = max(threshold, mic.noise_floor() * 8)
            t_send = time.perf_counter()
            source.write(click.tobytes())
            await asyncio.sleep(latency_ms / 1000 + 1.0)
            ts = mic.first_peak_after(t_send, limit)
            if ts is None:
                report("click not detected (mic too far, or volume too low?)")
            else:
                results.append((ts - t_send) * 1000)
                report(f"click heard after {results[-1]:.0f} ms")
            await asyncio.sleep(0.3)
        source.close_stream()

    try:
        await session.set_volume(volume)
        await asyncio.gather(session.stream(source), driver())
    finally:
        mic.close()
        session.close()
    return results
