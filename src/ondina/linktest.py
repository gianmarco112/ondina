"""Connection test: how good is the network path to each speaker?

Quick test (silent, does not touch the speaker's playback):
  * 20 pings: loss and response times;
  * 10 TCP connections to the AirPlay port: response time even where ping is
    blocked.

Deep test (also silent): streams 15 seconds of *silence* to the speaker and
counts the packets it asks to have resent, which is what really decides the
delay. It takes over the speaker for those seconds.

Also reports how the PC itself is connected (Ethernet, or Wi-Fi with signal).
"""

from __future__ import annotations

import asyncio
import re
import socket
import subprocess
import time
from typing import Optional

from .quality import Quality, assess, monitor

PING_COUNT = 20
TCP_COUNT = 10
DEEP_SECONDS = 15
_NO_WINDOW = 0x08000000  # CREATE_NO_WINDOW: no console flashes from the tray app


def _run(cmd: list[str], timeout: float) -> str:
    try:
        out = subprocess.run(
            cmd, capture_output=True, timeout=timeout, creationflags=_NO_WINDOW
        )
    except (OSError, subprocess.TimeoutExpired):
        return ""
    # Console tools answer in the OEM code page; the numbers are all we need.
    return out.stdout.decode("cp850", errors="replace")


def parse_ping(text: str, sent: int) -> tuple[Optional[float], list[float]]:
    """(loss %, times in ms) from Windows `ping` output, in any language.

    Every reply line contains "TTL=" and a time written as "=12ms" or "<1ms"
    (time=, durata=, Zeit=, ...).
    """
    times = []
    for line in text.splitlines():
        if "TTL=" not in line.upper():
            continue
        m = re.search(r"[=<]\s*(\d+)\s*ms", line)
        if m:
            times.append(float(m.group(1)))
    if not text.strip():
        return None, []
    return 100.0 * (sent - len(times)) / sent, times


def ping(address: str, count: int = PING_COUNT) -> tuple[Optional[float], list[float]]:
    text = _run(["ping", "-n", str(count), "-w", "1000", address], timeout=count + 10)
    return parse_ping(text, count)


def tcp_times(address: str, port: int, count: int = TCP_COUNT) -> list[float]:
    """Time to open a TCP connection to the speaker (a single round trip)."""
    times = []
    for _ in range(count):
        start = time.perf_counter()
        try:
            with socket.create_connection((address, port), timeout=2):
                times.append((time.perf_counter() - start) * 1000)
        except OSError:
            pass
        time.sleep(0.1)
    return times


def pc_connection() -> dict:
    """How the PC is connected: {"kind": "wifi", "signal": 72, "ssid": ...} or ethernet."""
    text = _run(["netsh", "wlan", "show", "interfaces"], timeout=10)
    state = re.search(r"^\s*(?:State|Stato)\s*:\s*(\S+)", text, re.M | re.I)
    signal = re.search(r"^\s*(?:Signal|Segnale)\s*:\s*(\d+)\s*%", text, re.M | re.I)
    ssid = re.search(r"^\s*SSID\s*:\s*(.+)$", text, re.M)
    connected = state and state.group(1).lower() in ("connected", "connesso", "connessa")
    if connected and signal:
        return {"kind": "wifi", "signal": int(signal.group(1)),
                "ssid": ssid.group(1).strip() if ssid else ""}
    return {"kind": "ethernet"}


def quick_test(address: str, port: int) -> dict:
    """Blocking: run in a thread."""
    loss, ping_ms = ping(address)
    tcp_ms = tcp_times(address, port)
    # Ping times are the network alone; TCP times also include how quickly the
    # speaker accepts a connection, so use them only when ping is blocked.
    rtts = ping_ms or tcp_ms
    if loss is None and tcp_ms:
        loss = 100.0 * (TCP_COUNT - len(tcp_ms)) / TCP_COUNT
    q = assess(loss, rtts)
    return {"quality": q.as_dict(), "ping_ms": ping_ms, "tcp_ms": tcp_ms,
            "ping_loss": loss}


async def deep_test(conf, credentials: Optional[str] = None) -> Quality:
    """Stream silence for DEEP_SECONDS and grade the link from real traffic."""
    from .source import LiveSource
    from .streamer import RaopSession

    session = RaopSession(conf, credentials)
    src = LiveSource(44100, 2, target_ms=0, max_ms=1000)  # never fed: silence
    mon = monitor(str(conf.address))
    await session.connect()
    started = time.monotonic()

    async def stopper():
        await asyncio.sleep(DEEP_SECONDS)
        src.close_stream()

    try:
        await asyncio.gather(session.stream(src), stopper())
    finally:
        session.close()
    seconds = time.monotonic() - started
    packets = int(seconds * 44100 / 352)
    return mon.snapshot(packets)
