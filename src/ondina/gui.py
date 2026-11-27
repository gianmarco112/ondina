"""Small window plus a notification-area (tray) icon next to the clock.

tkinter runs on the main thread; pystray runs its own Windows message loop on
a second thread; the streaming engine and the keyboard hook have their own
threads too. Everything that touches the window goes through a queue polled
by tkinter.
"""

from __future__ import annotations

import json
import locale
import os
import queue
import sys
import tkinter as tk
from pathlib import Path
from tkinter import ttk

import pystray
from PIL import Image, ImageDraw

from . import __version__
from . import winsys
from .engine import Engine

LATENCIES = [250, 500, 1000, 1500]
STEPS = [2, 4, 5, 10]

_TEXT = {
    "en": {
        "receiver": "Speaker",
        "source": "Audio from",
        "default_source": "Default output",
        "latency": "Delay",
        "latency_fmt": "{} ms",
        "latency_low": "{} ms (lowest)",
        "latency_safe": "{} ms (most stable)",
        "volume": "Volume",
        "play": "Play",
        "stop": "Stop",
        "refresh": "Refresh",
        "options": "Options",
        "settings": "Settings",
        "autoplay": "Start playing when Ondina opens",
        "mute_pc": "Mute the PC speakers while streaming",
        "keys": "Volume keys control the speaker",
        "ctrl_alt": "Also Ctrl+Alt+Up / Down / M",
        "step": "Volume step",
        "autostart": "Start with Windows",
        "searching": "Looking for speakers…",
        "none_found": "No speakers found. Check the network, then Refresh.",
        "found": "{} speakers found.",
        "idle": "Stopped.",
        "connecting": "Connecting to {}…",
        "waiting": "Can't reach {}. Trying again in {} s…",
        "playing": "Playing on {} · delay ≈ {} s",
        "receiver_closed": "{} closed the session: another app or device "
        "(e.g. TuneBlade or an iPhone) is using it.",
        "receiver_lost": "Lost the connection to {}.",
        "error": "Error: {}",
        "show": "Show Ondina",
        "play_on": "Play on {}",
        "choose": "Speaker",
        "vol_up": "Volume up",
        "vol_down": "Volume down",
        "quit": "Quit",
        "still_running": "Ondina is still running next to the clock.",
        "pick_first": "Choose a speaker first.",
        "muted": "muted",
        "autostart_failed": "Could not change start with Windows: {}",
        "mute_failed": "Could not mute the PC speakers: {}",
    },
    "it": {
        "receiver": "Altoparlante",
        "source": "Audio da",
        "default_source": "Uscita predefinita",
        "latency": "Ritardo",
        "latency_fmt": "{} ms",
        "latency_low": "{} ms (minimo)",
        "latency_safe": "{} ms (più stabile)",
        "volume": "Volume",
        "play": "Riproduci",
        "stop": "Ferma",
        "refresh": "Aggiorna",
        "options": "Opzioni",
        "settings": "Impostazioni",
        "autoplay": "Avvia la riproduzione all'apertura",
        "mute_pc": "Silenzia le casse del PC durante lo streaming",
        "keys": "I tasti del volume regolano l'altoparlante",
        "ctrl_alt": "Anche Ctrl+Alt+Su / Giù / M",
        "step": "Passo del volume",
        "autostart": "Avvia con Windows",
        "searching": "Cerco gli altoparlanti…",
        "none_found": "Nessun altoparlante trovato. Controlla la rete e premi Aggiorna.",
        "found": "Altoparlanti trovati: {}.",
        "idle": "Fermo.",
        "connecting": "Mi collego a {}…",
        "waiting": "{} non risponde. Riprovo tra {} s…",
        "playing": "In riproduzione su {} · ritardo ≈ {} s",
        "receiver_closed": "{} ha chiuso la sessione: lo sta usando un altro "
        "programma o dispositivo (es. TuneBlade o un iPhone).",
        "receiver_lost": "Connessione con {} persa.",
        "error": "Errore: {}",
        "show": "Mostra Ondina",
        "play_on": "Riproduci su {}",
        "choose": "Altoparlante",
        "vol_up": "Alza volume",
        "vol_down": "Abbassa volume",
        "quit": "Esci",
        "still_running": "Ondina resta attivo vicino all'orologio.",
        "pick_first": "Scegli prima un altoparlante.",
        "muted": "muto",
        "autostart_failed": "Non riesco a cambiare l'avvio con Windows: {}",
        "mute_failed": "Non riesco a silenziare le casse del PC: {}",
    },
}


