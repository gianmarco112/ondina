"""Engine logic with fake speakers and a fake capture: no network, no sound."""

import array
import asyncio
import time
from types import SimpleNamespace

import pytest

from ondina import engine as eng
from ondina.streamer import PairingRequired


class FakeSession:
    instances: list = []
    refuse = set()        # names that ask for a PIN
    unreachable = set()   # names that fail to connect

    def __init__(self, conf, credentials=None):
        self.conf, self.credentials = conf, credentials
        self.address = str(conf.address)
        self.connected = True
        self.volumes, self.metadata = [], []
        FakeSession.instances.append(self)

    async def connect(self):
        if self.conf.name in FakeSession.unreachable:
            raise ConnectionError("no route")

    async def stream(self, src, metadata=None):
        if self.conf.name in FakeSession.refuse and not self.credentials:
            raise PairingRequired("pin needed")
        self.metadata.append((metadata.title, metadata.artist))
        while True:
            frames = await src.readframes(352)
            if not frames:
                return
            if not self.connected:
                raise RuntimeError("not connected to remote")
            await asyncio.sleep(0.008)

    async def set_volume(self, pct):
        self.volumes.append(pct)

    async def set_metadata(self, title, artist, album):
        self.metadata.append((title, artist))

    def close(self):
        pass


class FakeCapture:
    def __init__(self, on_pcm, period_ms=10, **_kw):
        self.on_pcm = on_pcm
        self.period_ms = period_ms

    def start(self):
        pass

    def stop(self):
        pass


LOUD = array.array("h", [3000, -3000] * 441).tobytes()
QUIET = bytes(len(LOUD))


@pytest.fixture
def engine(monkeypatch):
    from ondina import quality

    quality._monitors.clear()  # the real session clears its counters on close
    FakeSession.instances.clear()
    FakeSession.refuse.clear()
    FakeSession.unreachable.clear()
    monkeypatch.setattr(eng, "RaopSession", FakeSession)
    monkeypatch.setattr(eng, "LoopbackCapture", FakeCapture)
    monkeypatch.setattr(eng, "RETRY_DELAYS", [0.2])
    confs = {n: SimpleNamespace(name=n, address=f"10.0.0.{i}", device_info=None)
             for i, n in enumerate(["Bedroom", "Kitchen", "TV"], 1)}

    async def fake_discover(timeout=4.0, hosts=None):
        if hosts:
            return [c for c in confs.values()
                    if str(c.address) in hosts and c.name not in FakeSession.unreachable]
        return list(confs.values())

    monkeypatch.setattr(eng, "discover", fake_discover)
    events = []
    e = eng.Engine(lambda ev, data: events.append((ev, data)))
    e.refresh().result(5)
    e.events = events
    yield e
    e.shutdown()


def wait_for(cond, timeout=8.0):
    end = time.time() + timeout
    while time.time() < end:
        if cond():
            return True
        time.sleep(0.05)
    return False


def feed(e, pcm, seconds):
    for _ in range(int(seconds / 0.01)):
        e._on_pcm(pcm)
        time.sleep(0.01)


def settings(*names):
    return eng.Settings(receivers=list(names), latency_ms=500, volume=7)


def test_multiroom_plays_on_all_and_sets_volume(engine):
    engine.play(settings("Bedroom", "Kitchen")).result(5)
    assert wait_for(lambda: engine.state == "playing"
                    and set(engine.receiver_names) == {"Bedroom", "Kitchen"}
                    and len(engine._feeds) == 2)
    engine.set_volume(12).result(5)
    assert all(12 in s.volumes for s in FakeSession.instances)
    engine.stop().result(5)
    assert wait_for(lambda: engine.state == "idle" and not engine._feeds)


def test_takeover_drops_only_that_speaker(engine, monkeypatch):
    async def reachable(link):
        return True
    monkeypatch.setattr(engine, "_still_reachable", reachable)
    engine.play(settings("Bedroom", "Kitchen")).result(5)
    assert wait_for(lambda: len(engine._feeds) == 2)
    next(s for s in FakeSession.instances if s.conf.name == "Bedroom").connected = False
    assert wait_for(lambda: engine.receiver_names == ["Kitchen"])
    assert ("error", ("receiver_closed", "Bedroom")) in engine.events
    assert engine.state == "playing"


def test_lost_speaker_reconnects(engine, monkeypatch):
    async def unreachable(link):
        return False
    monkeypatch.setattr(engine, "_still_reachable", unreachable)
    engine.play(settings("Bedroom")).result(5)
    assert wait_for(lambda: engine.state == "playing")
    FakeSession.instances[-1].connected = False
    assert wait_for(lambda: ("error", ("receiver_lost", "Bedroom")) in engine.events)
    assert wait_for(lambda: engine.state == "playing" and len(FakeSession.instances) == 2)


