"""Windows integration: speaker mute, volume keys and start with Windows."""

from __future__ import annotations

import ctypes
import logging
import sys
import threading
import warnings
from ctypes import wintypes
from pathlib import Path
from typing import Callable, Optional

_LOGGER = logging.getLogger(__name__)

# --------------------------------------------------------------------------
# Muting the PC's own output while streaming
# --------------------------------------------------------------------------
#
# WASAPI loopback captures the mix before the endpoint volume and mute are
# applied, so the PC speakers can be muted while Ondina keeps capturing.
# Without this you hear everything twice: from the PC at once and from the
# AirPlay speaker a moment later.


def _render_device(name: Optional[str]):
    """pycaw AudioDevice for an output device (None = Windows default)."""
    from pycaw.constants import DEVICE_STATE, EDataFlow
    from pycaw.utils import AudioUtilities

    with warnings.catch_warnings():
        warnings.simplefilter("ignore")  # pycaw warns about unreadable properties
        if name is None:
            return AudioUtilities.GetSpeakers()
        wanted = name.lower()
        for dev in AudioUtilities.GetAllDevices(
            EDataFlow.eRender.value, DEVICE_STATE.ACTIVE.value
        ):
            if dev.FriendlyName and wanted in dev.FriendlyName.lower():
                return dev
    raise LookupError(f"No output device matching {name!r}")


class OutputMute:
    """Mutes one output device and puts it back the way it was.

    Must be used from a single thread (COM objects are not shared).
    """

    def __init__(self) -> None:
        self._endpoint = None
        self._was_muted = False
        self.device_id: Optional[str] = None

    @property
    def active(self) -> bool:
        return self._endpoint is not None

    def mute(self, device_name: Optional[str]) -> None:
        if self._endpoint is not None:
            return
        dev = _render_device(device_name)
        endpoint = dev.EndpointVolume
        self._was_muted = bool(endpoint.GetMute())
        if not self._was_muted:
            endpoint.SetMute(1, None)
        self._endpoint = endpoint
        self.device_id = dev.id

    def restore(self) -> None:
        if self._endpoint is None:
            return
        try:
            if not self._was_muted:
                self._endpoint.SetMute(0, None)
        finally:
            self._endpoint = None
            self.device_id = None


def unmute_device_id(device_id: str) -> None:
    """Unmute a device by id: used after a crash left it muted by Ondina."""
    from pycaw.utils import AudioUtilities

    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        for dev in AudioUtilities.GetAllDevices():
            if dev.id == device_id:
                dev.EndpointVolume.SetMute(0, None)
                return


# --------------------------------------------------------------------------
# Volume keys
# --------------------------------------------------------------------------

WH_KEYBOARD_LL = 13
WM_KEYDOWN, WM_KEYUP, WM_SYSKEYDOWN, WM_SYSKEYUP = 0x100, 0x101, 0x104, 0x105
WM_QUIT = 0x12
VK_VOLUME_MUTE, VK_VOLUME_DOWN, VK_VOLUME_UP = 0xAD, 0xAE, 0xAF
VK_UP, VK_DOWN, VK_M = 0x26, 0x28, 0x4D
VK_CONTROL, VK_MENU = 0x11, 0x12
LLKHF_INJECTED = 0x10

LRESULT = ctypes.c_ssize_t
HOOKPROC = ctypes.WINFUNCTYPE(LRESULT, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM)


