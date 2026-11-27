"""Stream Windows system audio to an AirPlay receiver."""

from __future__ import annotations

import argparse
import array
import asyncio
import logging
import statistics
import sys
import threading
import time

from . import __version__
from .capture import LoopbackCapture, list_output_devices
from .source import LiveSource
from .streamer import (
    DEFAULT_LATENCY_MS,
    RaopSession,
    discover,
    find_device,
    set_receiver_latency,
)

SAMPLE_RATE = 44100


def _print(msg: str = "") -> None:
    print(msg, flush=True)


async def cmd_list(args) -> int:
    confs = await discover(args.timeout, hosts=[args.host] if args.host else None)
    if not confs:
        _print("No AirPlay receivers found.")
        _print("Tip: try `list --host <ip>` to ask one address directly.")
        return 1
    for c in confs:
        raop = next(s for s in c.services if s.protocol.name == "RAOP")
        model = c.device_info.model_str if c.device_info else "?"
        _print(f"{c.name:<28} {str(c.address):<16} port {raop.port:<6} {model}")
    return 0


def cmd_sources(_args) -> int:
    for name in list_output_devices():
        _print(name)
    return 0


async def _keyboard(session: RaopSession, source: LiveSource, step: float) -> None:
    """+/- change volume, q quits. Works in a Windows console."""
    try:
        import msvcrt
    except ImportError:
        return
    while True:
        await asyncio.sleep(0.05)
        while msvcrt.kbhit():
            ch = msvcrt.getwch()
            if ch in "+=":
                await session.set_volume(session.volume + step)
                _print(f"volume {session.volume:.0f}%")
            elif ch in "-_":
                await session.set_volume(session.volume - step)
                _print(f"volume {session.volume:.0f}%")
            elif ch.lower() == "q":
                source.close_stream()
                return


async def _stats(source: LiveSource, capture: LoopbackCapture, args) -> None:
    # One capture period is the most a sample waits inside miniaudio.
    capture_ms = capture.period_ms
    while True:
        await asyncio.sleep(args.stats_interval)
        lv = source.stats.level_samples[-200:]
        buf_ms = statistics.mean(lv) / SAMPLE_RATE * 1000 if lv else 0.0
        local = capture_ms + buf_ms
        _print(
            f"buffer {buf_ms:5.1f} ms | silence packets {source.stats.underruns} | "
            f"dropped {source.stats.dropped_frames / SAMPLE_RATE * 1000:.0f} ms | "
            f"latency ~ {local:.0f} ms PC + {args.latency} ms receiver buffer"
        )


async def cmd_play(args) -> int:
    set_receiver_latency(args.latency, SAMPLE_RATE)
    conf = await find_device(args.target, args.timeout)
    source = LiveSource(SAMPLE_RATE, 2, target_ms=args.buffer, max_ms=args.buffer * 4)
    capture = LoopbackCapture(source.write, device=args.source, sample_rate=SAMPLE_RATE)
    session = RaopSession(conf)
    _print(f"Receiver : {conf.name} ({conf.address})")
    await session.connect()
    capture.start()
    _print(f"Capturing: {capture.device_label}")
    _print("Keys     : + / - volume, q quit")
    tasks = []
    try:
        if args.volume is not None:
            await session.set_volume(args.volume)
        tasks = [
            asyncio.create_task(_keyboard(session, source, args.step)),
            asyncio.create_task(_stats(source, capture, args)),
        ]
        if args.duration:
            loop = asyncio.get_running_loop()
            loop.call_later(args.duration, source.close_stream)
        await session.stream(source)
    finally:
        for t in tasks:
            t.cancel()
        capture.stop()
        session.close()
    return 0


class _MicRecorder:
    """Records a microphone with a timestamp per sample block."""

    def __init__(self, name):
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

        g = gen()
        next(g)
        self.dev.start(g)

    def first_peak_after(self, t0: float, threshold: int):
        """Time of the first sample louder than threshold after t0, or None."""
        with self.lock:
            blocks = list(self.blocks)
        for t_end, data in blocks:
            n = len(data)
            t_start = t_end - n / SAMPLE_RATE
            if t_end < t0:
                continue
            for i, v in enumerate(data):
                ts = t_start + i / SAMPLE_RATE
                if ts >= t0 and abs(v) >= threshold:
                    return ts
        return None

    def noise_floor(self) -> int:
        with self.lock:
            tail = [abs(v) for _, d in self.blocks[-40:] for v in d]
        return int(statistics.median(tail)) if tail else 0

    def close(self):
        self.dev.close()