def test_unreachable_speaker_keeps_retrying(engine):
    FakeSession.unreachable.add("Kitchen")
    engine.play(settings("Kitchen")).result(5)
    assert wait_for(lambda: sum(1 for ev, d in engine.events
                                if ev == "state" and d["state"] == "waiting") >= 2)
    FakeSession.unreachable.clear()
    assert wait_for(lambda: engine.state == "playing")


def test_auto_connect_on_sound_and_release_after_silence(engine):
    engine.set_auto(settings("Bedroom"), connect=True, release_min=0.02).result(5)
    feed(engine, QUIET, 1.0)
    assert engine.state == "idle"
    feed(engine, LOUD, 1.0)
    assert wait_for(lambda: engine.state == "playing")
    assert ("auto", "connect") in engine.events
    feed(engine, QUIET, 2.5)  # 0.02 min = 1.2 s of silence
    assert wait_for(lambda: engine.state == "idle")
    assert ("auto", "release") in engine.events


def test_track_title_reaches_speakers(engine):
    engine.play(settings("Bedroom", "Kitchen")).result(5)
    assert wait_for(lambda: engine.state == "playing" and len(engine._feeds) == 2)
    time.sleep(0.2)
    engine.set_metadata("Song", "Band", "Album").result(5)
    assert all(("Song", "Band") in s.metadata for s in FakeSession.instances)


def test_pairing_required_is_reported_and_credentials_used(engine):
    FakeSession.refuse.add("TV")
    engine.play(settings("TV")).result(5)
    assert wait_for(lambda: ("pairing", "TV") in engine.events)
    assert wait_for(lambda: engine.state == "idle")
    s = settings("TV")
    s.credentials = {"TV": "creds"}
    engine.play(s).result(5)
    assert wait_for(lambda: engine.state == "playing")
    assert FakeSession.instances[-1].credentials == "creds"


def test_weak_link_reports_bars_and_advises_longer_delay(engine, monkeypatch):
    from ondina import quality

    monkeypatch.setattr(eng, "ADVICE_AFTER_S", 2)
    engine.play(settings("Bedroom")).result(5)
    assert wait_for(lambda: engine.state == "playing")
    mon = quality.monitor("10.0.0.1")
    for _ in range(40):  # the speaker keeps asking for lost packets
        mon.add_lost(3)
        mon.add_rtt(180)
        time.sleep(0.1)
    qualities = [d for ev, d in engine.events if ev == "quality" and d[0] == "Bedroom"]
    assert qualities and qualities[-1][1]["bars"] == 0
    advice = [d for ev, d in engine.events if ev == "advice"]
    assert advice and advice[0][0] == "Bedroom" and advice[0][1] >= 1000


def test_gaming_mode_uses_small_buffers_and_fast_capture(engine):
    s = settings("Bedroom")
    s.gaming, s.latency_ms = True, 100
    engine.play(s).result(5)
    assert wait_for(lambda: engine.state == "playing" and engine._feeds)
    assert engine._capture.period_ms == 5
    src = engine._feeds[0]
    assert src._target >= 352 * 4  # never less than one 8 ms packet
    engine.stop().result(5)
    engine.play(settings("Bedroom")).result(5)  # back to normal mode
    assert wait_for(lambda: engine.state == "playing")
    assert engine._capture.period_ms == 10


def test_gaming_mode_warns_only_on_weak_link(engine, monkeypatch):
    from ondina import quality

    monkeypatch.setattr(eng, "ADVICE_AFTER_S", 2)
    s = settings("Bedroom")
    s.gaming, s.latency_ms = True, 100
    engine.play(s).result(5)
    assert wait_for(lambda: engine.state == "playing")
    mon = quality.monitor("10.0.0.1")
    for _ in range(30):  # healthy link: fast answers, no loss
        mon.add_rtt(5)
        time.sleep(0.1)
    assert not [d for ev, d in engine.events if ev == "advice"]
    for _ in range(40):  # now it degrades
        mon.add_lost(3)
        mon.add_rtt(150)
        time.sleep(0.1)
    assert [d for ev, d in engine.events if ev == "advice"]


def test_gaming_buffer_does_not_run_dry():
    """Capture every 5 ms, pyatv reads 8 ms packets: no silence once primed."""
    import asyncio

    from ondina.source import LiveSource

    target, most = eng.PC_BUFFER_MS[True]

    async def run():
        src = LiveSource(44100, 2, target_ms=target, max_ms=most)
        block = array.array("h", [1000] * 440).tobytes()  # 220 stereo frames = 5 ms
        loop = asyncio.get_running_loop()
        t0 = loop.time()

        async def writer():
            for n in range(1, 600):
                await asyncio.sleep(max(0, t0 + n * 0.005 - loop.time()))
                src.write(block)

        async def reader():
            for n in range(1, 360):
                await asyncio.sleep(max(0, t0 + n * 352 / 44100 - loop.time()))
                await src.readframes(352)

        await asyncio.gather(writer(), reader())
        return src.stats.underruns

    assert asyncio.run(run()) <= 3  # only while first filling up
