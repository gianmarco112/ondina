"""Apple Lossless (ALAC) frames that carry samples uncompressed.

Some AirPlay 2 speakers (Sonos, for example) accept only ALAC or AAC, not raw
PCM. A real ALAC encoder is not needed: the ALAC bitstream has an "escape"
mode where a frame stores its samples verbatim. This is what libraop and
raop_play send to AirPort Express and Sonos, and it costs about the same
bandwidth as raw PCM.

Bit layout of one stereo frame (most significant bit first):

    3 bits  element type: 1 = CPE (channel pair)
    4 bits  element instance tag: 0
   12 bits  unused: 0
    1 bit   has size: 1 (sample count follows)
    2 bits  uncompressed shift bytes: 0
    1 bit   is not compressed: 1
   32 bits  samples per channel in this frame
   16 bits x 2 x N  samples, left then right, big-endian
    3 bits  end-of-frame tag: 7
   padding to a whole byte
"""

from __future__ import annotations

_HEADER = (1 << 20) | (1 << 3) | 1  # CPE ... hasSize=1, notCompressed=1 (23 bits)
_HEADER_BITS = 23
_END = 0b111


def encode(pcm_be: bytes, channels: int = 2) -> bytes:
    """Wrap big-endian 16-bit interleaved PCM into one uncompressed ALAC frame."""
    if channels != 2:
        raise ValueError("only stereo is supported")
    frames = len(pcm_be) // (2 * channels)
    sample_bits = frames * channels * 16
    value = _HEADER
    value = (value << 32) | frames
    value = (value << sample_bits) | int.from_bytes(pcm_be[: frames * 4], "big")
    value = (value << 3) | _END
    bits = _HEADER_BITS + 32 + sample_bits + 3
    pad = (-bits) % 8
    return (value << pad).to_bytes((bits + pad) // 8, "big")


def decode(frame: bytes) -> bytes:
    """Inverse of encode() (only for uncompressed frames; used by the tests)."""
    total = len(frame) * 8
    value = int.from_bytes(frame, "big")

    def take(offset: int, width: int) -> int:
        return (value >> (total - offset - width)) & ((1 << width) - 1)

    if take(0, 3) != 1 or take(19, 1) != 1 or take(22, 1) != 1:
        raise ValueError("not an uncompressed stereo ALAC frame")
    frames = take(23, 32)
    sample_bits = frames * 2 * 16
    samples = take(55, sample_bits)
    if take(55 + sample_bits, 3) != _END:
        raise ValueError("missing end tag")
    return samples.to_bytes(frames * 4, "big")