async def cmd_latency_test(args) -> int:
    """Acoustic end-to-end test: send clicks, listen for them with a microphone.

    The microphone must hear the receiver. PC capture is bypassed, so this
    measures network + receiver; add the PC part printed by `play`.
    """
    set_receiver_latency(args.latency, SAMPLE_RATE)
    conf = await find_device(args.target, args.timeout)
    source = LiveSource(SAMPLE_RATE, 2, target_ms=0, max_ms=10_000)
    session = RaopSession(conf)
    await session.connect()
    mic = _MicRecorder(args.mic)
    _print(f"Receiver: {conf.name}  Microphone: {mic.label}")
    click = array.array("h", [20000] * 400 + [0] * 1000)  # ~4.5 ms pulse, stereo
    results = []

    async def driver():
        await asyncio.sleep(3.0)  # let the stream and the mic settle
        for _ in range(args.count):
            floor = mic.noise_floor()
            threshold = max(args.threshold, floor * 8)
            t_send = time.perf_counter()
            source.write(click.tobytes())
            await asyncio.sleep(args.latency / 1000 + 1.0)
            ts = mic.first_peak_after(t_send, threshold)
            if ts is None:
                _print("click not detected (mic too far, or volume too low?)")
            else:
                delay = (ts - t_send) * 1000
                results.append(delay)
                _print(f"click heard after {delay:.0f} ms")
            await asyncio.sleep(0.3)
        source.close_stream()

    try:
        await session.set_volume(args.volume)
        await asyncio.gather(session.stream(source), driver())
    finally:
        mic.close()
        session.close()
    if results:
        _print(f"median {statistics.median(results):.0f} ms over {len(results)} clicks")
    return 0


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="ondina", description=__doc__)
    p.add_argument("--version", action="version", version=__version__)
    p.add_argument("-v", "--verbose", action="store_true")
    p.add_argument("--timeout", type=float, default=4.0, help="discovery seconds")
    sub = p.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("list", help="find AirPlay receivers")
    s.add_argument("--host", help="ask one IP directly instead of multicast")

    sub.add_parser("sources", help="list output devices that can be captured")
    g = sub.add_parser("gui", help="open the window and the tray icon")
    g.add_argument("--hidden", action="store_true", help="start in the tray only")

    helps = {
        "play": "stream system audio to a receiver",
        "latency-test": "measure end-to-end delay with a microphone",
    }
    for name, text in helps.items():
        s = sub.add_parser(name, help=text)
        s.add_argument("target", help="receiver name (or part of it) or IP")
        s.add_argument(
            "--latency",
            type=int,
            default=DEFAULT_LATENCY_MS,
            help=f"receiver buffer in ms (default {DEFAULT_LATENCY_MS})",
        )
    play = sub.choices["play"]
    play.add_argument("--volume", type=float, help="start volume 0-100")
    play.add_argument("--step", type=float, default=5.0, help="volume key step")
    play.add_argument("--source", help="output device to capture (default: current)")
    play.add_argument("--buffer", type=float, default=20.0, help="PC buffer in ms")
    play.add_argument("--stats-interval", type=float, default=5.0)
    play.add_argument("--duration", type=float, help="stop after N seconds")
    lt = sub.choices["latency-test"]
    lt.add_argument("--mic", help="microphone name (default: system default)")
    lt.add_argument("--count", type=int, default=5)
    lt.add_argument("--volume", type=float, default=30.0)
    lt.add_argument("--threshold", type=int, default=1500)

    args = p.parse_args(argv)
    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.WARNING,
        format="%(asctime)s %(name)s %(levelname)s %(message)s",
    )
    try:
        if args.cmd == "sources":
            code = cmd_sources(args)
        elif args.cmd == "gui":
            from .gui import main as gui_main

            code = gui_main(["--hidden"] if args.hidden else [])
        else:
            fn = {"list": cmd_list, "play": cmd_play, "latency-test": cmd_latency_test}
            code = asyncio.run(fn[args.cmd](args))
    except KeyboardInterrupt:
        code = 0
    except (LookupError, RuntimeError) as ex:
        _print(f"error: {ex}")
        code = 2
    return code


if __name__ == "__main__":
    sys.exit(main())
