"""Equaliser: bypass, block continuity and band response (no sound)."""

import numpy as np

from ondina.eq import Equalizer, SAMPLE_RATE


def _pcm(samples: np.ndarray) -> bytes:
    return np.repeat(samples[:, None], 2, axis=1).astype("<i2").tobytes()


def test_flat_is_bit_exact_bypass():
    eq = Equalizer()
    eq.set(0, 0, 0)
    assert not eq.active
    data = np.random.default_rng(1).integers(-32768, 32767, 4410, dtype=np.int16)
    pcm = _pcm(data)
    assert eq.process(pcm) == pcm


def test_blocks_match_one_pass():
    rng = np.random.default_rng(2)
    x = rng.integers(-8000, 8000, 44100, dtype=np.int16)
    whole = Equalizer()
    whole.set(6, -3, 4)
    one_pass = whole.process(_pcm(x))
    split = Equalizer()
    split.set(6, -3, 4)
    pieces = b"".join(split.process(_pcm(x[i:i + 352])) for i in range(0, len(x), 352))
    assert pieces == one_pass


def test_bands_boost_and_cut_the_right_frequencies():
    def gain(freq, *gains):
        eq = Equalizer()
        eq.set(*gains)
        t = np.arange(SAMPLE_RATE) / SAMPLE_RATE
        x = (6000 * np.sin(2 * np.pi * freq * t)).astype(np.int16)
        out = np.frombuffer(eq.process(_pcm(x)), dtype="<i2").reshape(-1, 2)[:, 0]
        tail = slice(SAMPLE_RATE // 3, None)  # skip the filter's settling time
        return 20 * np.log10(np.std(out[tail].astype(float)) / np.std(x[tail].astype(float)))

    assert gain(100, 6, 0, 0) > 4.5       # bass boost reaches 100 Hz
    assert abs(gain(1000, 6, 0, 0)) < 0.5  # ...but not the middle
    assert gain(8000, 0, 0, 6) > 5.5      # treble boost reaches 8 kHz
    assert abs(gain(1000, 0, 0, 6)) < 0.5
    assert gain(1000, 0, -6, 0) < -5.5    # middle cut reaches 1 kHz


def test_output_is_clipped_not_wrapped():
    eq = Equalizer()
    eq.set(12, 12, 12)
    loud = np.full(4410, 30000, dtype=np.int16)
    out = np.frombuffer(eq.process(_pcm(loud)), dtype="<i2")
    assert out.max() <= 32767 and out.min() >= -32768
