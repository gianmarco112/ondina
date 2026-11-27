"""A live PCM source that pyatv's RAOP sender can pull frames from.

pyatv paces packets by its own wall clock, while the capture runs on the sound
card's clock. The two never agree exactly, so this buffer keeps its fill level
around a small target: when it runs dry it sends silence, and when it grows past
the limit it drops the oldest audio. Both keep the added latency bounded.
"""

from __future__ import annotations

import array
import sys
import threading
import time
from dataclasses import dataclass, field

from pyatv.interface import MediaMetadata
from pyatv.protocols.raop.audio_source import AudioSource


@dataclass
class BufferStats:
    underruns: int = 0  # packets sent as silence because no audio was ready
    dropped_frames: int = 0  # frames thrown away to keep latency bounded
    sent_frames: int = 0
    level_samples: list = field(default_factory=list)  # buffer fill, in frames


class LiveSource(AudioSource):
    """Jitter buffer between the capture thread and the RAOP send loop."""

    def __init__(
        self,
        sample_rate: int = 44100,
        channels: int = 2,
        target_ms: float = 20.0,
        max_ms: float = 80.0,
        title: str = "PC audio",
    ) -> None:
        self._rate = sample_rate
        self._channels = channels
        self._frame_bytes = channels * 2
        self._target = int(sample_rate * target_ms / 1000) * self._frame_bytes
        self._max = int(sample_rate * max_ms / 1000) * self._frame_bytes
        self._buf = bytearray()
        self._lock = threading.Lock()
        self._primed = False
        self._started = False
        self._closed = False
        self._title = title
        self.stats = BufferStats()
        # Timestamp (perf_counter) of the newest captured block, for latency probes.
        self.last_write = 0.0

    # Called from the capture thread.
    def write(self, pcm: bytes) -> None:
        with self._lock:
            self._buf += pcm
            self.last_write = time.perf_counter()
            if len(self._buf) > self._max:
                excess = len(self._buf) - self._target
                excess -= excess % self._frame_bytes
                del self._buf[:excess]
                if self._started:  # trimming before the first read is expected
                    self.stats.dropped_frames += excess // self._frame_bytes

    def close_stream(self) -> None:
        """Make the next read return end-of-stream so pyatv stops cleanly."""
        self._closed = True

    @property
    def buffered_ms(self) -> float:
        with self._lock:
            return len(self._buf) / self._frame_bytes / self._rate * 1000

    async def readframes(self, nframes: int) -> bytes:
        if self._closed:
            return AudioSource.NO_FRAMES
        need = nframes * self._frame_bytes
        with self._lock:
            if not self._started:
                # Audio captured while the session was being set up is stale:
                # skip it instead of starting the stream already late.
                self._started = True
                stale = len(self._buf) - self._target
                if stale > 0:
                    stale -= stale % self._frame_bytes
                    del self._buf[:stale]
            level = len(self._buf)
            self.stats.level_samples.append(level // self._frame_bytes)
            if len(self.stats.level_samples) > 2000:
                del self.stats.level_samples[:1000]
            # Wait until the target is reached once, so we start with a cushion.
            if not self._primed and level < self._target:
                return b"\x00" * need
            self._primed = True
            if level >= need:
                out = array.array("h", self._buf[:need])
                del self._buf[:need]
                self.stats.sent_frames += nframes
                # Raw PCM on the wire is big-endian (L16); capture is little-endian.
                # pyatv's own sources swap in the same way (_to_audio_samples).
                if sys.byteorder == "little":
                    out.byteswap()
                return out.tobytes()
            # Never return b"" here: pyatv treats that as end of stream.
            self.stats.underruns += 1
            self._primed = False
            return b"\x00" * need

    async def get_metadata(self) -> MediaMetadata:
        return MediaMetadata(title=self._title, artist="Windows", duration=0.0)

    @property
    def sample_rate(self) -> int:
        return self._rate

    @property
    def channels(self) -> int:
        return self._channels

    @property
    def sample_size(self) -> int:
        return 2

    @property
    def duration(self) -> int:
        return 0
