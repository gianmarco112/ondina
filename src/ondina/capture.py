"""System audio capture through WASAPI loopback, using miniaudio.

miniaudio (already a dependency of pyatv) opens the output device in loopback
mode and converts whatever the Windows mixer runs at (often 48 kHz float) to
the 44.1 kHz 16-bit stereo that AirPlay receivers expect.
"""

from __future__ import annotations

from typing import Callable, Optional

import miniaudio
from miniaudio import ffi, lib


def list_output_devices() -> list[str]:
    """Names of the output devices that can be captured."""
    return [d["name"] for d in miniaudio.Devices().get_playbacks()]


def _find_output(name: Optional[str]):
    """Return the miniaudio device id for an output device name (or None)."""
    if name is None:
        return None, "default output device"
    wanted = name.lower()
    for dev in miniaudio.Devices().get_playbacks():
        if wanted in dev["name"].lower():
            return dev["id"], dev["name"]
    raise RuntimeError(f"No output device matching {name!r}")


class _LoopbackDevice(miniaudio.CaptureDevice):
    """miniaudio.CaptureDevice opened as ma_device_type_loopback.

    pyminiaudio only exposes plain capture, so this repeats its constructor with
    the loopback device type. Loopback is a WASAPI-only feature.
    """

    def __init__(
        self, sample_rate, nchannels, period_ms, device_id, process_id=0, exclude=False
    ) -> None:
        miniaudio.AbstractDevice.__init__(self)
        self.format = miniaudio.SampleFormat.SIGNED16
        self.sample_width = 2
        self.nchannels = nchannels
        self.sample_rate = sample_rate
        self.buffersize_msec = period_ms
        self._ffi_handle = ffi.new_handle(self)
        cfg = self._devconfig = lib.ma_device_config_init(lib.ma_device_type_loopback)
        cfg.sampleRate = sample_rate
        cfg.capture.channels = nchannels
        cfg.capture.format = self.format.value
        cfg.capture.pDeviceID = device_id or ffi.NULL
        if process_id:
            # Process loopback (Windows 10 2004+): only this app and its child
            # processes, or everything except it when exclude is set.
            cfg.wasapi.loopbackProcessID = process_id
            cfg.wasapi.loopbackProcessExclude = 1 if exclude else 0
        cfg.periodSizeInMilliseconds = period_ms
        cfg.pUserData = self._ffi_handle
        cfg.dataCallback = lib._internal_data_callback
        cfg.stopCallback = lib._internal_stop_callback
        self.callback_generator = None
        self._context = self._make_context(
            [miniaudio.Backend.WASAPI], miniaudio.ThreadPriority.HIGHEST, "ondina"
        )
        result = lib.ma_device_init(self._context, ffi.addressof(cfg), self._device)
        if result != lib.MA_SUCCESS:
            raise miniaudio.MiniaudioError("failed to open loopback device", result)
        self.backend = ffi.string(
            lib.ma_get_backend_name(self._device.pContext.backend)
        ).decode()


class LoopbackCapture:
    """Captures what an output device plays; hands int16 LE PCM to a callback.

    The callback runs on miniaudio's audio thread, so it must be quick.
    """

    def __init__(
        self,
        on_pcm: Callable[[bytes], None],
        device: Optional[str] = None,
        sample_rate: int = 44100,
        channels: int = 2,
        period_ms: int = 10,
        process_id: int = 0,
    ) -> None:
        self._on_pcm = on_pcm
        self._device_name = device
        self.process_id = process_id
        self.sample_rate = sample_rate
        self.channels = channels
        self.period_ms = period_ms
        self.device_label = ""
        self.error: Optional[BaseException] = None
        self._dev: Optional[_LoopbackDevice] = None

    def start(self) -> None:
        if self.process_id:
            # Process loopback works on the default device only.
            device_id, self.device_label = None, f"process {self.process_id}"
        else:
            device_id, self.device_label = _find_output(self._device_name)
        self._dev = _LoopbackDevice(
            self.sample_rate, self.channels, self.period_ms, device_id,
            process_id=self.process_id,
        )
        gen = self._consumer()
        next(gen)
        self._dev.start(gen)

    def _consumer(self):
        on_pcm = self._on_pcm
        while True:
            data = yield
            if data:
                on_pcm(data.tobytes())

    def stop(self) -> None:
        if self._dev:
            self._dev.close()
            self._dev = None