def _language() -> str:
    try:
        lang = locale.getlocale()[0] or ""
    except Exception:
        lang = ""
    if not lang and sys.platform == "win32":
        import ctypes

        lang = locale.windows_locale.get(
            ctypes.windll.kernel32.GetUserDefaultUILanguage(), ""
        )
    return "it" if lang.lower().startswith("it") else "en"


LANG = _language()
T = _TEXT[LANG]


def _seconds(value: float) -> str:
    text = f"{value:.2f}"
    return text.replace(".", ",") if LANG == "it" else text


def _settings_path() -> Path:
    base = os.environ.get("APPDATA") or str(Path.home())
    return Path(base) / "Ondina" / "settings.json"


def _load_settings() -> dict:
    try:
        return json.loads(_settings_path().read_text(encoding="utf-8"))
    except Exception:
        return {}


def _save_settings(data: dict) -> None:
    try:
        path = _settings_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(data, indent=2), encoding="utf-8")
    except Exception:
        pass


def make_icon(playing: bool, size: int = 64) -> Image.Image:
    """A round badge with three wave lines; teal while playing, grey otherwise."""
    scale = 4  # draw large and downsample for smooth edges
    s = size * scale
    img = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    color = (0, 150, 136, 255) if playing else (110, 110, 110, 255)
    d.ellipse((0, 0, s - 1, s - 1), fill=color)
    w = s // 14
    for r in (0.18, 0.31, 0.44):
        rr = int(s * r)
        box = (s // 2 - rr - s // 6, s // 2 - rr, s // 2 + rr - s // 6, s // 2 + rr)
        d.arc(box, start=-50, end=50, fill=(255, 255, 255, 255), width=w)
    d.ellipse(
        (s // 3 - w, s // 2 - w, s // 3 + w, s // 2 + w), fill=(255, 255, 255, 255)
    )
    return img.resize((size, size), Image.LANCZOS)


# ---- theme -----------------------------------------------------------------

PALETTE = {
    "dark": {"bg": "#1c1c1c", "card": "#2b2b2b", "text": "#ffffff",
             "muted": "#9d9d9d", "track": "#454545", "accent": "#4cc2ff",
             "ok": "#6ccb5f", "warn": "#fce100", "err": "#ff99a4"},
    "light": {"bg": "#fafafa", "card": "#ffffff", "text": "#1a1a1a",
              "muted": "#5f5f5f", "track": "#d6d6d6", "accent": "#005fb8",
              "ok": "#0f7b0f", "warn": "#9d5d00", "err": "#c42b1c"},
}


def _system_theme() -> str:
    try:
        import darkdetect

        return "dark" if (darkdetect.theme() or "").lower() == "dark" else "light"
    except Exception:
        return "light"


def _title_bar(win: tk.Misc, dark: bool) -> None:
    """Ask Windows 10/11 to draw the title bar dark or light."""
    try:
        import ctypes

        win.update_idletasks()
        hwnd = ctypes.windll.user32.GetParent(win.winfo_id())
        value = ctypes.c_int(1 if dark else 0)
        for attr in (20, 19):  # DWMWA_USE_IMMERSIVE_DARK_MODE (new, old builds)
            if ctypes.windll.dwmapi.DwmSetWindowAttribute(
                hwnd, attr, ctypes.byref(value), ctypes.sizeof(value)
            ) == 0:
                break
    except Exception:
        pass


def _round_rect(c: tk.Canvas, x0, y0, x1, y1, r, **kw):
    pts = [x0 + r, y0, x1 - r, y0, x1, y0, x1, y0 + r, x1, y1 - r, x1, y1,
           x1 - r, y1, x0 + r, y1, x0, y1, x0, y1 - r, x0, y0 + r, x0, y0]
    return c.create_polygon(pts, smooth=True, **kw)


class VolumeOverlay:
    """Rounded, always-on-top volume card shown above the taskbar."""

    W, H = 320, 72
    KEY = "#010203"  # colour made transparent, gives the card round corners

    def __init__(self, root: tk.Tk) -> None:
        self.win = tk.Toplevel(root)
        self.win.withdraw()
        self.win.overrideredirect(True)
        self.win.attributes("-topmost", True)
        try:
            self.win.attributes("-transparentcolor", self.KEY)
            self.win.attributes("-alpha", 0.96)
        except tk.TclError:
            pass
        self.canvas = tk.Canvas(
            self.win, width=self.W, height=self.H, bg=self.KEY, highlightthickness=0
        )
        self.canvas.pack()
        self._job = None
        self.theme = "dark"

    def show(self, name: str, volume: float, muted: bool) -> None:
        p = PALETTE[self.theme]
        c = self.canvas
        c.delete("all")
        _round_rect(c, 1, 1, self.W - 1, self.H - 1, 14, fill=p["card"],
                    outline=p["track"])
        glyph = "\U0001F507" if muted or volume == 0 else "\U0001F50A"
        c.create_text(24, self.H // 2, text=glyph, fill=p["text"],
                      font=("Segoe UI Emoji", 15))
        c.create_text(52, 24, text=name, anchor="w", fill=p["muted"],
                      font=("Segoe UI", 9))
        label = T["muted"] if muted else f"{volume:.0f}"
        c.create_text(self.W - 18, self.H // 2 + 2, text=label, anchor="e",
                      fill=p["text"], font=("Segoe UI Semibold", 14))
        x0, x1, y = 52, self.W - 64, 46
        c.create_line(x0, y, x1, y, fill=p["track"], width=4, capstyle="round")
        if not muted and volume > 0:
            c.create_line(x0, y, x0 + (x1 - x0) * volume / 100, y,
                          fill=p["accent"], width=4, capstyle="round")
        sw = self.win.winfo_screenwidth()
        sh = self.win.winfo_screenheight()
        self.win.geometry(f"{self.W}x{self.H}+{(sw - self.W) // 2}+{sh - self.H - 110}")
        self.win.deiconify()
        self.win.lift()
        if self._job:
            self.win.after_cancel(self._job)
        self._job = self.win.after(1500, self.win.withdraw)


class App:
    def __init__(self) -> None:
        self.settings = _load_settings()
        self.events: queue.Queue = queue.Queue()
        self.engine = Engine(lambda ev, data: self.events.put((ev, data)))
        self.receivers: list[tuple[str, str, str]] = []
        self.playing = False
        self.told_about_tray = False
        self._volume_job = None
        self._quitting = False
        self._autoplay_done = False
        self._last_error = None
        self._unmuted_volume = None  # set while the speaker is muted by the key

        # If Ondina crashed while it had muted the PC, put the sound back.
        stale = self.settings.pop("muted_device_id", None)
        if stale:
            try:
                winsys.unmute_device_id(stale)
            except Exception:
                pass
            _save_settings(self.settings)
        self.pc_mute = winsys.OutputMute()

        self.root = tk.Tk()
        self.root.title("Ondina")
        self.root.resizable(False, False)
        self.root.minsize(380, 0)
        self.root.protocol("WM_DELETE_WINDOW", self.hide)
        self._apply_theme(_system_theme())
        self._build_window()
        self.overlay = VolumeOverlay(self.root)
        self.overlay.theme = self.theme
        self._watch_theme()

        self.keys = winsys.VolumeKeys(lambda action: self.events.put(("key", action)))
        self.keys.ctrl_alt = self.ctrl_alt_var.get()
        self.keys.start()

        self.icon = pystray.Icon(
            "ondina", make_icon(False), "Ondina", menu=self._build_menu()
        )
        self.icon.run_detached()

        self.root.after(50, self._poll)
        self._set_status(T["searching"])
        self.engine.refresh()

    # ---- window -----------------------------------------------------------

    def _apply_theme(self, theme: str) -> None:
        import sv_ttk

        self.theme = theme
        sv_ttk.set_theme(theme)
        # sv-ttk sets its colours from a <<ThemeChanged>> handler that only runs
        # when Tk gets to its event queue; run it now so widgets built next
        # pick up the right colours.
        try:
            self.root.tk.call("configure_colors")
        except tk.TclError:
            pass
        p = PALETTE[theme]
        self.root.configure(bg=p["bg"])
        style = ttk.Style()
        style.configure("Title.TLabel", font=("Segoe UI Semibold", 17))
        style.configure("Caption.TLabel", font=("Segoe UI", 9), foreground=p["muted"])
        style.configure("Status.TLabel", font=("Segoe UI", 9), foreground=p["muted"])
        style.configure("Value.TLabel", font=("Segoe UI Semibold", 11))
        style.configure("Big.Accent.TButton", font=("Segoe UI Semibold", 12),
                        padding=(10, 10))
        style.configure("Link.TButton", font=("Segoe UI", 9))
        if hasattr(self, "overlay"):
            self.overlay.theme = theme
        if hasattr(self, "dot"):
            self._paint_dot()
        _title_bar(self.root, theme == "dark")

    def _build_window(self) -> None:
        self.root.columnconfigure(0, weight=1)
        self.root.rowconfigure(0, weight=1)
        outer = ttk.Frame(self.root, padding=(20, 16, 20, 14))
        outer.grid(sticky="nsew")
        outer.columnconfigure(0, weight=1)
        s = self.settings

        # Header: icon, name, live status, refresh.
        head = ttk.Frame(outer)
        head.grid(row=0, column=0, sticky="ew")
        head.columnconfigure(1, weight=1)
        try:
            from PIL import ImageTk

            self._logo = ImageTk.PhotoImage(make_icon(True, 40))
            ttk.Label(head, image=self._logo).grid(row=0, column=0, rowspan=2,
                                                   padx=(0, 12))
        except Exception:
            pass
        ttk.Label(head, text="Ondina", style="Title.TLabel").grid(
            row=0, column=1, sticky="w")
        status_row = ttk.Frame(head)
        status_row.grid(row=1, column=1, sticky="w")
        self.dot = tk.Canvas(status_row, width=10, height=10, highlightthickness=0,
                             bd=0)
        self.dot.grid(row=0, column=0, padx=(1, 6))
        self.status = ttk.Label(status_row, style="Status.TLabel", wraplength=290)
        self.status.grid(row=0, column=1, sticky="w")
        ttk.Button(head, text="⟳", width=3, command=self.refresh).grid(
            row=0, column=2, rowspan=2, sticky="e")

        # Speaker.
        ttk.Label(outer, text=T["receiver"], style="Caption.TLabel").grid(
            row=1, column=0, sticky="w", pady=(18, 4))
        self.receiver_var = tk.StringVar(value=s.get("receiver", ""))
        self.receiver_box = ttk.Combobox(
            outer, textvariable=self.receiver_var, state="readonly",
            font=("Segoe UI", 11))
        self.receiver_box.grid(row=2, column=0, sticky="ew")
        self.receiver_box.bind("<<ComboboxSelected>>", lambda _e: self._on_receiver())

        # Big play button.
        self.play_button = ttk.Button(
            outer, text=self._play_label(False), style="Big.Accent.TButton",
            command=self.toggle)
        self.play_button.grid(row=3, column=0, sticky="ew", pady=(16, 14))

        # Volume.
        vol = ttk.Frame(outer)
        vol.grid(row=4, column=0, sticky="ew")
        vol.columnconfigure(1, weight=1)
        ttk.Label(vol, text="\U0001F508", font=("Segoe UI Emoji", 12)).grid(
            row=0, column=0, padx=(0, 8))
        self.volume_var = tk.DoubleVar(value=s.get("volume", 10))
        ttk.Scale(vol, from_=0, to=100, variable=self.volume_var,
                  command=self._on_volume_slider).grid(row=0, column=1, sticky="ew")
        self.volume_label = ttk.Label(vol, width=5, anchor="e", style="Value.TLabel")
        self.volume_label.grid(row=0, column=2, padx=(8, 0))
        self._show_volume()

        # Settings, folded away by default.
        self.settings_open = False
        self.settings_button = ttk.Button(
            outer, text=self._settings_label(), style="Link.TButton",
            command=self._toggle_settings)
        self.settings_button.grid(row=5, column=0, sticky="w", pady=(16, 0))
        self.settings_frame = ttk.Frame(outer)
        self.settings_frame.columnconfigure(0, weight=1)
        sf = self.settings_frame

        ttk.Label(sf, text=T["source"], style="Caption.TLabel").grid(
            row=0, column=0, columnspan=2, sticky="w", pady=(10, 4))
        sources = [T["default_source"]] + self.engine.output_devices()
        self.source_var = tk.StringVar(value=s.get("source") or T["default_source"])
        if self.source_var.get() not in sources:
            self.source_var.set(T["default_source"])
        ttk.Combobox(sf, textvariable=self.source_var, values=sources,
                     state="readonly").grid(row=1, column=0, columnspan=2, sticky="ew")

        ttk.Label(sf, text=T["latency"], style="Caption.TLabel").grid(
            row=2, column=0, sticky="w", pady=(10, 4))
        ttk.Label(sf, text=T["step"], style="Caption.TLabel").grid(
            row=2, column=1, sticky="w", pady=(10, 4), padx=(12, 0))
        self.latency_labels = []
        for ms in LATENCIES:
            key = "latency_low" if ms == LATENCIES[0] else (
                "latency_safe" if ms == LATENCIES[-1] else "latency_fmt")
            self.latency_labels.append(T[key].format(ms))
        saved = s.get("latency", 500)
        idx = LATENCIES.index(saved) if saved in LATENCIES else 1
        self.latency_var = tk.StringVar(value=self.latency_labels[idx])
        ttk.Combobox(sf, textvariable=self.latency_var, values=self.latency_labels,
                     state="readonly").grid(row=3, column=0, sticky="ew")
        self.step_var = tk.StringVar(value=str(s.get("volume_step", 5)))
        step_box = ttk.Combobox(sf, textvariable=self.step_var,
                                values=[str(x) for x in STEPS], state="readonly",
                                width=5)
        step_box.grid(row=3, column=1, sticky="w", padx=(12, 0))
        step_box.bind("<<ComboboxSelected>>", lambda _e: self._save())

        self.autoplay_var = tk.BooleanVar(value=s.get("autoplay", False))
        self.mute_pc_var = tk.BooleanVar(value=s.get("mute_pc", True))
        self.keys_var = tk.BooleanVar(value=s.get("volume_keys", True))
        self.ctrl_alt_var = tk.BooleanVar(value=s.get("ctrl_alt", False))
        try:
            on_boot = winsys.autostart_enabled()
        except Exception:
            on_boot = False
        self.autostart_var = tk.BooleanVar(value=on_boot)
        switches = [
            (T["mute_pc"], self.mute_pc_var, self._on_mute_option),
            (T["keys"], self.keys_var, self._on_keys_option),
            (T["ctrl_alt"], self.ctrl_alt_var, self._on_keys_option),
            (T["autoplay"], self.autoplay_var, self._save),
            (T["autostart"], self.autostart_var, self._on_autostart),
        ]
        for i, (text, var, cmd) in enumerate(switches):
            ttk.Checkbutton(sf, text=text, variable=var, command=cmd,
                            style="Switch.TCheckbutton").grid(
                row=4 + i, column=0, columnspan=2, sticky="w",
                pady=(12 if i == 0 else 4, 0))
        ttk.Label(sf, text=f"Ondina {__version__}", style="Caption.TLabel").grid(
            row=10, column=0, columnspan=2, sticky="e", pady=(12, 0))

        self._icon_photo = None
        try:
            from PIL import ImageTk

            self._icon_photo = ImageTk.PhotoImage(make_icon(False, 32))
            self.root.iconphoto(True, self._icon_photo)
        except Exception:
            pass
        self._paint_dot()

    def _play_label(self, active: bool) -> str:
        return f"■   {T['stop']}" if active else f"▶   {T['play']}"

    def _settings_label(self) -> str:
        arrow = "▴" if self.settings_open else "▾"
        return f"{T['settings']}  {arrow}"

    def _toggle_settings(self) -> None:
        self.settings_open = not self.settings_open
        if self.settings_open:
            self.settings_frame.grid(row=6, column=0, sticky="ew")
        else:
            self.settings_frame.grid_forget()
        self.settings_button.configure(text=self._settings_label())

    def _paint_dot(self) -> None:
        p = PALETTE[getattr(self, "theme", "light")]
        state = self.engine.state if hasattr(self, "engine") else "idle"
        color = {"playing": p["ok"], "connecting": p["warn"],
                 "waiting": p["warn"]}.get(state, p["muted"])
        if self._last_error and state == "idle":
            color = p["err"]
        self.dot.configure(bg=ttk.Style().lookup("TFrame", "background") or p["bg"])
        self.dot.delete("all")
        self.dot.create_oval(1, 1, 9, 9, fill=color, outline=color)

    def _on_receiver(self) -> None:
        self._save()
        if self.engine.active:
            self.start()

    def _set_status(self, text: str) -> None:
        self.status.configure(text=text)
        self._paint_dot()

    def _watch_theme(self) -> None:
        """Follow Windows light/dark mode while running."""
        import threading

        def listen():
            try:
                import darkdetect

                darkdetect.listener(lambda t: self.events.put(("theme", t)))
            except Exception:
                pass

        threading.Thread(target=listen, name="theme", daemon=True).start()

    def _show_volume(self) -> None:
        if self._unmuted_volume is not None:
            self.volume_label.configure(text=T["muted"])
        else:
            self.volume_label.configure(text=f"{self.volume_var.get():.0f}")

    def _on_volume_slider(self, _value) -> None:
        self._unmuted_volume = None
        self._show_volume()
        if self._volume_job:
            self.root.after_cancel(self._volume_job)
        # Debounce: the slider fires many events while dragging.
        self._volume_job = self.root.after(150, self._send_volume)

    def _send_volume(self) -> None:
        self._volume_job = None
        self.engine.set_volume(round(self.volume_var.get()))
        self._save()

    def _latency_ms(self) -> int:
        try:
            return LATENCIES[self.latency_labels.index(self.latency_var.get())]
        except ValueError:
            return 500

    def _source_name(self):
        name = self.source_var.get()
        return None if name == T["default_source"] else name

    def _step(self) -> int:
        try:
            return int(self.step_var.get())
        except ValueError:
            return 5

    def _save(self) -> None:
        self.settings.update(
            receiver=self.receiver_var.get(),
            source=self._source_name() or "",
            latency=self._latency_ms(),
            volume=round(self.volume_var.get()),
            autoplay=self.autoplay_var.get(),
            mute_pc=self.mute_pc_var.get(),
            volume_keys=self.keys_var.get(),
            ctrl_alt=self.ctrl_alt_var.get(),
            volume_step=self._step(),
        )
        if self.pc_mute.active:
            self.settings["muted_device_id"] = self.pc_mute.device_id
        else:
            self.settings.pop("muted_device_id", None)
        _save_settings(self.settings)

    # ---- options ------------------------------------------------------------

    def _on_mute_option(self) -> None:
        self._apply_pc_mute()
        self._save()

    def _on_keys_option(self) -> None:
        self.keys.ctrl_alt = self.ctrl_alt_var.get()
        self.keys.active = self.playing and self.keys_var.get()
        self._save()

    def _on_autostart(self) -> None:
        try:
            winsys.set_autostart(self.autostart_var.get())
        except Exception as ex:
            self.autostart_var.set(not self.autostart_var.get())
            self._set_status(T["autostart_failed"].format(ex))

    def _apply_pc_mute(self) -> None:
        """Mute the captured output while playing (if wanted), else restore it."""
        try:
            if self.playing and self.mute_pc_var.get():
                self.pc_mute.mute(self._source_name())
            else:
                self.pc_mute.restore()
        except Exception as ex:
            self._set_status(T["mute_failed"].format(ex))
        self._save()

    # ---- actions (main thread) ---------------------------------------------

    def refresh(self) -> None:
        self._set_status(T["searching"])
        self.engine.refresh()

    def toggle(self) -> None:
        self._last_error = None
        if self.engine.active:
            self.engine.stop()
            return
        self.start()

    def start(self) -> None:
        receiver = self.receiver_var.get()
        if not receiver:
            self._set_status(T["pick_first"])
            self.show()
            return
        self._unmuted_volume = None
        self._save()
        self.engine.play(
            receiver, self._latency_ms(), round(self.volume_var.get()), self._source_name()
        )

    def select_receiver(self, name: str) -> None:
        self.receiver_var.set(name)
        self._save()
        if self.engine.active:
            self.start()

    def nudge_volume(self, delta: float) -> None:
        if self._unmuted_volume is not None:  # any volume key un-mutes
            self.volume_var.set(self._unmuted_volume)
            self._unmuted_volume = None
        self.volume_var.set(max(0, min(100, self.volume_var.get() + delta)))
        self._show_volume()
        self._send_volume()

    def toggle_speaker_mute(self) -> None:
        if self._unmuted_volume is None:
            self._unmuted_volume = self.volume_var.get()
            self.engine.set_volume(0)
        else:
            self.volume_var.set(self._unmuted_volume)
            self._unmuted_volume = None
            self.engine.set_volume(round(self.volume_var.get()))
        self._show_volume()

    def on_key(self, action: str) -> None:
        if action == "up":
            self.nudge_volume(self._step())
        elif action == "down":
            self.nudge_volume(-self._step())
        elif action == "mute":
            self.toggle_speaker_mute()
        self.overlay.show(
            self.engine.receiver_name or "Ondina",
            self.volume_var.get(),
            self._unmuted_volume is not None,
        )

    def show(self) -> None:
        self.root.deiconify()
        self.root.lift()
        self.root.focus_force()

    def hide(self) -> None:
        self.root.withdraw()
        if not self.told_about_tray:
            self.told_about_tray = True
            try:
                self.icon.notify(T["still_running"], "Ondina")
            except Exception:
                pass

    def quit(self) -> None:
        if self._quitting:
            return
        self._quitting = True
        self.engine.shutdown()
        self.playing = False
        self._apply_pc_mute()  # restores the PC sound
        self.keys.stop()
        self.icon.stop()
        self.root.destroy()

    # ---- engine events (main thread) ----------------------------------------

    def _poll(self) -> None:
        try:
            while True:
                ev, data = self.events.get_nowait()
                self._handle(ev, data)
        except queue.Empty:
            pass
        if not self._quitting:
            self.root.after(50, self._poll)

    def _handle(self, ev: str, data) -> None:
        if ev == "theme":
            theme = "dark" if str(data).lower() == "dark" else "light"
            if theme != self.theme:
                self._apply_theme(theme)
        elif ev == "key":
            if self.playing:
                self.on_key(data)
        elif ev == "receivers":
            self.receivers = data
            names = [r[0] for r in data]
            self.receiver_box.configure(values=names)
            if not self.receiver_var.get() and names:
                self.receiver_var.set(names[0])
            if not self.engine.active:
                self._set_status(
                    T["found"].format(len(names)) if names else T["none_found"]
                )
            self.icon.update_menu()
            # Autoplay once at start; the engine retries if the speaker is
            # not there yet (e.g. right after Windows starts).
            if self.autoplay_var.get() and not self._autoplay_done:
                self._autoplay_done = True
                if self.receiver_var.get() and not self.engine.active:
                    self.start()
        elif ev == "state":
            state = data["state"]
            name = data["receiver"]
            self.playing = state == "playing"
            self.play_button.configure(text=self._play_label(state != "idle"))
            if state == "connecting":
                self._set_status(T["connecting"].format(name))
            elif state == "waiting":
                self._set_status(T["waiting"].format(name, data["retry_in"]))
            elif state == "idle":
                # Keep the reason on screen if the stream ended on its own.
                self._set_status(self._last_error or T["idle"])
            self._last_error = None if state != "idle" else self._last_error
            self._apply_pc_mute()
            self.keys.active = self.playing and self.keys_var.get()
            self.icon.icon = make_icon(self.playing)
            self.icon.title = f"Ondina · {name}" if self.playing else "Ondina"
            self.icon.update_menu()
        elif ev == "stats" and self.playing:
            total = (data["pc_ms"] + data["receiver_ms"] + 70) / 1000
            self._set_status(
                T["playing"].format(self.engine.receiver_name, _seconds(total))
            )
        elif ev == "volume":
            if self._unmuted_volume is None:
                self.volume_var.set(data)
            self._show_volume()
        elif ev == "error":
            name = self.engine.receiver_name
            if data in ("receiver_closed", "receiver_lost"):
                msg = T[data].format(name)
            else:
                msg = T["error"].format(data)
            self._set_status(msg)
            self._last_error = msg
            if data == "receiver_closed" and not self.root.winfo_viewable():
                try:
                    self.icon.notify(msg, "Ondina")
                except Exception:
                    pass

    # ---- tray menu (pystray thread: only queue work for tkinter) --------------

    def _later(self, fn, *args):
        self.root.after(0, fn, *args)

    def _build_menu(self) -> pystray.Menu:
        def play_text(_item):
            if self.engine.active:
                return T["stop"]
            name = self.receiver_var.get()
            return T["play_on"].format(name) if name else T["play"]

        def chooser(n):
            # pystray decides how to call an action from its argument count, so
            # the closure must take no arguments (no default-arg tricks).
            return lambda: self._later(self.select_receiver, n)

        def is_selected(n):
            return lambda _item: self.receiver_var.get() == n

        def receiver_items():
            for name, _addr, _model in self.receivers:
                yield pystray.MenuItem(
                    name, chooser(name), checked=is_selected(name), radio=True
                )

        return pystray.Menu(
            pystray.MenuItem(T["show"], lambda: self._later(self.show), default=True),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem(play_text, lambda: self._later(self.toggle)),
            pystray.MenuItem(T["choose"], pystray.Menu(receiver_items)),
            pystray.MenuItem(
                T["vol_up"], lambda: self._later(self.nudge_volume, self._step())
            ),
            pystray.MenuItem(
                T["vol_down"], lambda: self._later(self.nudge_volume, -self._step())
            ),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem(T["quit"], lambda: self._later(self.quit)),
        )

    def run(self, start_hidden: bool = False) -> None:
        if start_hidden:
            self.root.withdraw()
        self.root.mainloop()


def main(argv=None) -> int:
    start_hidden = "--hidden" in (argv if argv is not None else sys.argv[1:])
    App().run(start_hidden=start_hidden)
    return 0


if __name__ == "__main__":
    sys.exit(main())