class KBDLLHOOKSTRUCT(ctypes.Structure):
    _fields_ = [
        ("vkCode", wintypes.DWORD),
        ("scanCode", wintypes.DWORD),
        ("flags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ctypes.c_size_t),
    ]


class VolumeKeys:
    """Low-level keyboard hook that turns volume keys into speaker volume.

    While `active` is True, the volume up/down/mute keys (and, if enabled,
    Ctrl+Alt+Up/Down/M) are swallowed, so Windows does not change or unmute
    the PC's own output, and `on_key("up"|"down"|"mute")` is called instead.
    The callback runs on the hook thread and must return quickly.
    """

    def __init__(self, on_key: Callable[[str], None]) -> None:
        self._on_key = on_key
        self.active = False
        self.ctrl_alt = False
        self._thread: Optional[threading.Thread] = None
        self._thread_id = 0
        self._proc = HOOKPROC(self._hook)  # keep a reference: ctypes callback
        self._user32 = ctypes.WinDLL("user32", use_last_error=True)
        u = self._user32
        u.SetWindowsHookExW.argtypes = [
            ctypes.c_int, HOOKPROC, wintypes.HINSTANCE, wintypes.DWORD,
        ]
        u.SetWindowsHookExW.restype = wintypes.HHOOK
        u.CallNextHookEx.argtypes = [
            wintypes.HHOOK, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM,
        ]
        u.CallNextHookEx.restype = LRESULT
        u.UnhookWindowsHookEx.argtypes = [wintypes.HHOOK]
        u.GetMessageW.argtypes = [
            ctypes.POINTER(wintypes.MSG), wintypes.HWND, wintypes.UINT, wintypes.UINT,
        ]
        u.PostThreadMessageW.argtypes = [
            wintypes.DWORD, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM,
        ]
        u.GetAsyncKeyState.argtypes = [ctypes.c_int]
        u.GetAsyncKeyState.restype = ctypes.c_short
        self._hhook = None

    def start(self) -> None:
        ready = threading.Event()
        self._thread = threading.Thread(
            target=self._run, args=(ready,), name="volume-keys", daemon=True
        )
        self._thread.start()
        ready.wait(2)

    def stop(self) -> None:
        if self._thread_id:
            self._user32.PostThreadMessageW(self._thread_id, WM_QUIT, 0, 0)
        if self._thread:
            self._thread.join(timeout=2)

    def _run(self, ready: threading.Event) -> None:
        kernel32 = ctypes.WinDLL("kernel32")
        self._thread_id = kernel32.GetCurrentThreadId()
        self._hhook = self._user32.SetWindowsHookExW(WH_KEYBOARD_LL, self._proc, None, 0)
        ready.set()
        if not self._hhook:
            _LOGGER.warning("Could not install keyboard hook: %s", ctypes.get_last_error())
            return
        msg = wintypes.MSG()
        while self._user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            pass
        self._user32.UnhookWindowsHookEx(self._hhook)

    def _down(self, vk: int) -> bool:
        return bool(self._user32.GetAsyncKeyState(vk) & 0x8000)

    def _hook(self, code, wparam, lparam):
        if code == 0 and self.active:
            kb = ctypes.cast(lparam, ctypes.POINTER(KBDLLHOOKSTRUCT)).contents
            action = None
            if kb.vkCode == VK_VOLUME_UP:
                action = "up"
            elif kb.vkCode == VK_VOLUME_DOWN:
                action = "down"
            elif kb.vkCode == VK_VOLUME_MUTE:
                action = "mute"
            elif (
                self.ctrl_alt
                and kb.vkCode in (VK_UP, VK_DOWN, VK_M)
                and self._down(VK_CONTROL)
                and self._down(VK_MENU)
            ):
                action = {VK_UP: "up", VK_DOWN: "down", VK_M: "mute"}[kb.vkCode]
            if action:
                if wparam in (WM_KEYDOWN, WM_SYSKEYDOWN):
                    try:
                        self._on_key(action)
                    except Exception:  # never let an error escape a hook
                        _LOGGER.exception("volume key handler failed")
                return 1  # swallow both key down and key up
        return self._user32.CallNextHookEx(None, code, wparam, lparam)


# --------------------------------------------------------------------------
# Start with Windows
# --------------------------------------------------------------------------

RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
RUN_VALUE = "Ondina"


def autostart_command() -> str:
    """Command line that starts the GUI hidden, using this Python install."""
    exe = Path(sys.executable)
    if getattr(sys, "frozen", False):  # packaged Ondina.exe
        return f'"{exe}" --hidden'
    pythonw = exe.with_name("pythonw.exe")
    if not pythonw.exists():
        pythonw = exe
    return f'"{pythonw}" -m ondina.gui --hidden'


def autostart_enabled(value_name: str = RUN_VALUE) -> bool:
    import winreg

    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as key:
            winreg.QueryValueEx(key, value_name)
            return True
    except OSError:
        return False


def set_autostart(enabled: bool, value_name: str = RUN_VALUE) -> None:
    import winreg

    with winreg.OpenKey(
        winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE
    ) as key:
        if enabled:
            winreg.SetValueEx(key, value_name, 0, winreg.REG_SZ, autostart_command())
        else:
            try:
                winreg.DeleteValue(key, value_name)
            except FileNotFoundError:
                pass


# --------------------------------------------------------------------------
# Apps that are playing sound (for single-app capture)
# --------------------------------------------------------------------------


def audio_apps() -> list[tuple[int, str]]:
    """(pid, name) of processes with an audio session, without duplicates."""
    from pycaw.utils import AudioUtilities

    seen: dict[str, int] = {}
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        for session in AudioUtilities.GetAllSessions():
            proc = session.Process
            if proc is None:
                continue
            try:
                name = proc.name()
            except Exception:
                continue
            if name.lower() in ("python.exe", "pythonw.exe", "ondina.exe"):
                continue
            seen.setdefault(name, proc.pid)
    return sorted(((pid, name) for name, pid in seen.items()), key=lambda x: x[1].lower())


def find_process(name: str) -> int:
    """PID of a running process by executable name (0 if not running).

    Browsers run many processes; the oldest one is the parent of the others,
    and process loopback includes child processes, so prefer it.
    """
    import psutil

    best = None
    for proc in psutil.process_iter(["name", "create_time"]):
        if (proc.info["name"] or "").lower() == name.lower():
            if best is None or proc.info["create_time"] < best.info["create_time"]:
                best = proc
    return best.pid if best else 0


# --------------------------------------------------------------------------
# Media keys (commands coming from the speaker)
# --------------------------------------------------------------------------

_MEDIA_VK = {
    "playpause": 0xB3,  # VK_MEDIA_PLAY_PAUSE
    "play": 0xB3,
    "pause": 0xB3,
    "stop": 0xB2,  # VK_MEDIA_STOP
    "next": 0xB0,  # VK_MEDIA_NEXT_TRACK
    "previous": 0xB1,  # VK_MEDIA_PREV_TRACK
}


def press_media_key(command: str) -> bool:
    """Press the Windows media key for a command; False if there is none.

    Media keys go to whatever app Windows treats as the current media
    session (Spotify, a browser tab with YouTube, ...).
    """
    vk = _MEDIA_VK.get(command)
    if vk is None:
        return False
    user32 = ctypes.windll.user32
    KEYEVENTF_EXTENDEDKEY, KEYEVENTF_KEYUP = 0x1, 0x2
    user32.keybd_event(vk, 0, KEYEVENTF_EXTENDEDKEY, 0)
    user32.keybd_event(vk, 0, KEYEVENTF_EXTENDEDKEY | KEYEVENTF_KEYUP, 0)
    return True


# --------------------------------------------------------------------------
# Timer resolution (gaming mode)
# --------------------------------------------------------------------------

_timer_1ms = False


def high_res_timer(on: bool) -> None:
    """Ask Windows for 1 ms timer ticks (default ~15.6 ms) while gaming mode runs.

    The sender wakes up every 8 ms to send a packet; with coarse ticks it
    sleeps too long and then sends in bursts, which a small buffer cannot
    hide. timeBeginPeriod is reference-counted per process and undone on exit.
    """
    global _timer_1ms
    if on == _timer_1ms:
        return
    try:
        winmm = ctypes.windll.winmm
        (winmm.timeBeginPeriod if on else winmm.timeEndPeriod)(1)
        _timer_1ms = on
    except (AttributeError, OSError):
        pass
