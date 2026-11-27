"""Small window plus a notification-area (tray) icon next to the clock.

tkinter runs on the main thread; pystray runs its own Windows message loop on
a second thread; the streaming engine runs on a third. Everything that touches
the window goes through a queue polled by tkinter.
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
from .engine import Engine

LATENCIES = [250, 500, 1000, 1500]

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
        "autoplay": "Start playing when Ondina opens",
        "searching": "Looking for speakers…",
        "none_found": "No speakers found. Check the network, then Refresh.",
        "found": "{} speakers found.",
        "idle": "Stopped.",
        "connecting": "Connecting to {}…",
        "playing": "Playing on {} · delay ≈ {:.2f} s",
        "receiver_closed": "{} closed the session: another app or device "
        "(e.g. TuneBlade or an iPhone) is probably using it.",
        "error": "Error: {}",
        "show": "Show Ondina",
        "play_on": "Play on {}",
        "choose": "Speaker",
        "vol_up": "Volume up",
        "vol_down": "Volume down",
        "quit": "Quit",
        "still_running": "Ondina is still running next to the clock.",
        "pick_first": "Choose a speaker first.",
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
        "autoplay": "Avvia la riproduzione all'apertura",
        "searching": "Cerco gli altoparlanti…",
        "none_found": "Nessun altoparlante trovato. Controlla la rete e premi Aggiorna.",
        "found": "Altoparlanti trovati: {}.",
        "idle": "Fermo.",
        "connecting": "Mi collego a {}…",
        "playing": "In riproduzione su {} · ritardo ≈ {:.2f} s",
        "receiver_closed": "{} ha chiuso la sessione: probabilmente lo sta "
        "usando un altro programma o dispositivo (es. TuneBlade o un iPhone).",
        "error": "Errore: {}",
        "show": "Mostra Ondina",
        "play_on": "Riproduci su {}",
        "choose": "Altoparlante",
        "vol_up": "Alza volume",
        "vol_down": "Abbassa volume",
        "quit": "Esci",
        "still_running": "Ondina resta attivo vicino all'orologio.",
        "pick_first": "Scegli prima un altoparlante.",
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


T = _TEXT[_language()]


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
    for i, r in enumerate((0.18, 0.31, 0.44)):
        rr = int(s * r)
        box = (s // 2 - rr - s // 6, s // 2 - rr, s // 2 + rr - s // 6, s // 2 + rr)
        d.arc(box, start=-50, end=50, fill=(255, 255, 255, 255), width=w)
    d.ellipse(
        (s // 3 - w, s // 2 - w, s // 3 + w, s // 2 + w), fill=(255, 255, 255, 255)
    )
    return img.resize((size, size), Image.LANCZOS)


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

        self.root = tk.Tk()
        self.root.title("Ondina")
        self.root.resizable(False, False)
        self.root.protocol("WM_DELETE_WINDOW", self.hide)
        self._build_window()

        self.icon = pystray.Icon(
            "ondina", make_icon(False), "Ondina", menu=self._build_menu()
        )
        self.icon.run_detached()

        self.root.after(100, self._poll)
        self._set_status(T["searching"])
        self.engine.refresh()

    # ---- window -----------------------------------------------------------

    def _build_window(self) -> None:
        f = ttk.Frame(self.root, padding=14)
        f.grid(sticky="nsew")
        f.columnconfigure(1, weight=1)

        ttk.Label(f, text=T["receiver"]).grid(row=0, column=0, sticky="w", pady=4)
        self.receiver_var = tk.StringVar(value=self.settings.get("receiver", ""))
        self.receiver_box = ttk.Combobox(
            f, textvariable=self.receiver_var, state="readonly", width=30
        )
        self.receiver_box.grid(row=0, column=1, sticky="ew", padx=(8, 4))
        ttk.Button(f, text=T["refresh"], command=self.refresh).grid(row=0, column=2)

        ttk.Label(f, text=T["source"]).grid(row=1, column=0, sticky="w", pady=4)
        sources = [T["default_source"]] + self.engine.output_devices()
        self.source_var = tk.StringVar(
            value=self.settings.get("source") or T["default_source"]
        )
        if self.source_var.get() not in sources:
            self.source_var.set(T["default_source"])
        ttk.Combobox(
            f, textvariable=self.source_var, values=sources, state="readonly", width=30
        ).grid(row=1, column=1, columnspan=2, sticky="ew", padx=(8, 0))

        ttk.Label(f, text=T["latency"]).grid(row=2, column=0, sticky="w", pady=4)
        self.latency_labels = []
        for ms in LATENCIES:
            key = "latency_low" if ms == LATENCIES[0] else (
                "latency_safe" if ms == LATENCIES[-1] else "latency_fmt"
            )
            self.latency_labels.append(T[key].format(ms))
        saved = self.settings.get("latency", 500)
        idx = LATENCIES.index(saved) if saved in LATENCIES else 1
        self.latency_var = tk.StringVar(value=self.latency_labels[idx])
        ttk.Combobox(
            f,
            textvariable=self.latency_var,
            values=self.latency_labels,
            state="readonly",
            width=30,
        ).grid(row=2, column=1, columnspan=2, sticky="ew", padx=(8, 0))

        ttk.Label(f, text=T["volume"]).grid(row=3, column=0, sticky="w", pady=4)
        self.volume_var = tk.DoubleVar(value=self.settings.get("volume", 10))
        vol_row = ttk.Frame(f)
        vol_row.grid(row=3, column=1, columnspan=2, sticky="ew", padx=(8, 0))
        vol_row.columnconfigure(0, weight=1)
        ttk.Scale(
            vol_row,
            from_=0,
            to=100,
            variable=self.volume_var,
            command=self._on_volume_slider,
        ).grid(row=0, column=0, sticky="ew")
        self.volume_label = ttk.Label(vol_row, width=4, anchor="e")
        self.volume_label.grid(row=0, column=1)
        self._show_volume()

        self.autoplay_var = tk.BooleanVar(value=self.settings.get("autoplay", False))
        ttk.Checkbutton(f, text=T["autoplay"], variable=self.autoplay_var).grid(
            row=4, column=0, columnspan=3, sticky="w", pady=(6, 0)
        )

        self.play_button = ttk.Button(f, text=T["play"], command=self.toggle)
        self.play_button.grid(row=5, column=0, columnspan=3, sticky="ew", pady=(10, 4))

        self.status = ttk.Label(f, wraplength=360, foreground="#555")
        self.status.grid(row=6, column=0, columnspan=3, sticky="w")
        ttk.Label(f, text=f"Ondina {__version__}", foreground="#999").grid(
            row=7, column=0, columnspan=3, sticky="e"
        )
        self._icon_photo = None
        try:
            from PIL import ImageTk

            self._icon_photo = ImageTk.PhotoImage(make_icon(False, 32))
            self.root.iconphoto(True, self._icon_photo)
        except Exception:
            pass

    def _set_status(self, text: str) -> None:
        self.status.configure(text=text)

    def _show_volume(self) -> None:
        self.volume_label.configure(text=f"{self.volume_var.get():.0f}")

    def _on_volume_slider(self, _value) -> None:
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

    def _save(self) -> None:
        self.settings.update(
            receiver=self.receiver_var.get(),
            source=self._source_name() or "",
            latency=self._latency_ms(),
            volume=round(self.volume_var.get()),
            autoplay=self.autoplay_var.get(),
        )
        _save_settings(self.settings)

    # ---- actions (main thread) ---------------------------------------------

    def refresh(self) -> None:
        self._set_status(T["searching"])
        self.engine.refresh()

    def toggle(self) -> None:
        if self.playing or self.engine.state == "connecting":
            self.engine.stop()
            return
        receiver = self.receiver_var.get()
        if not receiver:
            self._set_status(T["pick_first"])
            self.show()
            return
        self._save()
        self.engine.play(
            receiver, self._latency_ms(), round(self.volume_var.get()), self._source_name()
        )

    def select_receiver(self, name: str) -> None:
        was_playing = self.playing
        self.receiver_var.set(name)
        self._save()
        if was_playing:
            self.toggle_restart()

    def toggle_restart(self) -> None:
        self.engine.play(
            self.receiver_var.get(),
            self._latency_ms(),
            round(self.volume_var.get()),
            self._source_name(),
        )

    def nudge_volume(self, delta: float) -> None:
        self.volume_var.set(max(0, min(100, self.volume_var.get() + delta)))
        self._show_volume()
        self._send_volume()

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
        self._save()
        self.engine.shutdown()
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
            self.root.after(100, self._poll)

    def _handle(self, ev: str, data) -> None:
        if ev == "receivers":
            self.receivers = data
            names = [r[0] for r in data]
            self.receiver_box.configure(values=names)
            if self.receiver_var.get() not in names and names:
                if not self.receiver_var.get():
                    self.receiver_var.set(names[0])
            self._set_status(T["found"].format(len(names)) if names else T["none_found"])
            self.icon.update_menu()
            if self.autoplay_var.get() and not self.playing and names:
                if self.receiver_var.get() in names:
                    self.toggle()
        elif ev == "state":
            state = data["state"]
            self.playing = state == "playing"
            self.play_button.configure(text=T["play"] if state == "idle" else T["stop"])
            if state == "connecting":
                self._set_status(T["connecting"].format(data["receiver"]))
            elif state == "idle":
                self._set_status(T["idle"])
            self.icon.icon = make_icon(self.playing)
            self.icon.title = (
                f"Ondina · {data['receiver']}" if self.playing else "Ondina"
            )
            self.icon.update_menu()
        elif ev == "stats" and self.playing:
            total = (data["pc_ms"] + data["receiver_ms"] + 70) / 1000
            text = T["playing"].format(self.engine.receiver_name, total)
            if T is _TEXT["it"]:
                text = text.replace(f"{total:.2f}", f"{total:.2f}".replace(".", ","))
            self._set_status(text)
        elif ev == "volume":
            self.volume_var.set(data)
            self._show_volume()
        elif ev == "error":
            if data == "receiver_closed":
                msg = T["receiver_closed"].format(self.engine.receiver_name)
            else:
                msg = T["error"].format(data)
            self._set_status(msg)
            if not self.root.winfo_viewable():
                try:
                    self.icon.notify(msg, "Ondina")
                except Exception:
                    pass

    # ---- tray menu (pystray thread: only queue work for tkinter) --------------

    def _later(self, fn, *args):
        self.root.after(0, fn, *args)

    def _build_menu(self) -> pystray.Menu:
        def play_text(_item):
            if self.playing or self.engine.state == "connecting":
                return T["stop"]
            name = self.receiver_var.get()
            return T["play_on"].format(name) if name else T["play"]

        def chooser(n):
            # pystray decides how to call an action from its argument count, so
            # the closure must take no arguments (no default-arg tricks).
            return lambda: self._later(self.select_receiver, n)

        def receiver_items():
            for name, _addr, _model in self.receivers:
                yield pystray.MenuItem(
                    name,
                    chooser(name),
                    checked=lambda _it, n=name: self.receiver_var.get() == n,
                    radio=True,
                )

        return pystray.Menu(
            pystray.MenuItem(T["show"], lambda: self._later(self.show), default=True),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem(play_text, lambda: self._later(self.toggle)),
            pystray.MenuItem(T["choose"], pystray.Menu(receiver_items)),
            pystray.MenuItem(T["vol_up"], lambda: self._later(self.nudge_volume, 5)),
            pystray.MenuItem(T["vol_down"], lambda: self._later(self.nudge_volume, -5)),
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
