"""Stream Windows system audio to an AirPlay receiver."""

from __future__ import annotations

import argparse
import asyncio
import logging
import statistics
import sys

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


async def cmd_latency_test(args) -> int:
    """Acoustic end-to-end test: send clicks, listen for them with a microphone."""
    from .calibrate import measure

    conf = await find_device(args.target, args.timeout)
    results = await measure(
        conf, args.latency, args.mic, args.volume, args.count, args.threshold,
        report=_print,
    )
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
