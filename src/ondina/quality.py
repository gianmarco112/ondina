"""Link quality: turn network measurements into bars and a suggested delay.

The receiver buffer ("delay") is what saves a stream on a weak network: when a
packet is lost the speaker asks for it again, and the resent copy must arrive
before its turn to play. So the delay must cover a few round trips plus some
margin, and more loss means more round trips in a row.

The thresholds below are rules of thumb for a home LAN, not standards.
"""

from __future__ import annotations

import math
import statistics
import threading
import time
from collections import deque
from dataclasses import asdict, dataclass
from typing import Optional

LATENCIES = [250, 500, 1000, 1500]

# (good, fair, weak) limits; above the last one is "bad".
LOSS_LIMITS = (0.2, 1.0, 5.0)  # % of packets the speaker had to ask for again
RTT_LIMITS = (30.0, 80.0, 200.0)  # median response time, ms
JITTER_LIMITS = (60.0, 150.0, 300.0)  # 90th percentile minus median, ms
# Wi-Fi devices in power-save mode answer pings with spikes of 30-50 ms now and
# then; a 250 ms buffer absorbs that easily, so it still counts as good.


@dataclass
class Quality:
    bars: int  # 3 good, 2 fair, 1 weak, 0 bad, -1 unknown
    loss_pct: Optional[float]
    rtt_ms: Optional[float]
    rtt_max_ms: Optional[float]  # 90th percentile, not the single worst
    suggested_ms: int
    reason: str  # "loss" | "rtt" | "jitter" | "ok" | "unknown"

    def as_dict(self) -> dict:
        return asdict(self)


def _grade(value: Optional[float], limits) -> int:
    if value is None:
        return 3
    if value <= limits[0]:
        return 3
    if value <= limits[1]:
        return 2
    if value <= limits[2]:
        return 1
    return 0


def suggest_latency(loss_pct: Optional[float], rtt_max_ms: Optional[float]) -> int:
    """Smallest delay that leaves room for the resends this link needs."""
    need = 250.0
    if rtt_max_ms is not None:
        need = max(need, 3 * rtt_max_ms + 100)
    if loss_pct is not None:
        if loss_pct >= 10:
            need = max(need, 1500)
        elif loss_pct >= 3:
            need = max(need, 1000)
        elif loss_pct >= 0.5:
            need = max(need, 500)
    for ms in LATENCIES:
        if ms >= need:
            return ms
    return LATENCIES[-1]


def percentile(values: list[float], pct: float) -> float:
    """Nearest-rank percentile: one stray spike in 20 samples does not count."""
    ordered = sorted(values)
    rank = max(1, math.ceil(pct / 100 * len(ordered)))
    return ordered[rank - 1]


def assess(loss_pct: Optional[float], rtts_ms: list[float]) -> Quality:
    """Grade a link from its loss and response times."""
    if loss_pct is None and not rtts_ms:
        return Quality(-1, None, None, None, LATENCIES[0], "unknown")
    rtt = statistics.median(rtts_ms) if rtts_ms else None
    rtt_max = percentile(rtts_ms, 90) if rtts_ms else None
    jitter = (rtt_max - rtt) if rtts_ms else None
    grades = {
        "loss": _grade(loss_pct, LOSS_LIMITS),
        "rtt": _grade(rtt, RTT_LIMITS),
        "jitter": _grade(jitter, JITTER_LIMITS),
    }
    worst = min(grades, key=grades.get)
    bars = grades[worst]
    return Quality(
        bars=bars,
        loss_pct=loss_pct,
        rtt_ms=rtt,
        rtt_max_ms=rtt_max,
        suggested_ms=suggest_latency(loss_pct, rtt_max),
        reason="ok" if bars == 3 else worst,
    )


class LinkMonitor:
    """Rolling counters for one speaker, fed from pyatv hooks (any thread)."""

    WINDOW_S = 20.0

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._lost: deque = deque()  # (time, packets asked again)
        self._rtts: deque = deque()  # (time, ms)

    def add_lost(self, packets: int) -> None:
        with self._lock:
            self._lost.append((time.monotonic(), packets))

    def add_rtt(self, ms: float) -> None:
        with self._lock:
            self._rtts.append((time.monotonic(), ms))

    def _trim(self, now: float) -> None:
        for q in (self._lost, self._rtts):
            while q and now - q[0][0] > self.WINDOW_S:
                q.popleft()

    def snapshot(self, packets_sent: int) -> Quality:
        """Quality over the last WINDOW_S seconds; packets_sent covers the same span."""
        with self._lock:
            now = time.monotonic()
            self._trim(now)
            lost = sum(n for _, n in self._lost)
            rtts = [ms for _, ms in self._rtts]
        loss = 100.0 * lost / packets_sent if packets_sent > 0 else None
        return assess(loss, rtts)


_monitors: dict[str, LinkMonitor] = {}
_monitors_lock = threading.Lock()


def monitor(address: str) -> LinkMonitor:
    with _monitors_lock:
        mon = _monitors.get(address)
        if mon is None:
            mon = _monitors[address] = LinkMonitor()
        return mon


def forget(address: str) -> None:
    with _monitors_lock:
        _monitors.pop(address, None)
