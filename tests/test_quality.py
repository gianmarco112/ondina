"""Link-quality grading and ping parsing (pure functions, no network)."""

from ondina.linktest import parse_ping
from ondina.quality import LinkMonitor, assess, suggest_latency

PING_IT = """
Esecuzione di Ping 192.168.32.101 con 32 byte di dati:
Risposta da 192.168.32.101: byte=32 durata=4ms TTL=64
Risposta da 192.168.32.101: byte=32 durata<1ms TTL=64
Richiesta scaduta.
Risposta da 192.168.32.101: byte=32 durata=12ms TTL=64
"""

PING_EN = """
Reply from 10.0.0.5: bytes=32 time=3ms TTL=64
Reply from 10.0.0.5: bytes=32 time=150ms TTL=64
"""


def test_parse_ping_italian_and_english():
    loss, times = parse_ping(PING_IT, 4)
    assert times == [4.0, 1.0, 12.0] and loss == 25.0
    loss, times = parse_ping(PING_EN, 2)
    assert times == [3.0, 150.0] and loss == 0.0
    assert parse_ping("", 4) == (None, [])


def test_good_link_gets_three_bars_and_lowest_delay():
    q = assess(0.0, [3, 4, 5, 8, 27])
    assert q.bars == 3 and q.suggested_ms == 250 and q.reason == "ok"


def test_lossy_link_is_weak_and_needs_more_delay():
    q = assess(4.0, [10, 12, 15])
    assert q.bars == 1 and q.reason == "loss" and q.suggested_ms == 1000


def test_slow_and_jittery_link():
    q = assess(0.0, [40, 45, 400])
    assert q.bars == 0 and q.reason == "jitter"
    assert q.suggested_ms == 1500  # 3 x 400 + 100 = 1300 -> next step


def test_suggest_latency_steps():
    assert suggest_latency(0.0, 20) == 250
    assert suggest_latency(0.6, 20) == 500
    assert suggest_latency(12, 20) == 1500
    assert suggest_latency(None, 600) == 1500


def test_unknown_when_no_data():
    assert assess(None, []).bars == -1


def test_monitor_counts_loss_against_packets_sent():
    mon = LinkMonitor()
    mon.add_lost(5)
    mon.add_rtt(10)
    q = mon.snapshot(packets_sent=1000)
    assert q.loss_pct == 0.5 and q.rtt_ms == 10


def test_one_spike_in_twenty_does_not_downgrade():
    q = assess(0.0, [4.0] * 19 + [57.0])
    assert q.bars == 3 and q.suggested_ms == 250
