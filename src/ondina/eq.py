"""Three-band equaliser: bass, middle and treble, applied to the PC audio.

AirPlay speakers have no equaliser of their own, so Ondina shapes the sound
before it is sent. The filter is a linear-phase FIR (no phase distortion, a
fixed delay of about 3 ms). Bands:

    bass    below 250 Hz
    middle  250 Hz to 4 kHz
    treble  above 4 kHz

With all three at 0 dB the filter is bypassed and the audio is unchanged.
"""

from __future__ import annotations

import numpy as np

SAMPLE_RATE = 44100
TAPS = 255  # filter length (odd): delay (TAPS-1)/2 = 127 samples = 2.9 ms
BASS_HZ = 250.0
TREBLE_HZ = 4000.0
LIMIT_DB = 12.0


def _lowpass(cutoff_hz: float) -> np.ndarray:
    """Windowed-sinc low-pass impulse response (Hamming window)."""
    m = (TAPS - 1) / 2
    n = np.arange(TAPS) - m
    fc = cutoff_hz / SAMPLE_RATE
    h = 2 * fc * np.sinc(2 * fc * n)
    return h * np.hamming(TAPS)


def _taps(bass_db: float, mid_db: float, treble_db: float) -> np.ndarray:
    """Impulse response for the requested band gains."""
    delta = np.zeros(TAPS)
    delta[(TAPS - 1) // 2] = 1.0
    low = _lowpass(BASS_HZ)
    high = delta - _lowpass(TREBLE_HZ)
    mid = delta - low - high
    gain = lambda db: 10 ** (db / 20) - 1  # noqa: E731 - tiny helper
    return delta + gain(bass_db) * low + gain(mid_db) * mid + gain(treble_db) * high


class Equalizer:
    """Stateful filter for interleaved stereo int16 PCM, fed block by block."""

    def __init__(self) -> None:
        self.gains = (0.0, 0.0, 0.0)
        self._taps: np.ndarray | None = None  # None = bypass
        self._tail = np.zeros((2, TAPS - 1))  # last samples of each channel

    def set(self, bass_db: float, mid_db: float, treble_db: float) -> None:
        """Change the gains (safe to call from another thread: one reference swap)."""
        gains = tuple(max(-LIMIT_DB, min(LIMIT_DB, float(g)))
                      for g in (bass_db, mid_db, treble_db))
        taps = None if all(abs(g) < 0.01 for g in gains) else _taps(*gains)
        self.gains = gains
        self._tail = np.zeros((2, TAPS - 1))  # no leftovers from the old curve
        self._taps = taps

    @property
    def active(self) -> bool:
        return self._taps is not None

    def process(self, pcm: bytes) -> bytes:
        """Filter one block of interleaved stereo int16 (little-endian) samples."""
        taps = self._taps
        if taps is None:
            return pcm
        x = np.frombuffer(pcm, dtype="<i2").reshape(-1, 2).astype(np.float64).T
        out = np.empty_like(x)
        for ch in range(2):
            ext = np.concatenate((self._tail[ch], x[ch]))
            out[ch] = np.convolve(ext, taps, mode="valid")
            self._tail[ch] = ext[-(TAPS - 1):]
        out = np.clip(np.round(out), -32768, 32767).astype("<i2")
        return out.T.copy().tobytes()
