"""ALAC framing and speaker format choice (no network)."""

import os

from ondina import alac
from ondina.streamer import pick_format


def test_round_trip_and_header_matches_libraop():
    pcm = os.urandom(352 * 4)
    frame = alac.encode(pcm)
    assert alac.decode(frame) == pcm
    # Same leading bytes as libraop's uncompressed ALAC (stereo, has size, 352).
    assert frame[:3] == bytes([0x20, 0x00, 0x12])
    assert len(frame) == 1416


def test_sonos_lamp_gets_alac():
    info = {"supportedAudioFormatsExtended": {"audioStream": [18, 22]}}
    assert pick_format(info) == "alac"


def test_homepod_keeps_pcm():
    info = {"supportedFormats": {"audioStream": 21235712},
            "supportedAudioFormatsExtended": {"bufferStream": [19, 21]}}
    assert pick_format(info) == "pcm"


def test_unknown_speaker_keeps_pcm():
    assert pick_format({}) == "pcm"
