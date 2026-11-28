"""Window plus a notification-area (tray) icon next to the clock.

tkinter runs on the main thread; pystray runs its own Windows message loop on
a second thread; the streaming engine and the keyboard hook have their own
threads too. Everything that touches the window goes through a queue polled
by tkinter.
"""

from __future__ import annotations

import json
import os
import queue
import statistics
import sys
import threading
import tkinter as tk
from pathlib import Path
from tkinter import messagebox, simpledialog, ttk

import pystray

from . import __version__, winsys
from .engine import Engine, Settings, Source
from .i18n import T, decimal, seconds
from .widgets import (
    PALETTE, SignalBars, Tooltip, VolumeOverlay, make_icon, system_theme, title_bar,
)

LATENCIES = [250, 500, 1000, 1500]
STEPS = [2, 4, 5, 10]
RELEASE_MINUTES = [0, 2, 5, 10, 30]
GAMING_LATENCIES = [50, 100, 150]  # experimental: below AirPlay's usual 250 ms
GAMING_PC_MS = 25  # capture 5 ms + PC buffer about 20 ms in gaming mode
PC_PART_MS = 45  # capture + jitter buffer, measured; added to calibration
RENDER_MS = 70  # HomePod output delay it reports (arrivalToRenderLatencyMs)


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


class App:
    def __init__(self) -> None:
        self.settings = _load_settings()
        if "receiver" in self.settings and "receivers" not in self.settings:
            self.settings["receivers"] = [self.settings.pop("receiver")]  # v0.1
        self.events: queue.Queue = queue.Queue()
        self.engine = Engine(lambda ev, data: self.events.put((ev, data)))
        self.receivers: list[tuple[str, str, str]] = []
        self.selected: set[str] = set(self.settings.get("receivers", []))
        self.playing = False
        self.link_states: dict[str, str] = {}
        self.told_about_tray = False
        self._volume_job = None
        self._quitting = False
        self._autoplay_done = False
        self._last_error = None
        self._unmuted_volume = None  # set while the speakers are muted by the key
        self._nowplaying_job = None
        self._remote = None
        self._remote_on = False
        self.theme = "light"
        self.speaker_bars: dict[str, tuple[SignalBars, Tooltip]] = {}
        self.quality: dict[str, dict] = {}
        self._advice_ms = None
        self._linktest_dialog = None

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
        self.root.minsize(400, 0)
        self.root.protocol("WM_DELETE_WINDOW", self.hide)
        self._apply_theme(system_theme())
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

    # ---- theme --------------------------------------------------------------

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
        style.configure("Section.TLabel", font=("Segoe UI Semibold", 10))
        style.configure("Status.TLabel", font=("Segoe UI", 9), foreground=p["muted"])
        style.configure("Value.TLabel", font=("Segoe UI Semibold", 11))
        style.configure("Big.Accent.TButton", font=("Segoe UI Semibold", 12),
                        padding=(10, 10))
        style.configure("Link.TButton", font=("Segoe UI", 9))
        if hasattr(self, "overlay"):
            self.overlay.theme = theme
        if hasattr(self, "dot"):
            self._paint_dot()
        title_bar(self.root, theme == "dark")

    def _watch_theme(self) -> None:
        """Follow Windows light/dark mode while running."""

        def listen():
            try:
                import darkdetect

                darkdetect.listener(lambda t: self.events.put(("theme", t)))
            except Exception:
                pass

        threading.Thread(target=listen, name="theme", daemon=True).start()

    # ---- window -----------------------------------------------------------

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
        self.status = ttk.Label(status_row, style="Status.TLabel", wraplength=300)
        self.status.grid(row=0, column=1, sticky="w")
        self.advice_button = ttk.Button(status_row, style="Link.TButton",
                                        command=self._apply_advice)
        ttk.Button(head, text="⟳", width=3, command=self.refresh).grid(
            row=0, column=2, rowspan=2, sticky="e")

        # Speakers: one switch each, so several can play together.
        ttk.Label(outer, text=T["receivers"], style="Caption.TLabel").grid(
            row=1, column=0, sticky="w", pady=(18, 2))
        self.speaker_frame = ttk.Frame(outer)
        self.speaker_frame.grid(row=2, column=0, sticky="ew")
        self.speaker_vars: dict[str, tk.BooleanVar] = {}

        # Big play button.
        self.play_button = ttk.Button(
            outer, text=self._play_label(False), style="Big.Accent.TButton",
            command=self.toggle)
        self.play_button.grid(row=3, column=0, sticky="ew", pady=(14, 14))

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

        game = ttk.Frame(outer)
        game.grid(row=5, column=0, sticky="ew", pady=(12, 0))
        self.gaming_var = tk.BooleanVar(value=self.settings.get("gaming", False))
        ttk.Checkbutton(game, text=T["gaming"], variable=self.gaming_var,
                        command=self._on_gaming, style="Switch.TCheckbutton").grid(
            row=0, column=0, sticky="w")
        self.gaming_hint = ttk.Label(game, style="Caption.TLabel", wraplength=340)
        self.gaming_hint.grid(row=1, column=0, sticky="w", padx=(46, 0))

        # Settings, folded away by default.
        self.settings_open = False
        self.settings_button = ttk.Button(
            outer, text=self._settings_label(), style="Link.TButton",
            command=self._toggle_settings)
        self.settings_button.grid(row=6, column=0, sticky="w", pady=(16, 0))
        self.settings_frame = ttk.Frame(outer)
        self.settings_frame.columnconfigure(0, weight=1)
        self._build_settings(self.settings_frame)
        if len(self.selected) == 1:
            self._apply_profile(next(iter(self.selected)))

        self._icon_photo = None
        try:
            from PIL import ImageTk

            self._icon_photo = ImageTk.PhotoImage(make_icon(False, 32))
            self.root.iconphoto(True, self._icon_photo)
        except Exception:
            pass
        self._paint_dot()
        self._show_gaming_hint()

    def _build_settings(self, sf: ttk.Frame) -> None:
        s = self.settings
        row = 0

        def section(title):
            nonlocal row
            ttk.Label(sf, text=title, style="Section.TLabel").grid(
                row=row, column=0, columnspan=2, sticky="w", pady=(14, 2))
            row += 1

        def caption(text, col=0, padx=0):
            ttk.Label(sf, text=text, style="Caption.TLabel").grid(
                row=row, column=col, sticky="w", pady=(6, 2), padx=(padx, 0))

        def switch(text, var, cmd):
            nonlocal row
            ttk.Checkbutton(sf, text=text, variable=var, command=cmd,
                            style="Switch.TCheckbutton").grid(
                row=row, column=0, columnspan=2, sticky="w", pady=(4, 0))
            row += 1

        # -- Sound
        section(T["sec_sound"])
        caption(T["source"])
        row += 1
        self.source_var = tk.StringVar()
        self.source_box = ttk.Combobox(sf, textvariable=self.source_var,
                                       state="readonly",
                                       postcommand=self._fill_sources)
        self.source_box.grid(row=row, column=0, columnspan=2, sticky="ew")
        self.source_box.bind("<<ComboboxSelected>>", lambda _e: self._on_source())
        self._fill_sources()
        if s.get("source_app"):
            self.source_var.set(T["app_source"].format(s["source_app"]))
        elif s.get("source") and s["source"] in self._source_values:
            self.source_var.set(s["source"])
        else:
            self.source_var.set(T["default_source"])
        row += 1
        caption(T["eq"])
        row += 1
        eq_frame = ttk.Frame(sf)
        eq_frame.grid(row=row, column=0, columnspan=2, sticky="ew")
        eq_frame.columnconfigure(1, weight=1)
        saved_eq = s.get("eq", [0, 0, 0])
        self.eq_vars = []
        for i, key in enumerate(("eq_bass", "eq_mid", "eq_treble")):
            ttk.Label(eq_frame, text=T[key], style="Caption.TLabel", width=8).grid(
                row=i, column=0, sticky="w")
            var = tk.DoubleVar(value=float(saved_eq[i]))
            self.eq_vars.append(var)
            ttk.Scale(eq_frame, from_=-12, to=12, variable=var,
                      command=lambda _v, idx=i: self._on_eq(idx)).grid(
                row=i, column=1, sticky="ew", padx=(0, 8))
        ttk.Button(eq_frame, text=T["eq_flat"], style="Link.TButton",
                   command=self._eq_flat).grid(row=0, column=2, rowspan=3, sticky="n")
        row += 1
        caption(T["latency"])
        caption(T["step"], col=1, padx=12)
        row += 1
        self.latency_labels = []
        for ms in LATENCIES:
            key = "latency_low" if ms == LATENCIES[0] else (
                "latency_safe" if ms == LATENCIES[-1] else "latency_fmt")
            self.latency_labels.append(T[key].format(ms))
        saved = s.get("latency", 500)
        idx = LATENCIES.index(saved) if saved in LATENCIES else 1
        self.latency_var = tk.StringVar(value=self.latency_labels[idx])
        lat = ttk.Combobox(sf, textvariable=self.latency_var,
                           values=self.latency_labels, state="readonly")
        lat.grid(row=row, column=0, sticky="ew")
        lat.bind("<<ComboboxSelected>>", lambda _e: self._on_auto())  # saves + syncs engine
        self.step_var = tk.StringVar(value=str(s.get("volume_step", 5)))
        step_box = ttk.Combobox(sf, textvariable=self.step_var,
                                values=[str(x) for x in STEPS], state="readonly",
                                width=5)
        step_box.grid(row=row, column=1, sticky="w", padx=(12, 0))
        step_box.bind("<<ComboboxSelected>>", lambda _e: self._save())
        row += 1
        caption(T["gaming_latency"])
        row += 1
        self.gaming_labels = [
            T["gaming_unstable"].format(ms) if ms == 50 else
            T["latency_fmt"].format(ms) + (T["gaming_recommended"] if ms == 100 else "")
            for ms in GAMING_LATENCIES]
        g_saved = s.get("gaming_latency", 100)
        g_idx = GAMING_LATENCIES.index(g_saved) if g_saved in GAMING_LATENCIES else 1
        self.gaming_latency_var = tk.StringVar(value=self.gaming_labels[g_idx])
        g_box = ttk.Combobox(sf, textvariable=self.gaming_latency_var,
                             values=self.gaming_labels, state="readonly", width=10)
        g_box.grid(row=row, column=0, sticky="w")
        g_box.bind("<<ComboboxSelected>>", lambda _e: self._on_gaming())
        row += 1
        buttons = ttk.Frame(sf)
        buttons.grid(row=row, column=0, columnspan=2, sticky="w", pady=(8, 0))
        ttk.Button(buttons, text=T["linktest"], command=self.link_test).grid(
            row=0, column=0, padx=(0, 8))
        ttk.Button(buttons, text=T["calibrate"], command=self.calibrate).grid(
            row=0, column=1)
        row += 1

        # -- Automatic
        section(T["sec_auto"])
        self.auto_connect_var = tk.BooleanVar(value=s.get("auto_connect", False))
        switch(T["auto_connect"], self.auto_connect_var, self._on_auto)
        caption(T["auto_release"])
        row += 1
        self.release_labels = [T["release_never"]] + [
            T["release_min"].format(m) for m in RELEASE_MINUTES[1:]]
        rel = s.get("auto_release_min", 0)
        rel_idx = RELEASE_MINUTES.index(rel) if rel in RELEASE_MINUTES else 0
        self.release_var = tk.StringVar(value=self.release_labels[rel_idx])
        rel_box = ttk.Combobox(sf, textvariable=self.release_var,
                               values=self.release_labels, state="readonly", width=10)
        rel_box.grid(row=row, column=0, sticky="w")
        rel_box.bind("<<ComboboxSelected>>", lambda _e: self._on_auto())
        row += 1
        self.autoplay_var = tk.BooleanVar(value=s.get("autoplay", False))
        switch(T["autoplay"], self.autoplay_var, self._save)

        # -- Keys and remote
        section(T["sec_keys"])
        self.keys_var = tk.BooleanVar(value=s.get("volume_keys", True))
        self.ctrl_alt_var = tk.BooleanVar(value=s.get("ctrl_alt", False))
        self.remote_var = tk.BooleanVar(value=s.get("remote", True))
        self.nowplaying_var = tk.BooleanVar(value=s.get("nowplaying", True))
        switch(T["keys"], self.keys_var, self._on_keys_option)
        switch(T["ctrl_alt"], self.ctrl_alt_var, self._on_keys_option)
        switch(T["remote"], self.remote_var, self._on_extras_option)
        switch(T["nowplaying"], self.nowplaying_var, self._on_extras_option)

        # -- System
        section(T["sec_system"])
        self.mute_pc_var = tk.BooleanVar(value=s.get("mute_pc", True))
        switch(T["mute_pc"], self.mute_pc_var, self._on_mute_option)
        try:
            on_boot = winsys.autostart_enabled()
        except Exception:
            on_boot = False
        self.autostart_var = tk.BooleanVar(value=on_boot)
        switch(T["autostart"], self.autostart_var, self._on_autostart)
        ttk.Label(sf, text=f"Ondina {__version__}", style="Caption.TLabel").grid(
            row=row, column=0, columnspan=2, sticky="e", pady=(12, 0))

    def _fill_sources(self) -> None:
        values = [T["default_source"]] + self.engine.output_devices()
        try:
            apps = [name for _pid, name in winsys.audio_apps()]
        except Exception:
            apps = []
        saved_app = self.settings.get("source_app")
        if saved_app and saved_app not in apps:
            apps.append(saved_app)
        values += [T["app_source"].format(a) for a in apps]
        self._source_values = values
        self._app_by_label = {T["app_source"].format(a): a for a in apps}
        self.source_box.configure(values=values)

    def _rebuild_speakers(self) -> None:
        for child in self.speaker_frame.winfo_children():
            child.destroy()
        names = [r[0] for r in self.receivers]
        # Keep selected speakers that are not visible right now (e.g. off).
        for name in sorted(self.selected - set(names)):
            self.receivers.append((name, "", ""))
        self.speaker_vars = {}
        self.speaker_bars = {}
        self.speaker_frame.columnconfigure(0, weight=1)
        for i, (name, _addr, model) in enumerate(self.receivers):
            var = tk.BooleanVar(value=name in self.selected)
            self.speaker_vars[name] = var
            text = f"{name}   ·   {model}" if model else name
            ttk.Checkbutton(
                self.speaker_frame, text=text, variable=var,
                command=lambda n=name: self._on_speaker(n),
            ).grid(row=i, column=0, sticky="w", pady=1)
            bars = SignalBars(self.speaker_frame, self.theme)
            bars.grid(row=i, column=1, sticky="e", padx=(12, 2))
            tip = Tooltip(bars)
            self.speaker_bars[name] = (bars, tip)
            self._show_quality(name)

    # ---- link quality ----------------------------------------------------------

    @staticmethod
    def _quality_text(q: dict) -> str:
        bars = q.get("bars", -1)
        lines = [T[f"q_{bars}"]]
        if bars >= 0:
            loss = q.get("loss_pct")
            if not loss:
                lost = T["lt_lost_none"]
            else:
                lost = T["lt_lost_pct"].format(decimal(loss, 1))
            rtt = q.get("rtt_ms")
            worst = q.get("rtt_max_ms")
            lines.append(T["lt_detail"].format(
                lost, "-" if rtt is None else f"{rtt:.0f}",
                "-" if worst is None else f"{worst:.0f}"))
            reason = q.get("reason")
            if reason in ("loss", "rtt", "jitter"):
                lines.append(T[f"q_reason_{reason}"])
            lines.append(T["lt_suggest"].format(q.get("suggested_ms", 250)))
        return "\n".join(lines)

    def _show_quality(self, name: str) -> None:
        pair = self.speaker_bars.get(name)
        if not pair:
            return
        bars, tip = pair
        q = self.quality.get(name, {"bars": -1})
        bg = ttk.Style().lookup("TFrame", "background") or PALETTE[self.theme]["bg"]
        bars.set(q.get("bars", -1), self.theme, bg)
        tip.text = self._quality_text(q)

    def _apply_advice(self) -> None:
        if self.gaming_var.get():
            self.gaming_var.set(False)
            self._show_gaming_hint()
        if self._advice_ms:
            self._set_latency(self._advice_ms)
        self._advice_ms = None
        self.advice_button.grid_forget()

    def _set_latency(self, ms: int) -> None:
        if ms in LATENCIES:
            self.latency_var.set(self.latency_labels[LATENCIES.index(ms)])
            self._save()
            self._sync_auto()
            if self.engine.active:
                self.start()  # the delay is fixed when a stream starts

    def link_test(self) -> None:
        names = self._selected_names() or [r[0] for r in self.receivers]
        if not names:
            self._set_status(T["pick_first"])
            return
        dlg = tk.Toplevel(self.root)
        dlg.title(T["lt_title"])
        dlg.resizable(False, False)
        dlg.transient(self.root)
        title_bar(dlg, self.theme == "dark")
        f = ttk.Frame(dlg, padding=18)
        f.grid(sticky="nsew")
        f.columnconfigure(0, weight=1)
        ttk.Label(f, text=T["lt_intro"], wraplength=380, justify="left").grid(
            row=0, column=0, columnspan=2, sticky="w")
        deep_var = tk.BooleanVar(value=False)
        ttk.Checkbutton(f, text=T["lt_deep"], variable=deep_var,
                        style="Switch.TCheckbutton").grid(
            row=1, column=0, columnspan=2, sticky="w", pady=(10, 0))
        results = ttk.Frame(f)
        results.grid(row=2, column=0, columnspan=2, sticky="ew", pady=(12, 0))
        results.columnconfigure(1, weight=1)
        progress = ttk.Label(f, style="Caption.TLabel", wraplength=380)
        progress.grid(row=3, column=0, columnspan=2, sticky="w", pady=(8, 0))
        start_btn = ttk.Button(f, text=T["lt_start"], style="Accent.TButton")
        start_btn.grid(row=4, column=1, sticky="e", pady=(14, 0))
        ttk.Button(f, text=T["lt_close"], command=dlg.destroy).grid(
            row=4, column=0, sticky="e", pady=(14, 0), padx=(0, 8))

        def go():
            start_btn.state(["disabled"])
            for child in results.winfo_children():
                child.destroy()
            self.engine.link_test(names, deep_var.get())

        start_btn.configure(command=go)
        self._linktest_dialog = {"win": dlg, "results": results,
                                 "progress": progress, "start": start_btn}

    def _show_linktest(self, data: dict) -> None:
        d = self._linktest_dialog
        if not d or not d["win"].winfo_exists():
            return
        d["start"].state(["!disabled"])
        pc = data.get("pc", {})
        if pc.get("kind") == "wifi":
            text = T["lt_pc_wifi"].format(pc.get("ssid", ""), pc.get("signal", 0))
            if pc.get("signal", 100) < 50:
                text += T["lt_pc_wifi_weak"]
        else:
            text = T["lt_pc_eth"]
        d["progress"].configure(text=text)
        worst_suggest = 250
        bg = ttk.Style().lookup("TFrame", "background") or PALETTE[self.theme]["bg"]
        row = 0
        for name, res in data.get("speakers", {}).items():
            pad = (8 if row else 0, 0)
            bars = SignalBars(d["results"], self.theme)
            bars.grid(row=row, column=0, sticky="w", padx=(0, 8), pady=pad)
            ttk.Label(d["results"], text=name, style="Section.TLabel").grid(
                row=row, column=1, sticky="w", pady=pad)
            if "error" in res:
                bars.set(-1, self.theme, bg)
                body = T["lt_failed"].format(res["error"])
            else:
                q = res["quality"]
                bars.set(q["bars"], self.theme, bg)
                body = self._quality_text(q)
                worst_suggest = max(worst_suggest, q.get("suggested_ms", 250))
            ttk.Label(d["results"], text=body, style="Caption.TLabel",
                      justify="left", wraplength=340).grid(
                row=row + 1, column=1, sticky="w")
            row += 2
        if worst_suggest != self._latency_ms():
            def use(ms=worst_suggest):
                self._set_latency(ms)
                d["win"].destroy()

            ttk.Button(d["results"], text=T["lt_use"].format(worst_suggest),
                       style="Accent.TButton", command=use).grid(
                row=row, column=1, sticky="w", pady=(12, 0))

    def _set_status(self, text: str) -> None:
        self.status.configure(text=text)
        self._paint_dot()

    def _play_label(self, active: bool) -> str:
        return f"■   {T['stop']}" if active else f"▶   {T['play']}"

    def _settings_label(self) -> str:
        arrow = "▴" if self.settings_open else "▾"
        return f"{T['settings']}  {arrow}"

    def _toggle_settings(self) -> None:
        self.settings_open = not self.settings_open
        if self.settings_open:
            self.settings_frame.grid(row=7, column=0, sticky="ew")
        else:
            self.settings_frame.grid_forget()
        self.settings_button.configure(text=self._settings_label())

    def _paint_dot(self) -> None:
        p = PALETTE[self.theme]
        state = self.engine.state
        color = {"playing": p["ok"], "connecting": p["warn"],
                 "waiting": p["warn"]}.get(state, p["muted"])
        if self._last_error and state == "idle":
            color = p["err"]
        self.dot.configure(bg=ttk.Style().lookup("TFrame", "background") or p["bg"])
        self.dot.delete("all")
        self.dot.create_oval(1, 1, 9, 9, fill=color, outline=color)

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

    # ---- settings -----------------------------------------------------------

    def _latency_ms(self) -> int:
        try:
            return LATENCIES[self.latency_labels.index(self.latency_var.get())]
        except ValueError:
            return 500

    def _gaming_latency_ms(self) -> int:
        try:
            return GAMING_LATENCIES[self.gaming_labels.index(self.gaming_latency_var.get())]
        except (ValueError, AttributeError):
            return 100

    def _show_gaming_hint(self) -> None:
        total = (GAMING_PC_MS + self._gaming_latency_ms() + RENDER_MS) / 1000
        self.gaming_hint.configure(
            text=T["gaming_hint"].format(seconds(total)) if self.gaming_var.get() else "")

    def _on_gaming(self) -> None:
        self._show_gaming_hint()
        self._save()
        self._sync_auto()
        if self.engine.active:
            self.start()  # buffers are fixed when a stream starts
        self.icon.update_menu()

    def toggle_gaming(self) -> None:
        self.gaming_var.set(not self.gaming_var.get())
        self._on_gaming()

    # ---- per-speaker settings ------------------------------------------------

    def _profile_values(self) -> dict:
        return {
            "latency": self._latency_ms(),
            "volume": round(self.volume_var.get()),
            "eq": list(self._eq_values()),
            "gaming": bool(self.gaming_var.get()),
            "gaming_latency": self._gaming_latency_ms(),
        }

    def _apply_profile(self, name: str) -> bool:
        """Show the settings remembered for this speaker; False if it has none."""
        profile = self.settings.get("devices", {}).get(name)
        if not profile:
            return False
        lat = profile.get("latency", 500)
        if lat in LATENCIES:
            self.latency_var.set(self.latency_labels[LATENCIES.index(lat)])
        g_lat = profile.get("gaming_latency", 100)
        if g_lat in GAMING_LATENCIES:
            self.gaming_latency_var.set(self.gaming_labels[GAMING_LATENCIES.index(g_lat)])
        self.gaming_var.set(bool(profile.get("gaming", False)))
        self.volume_var.set(float(profile.get("volume", 10)))
        for var, value in zip(self.eq_vars, profile.get("eq", [0, 0, 0])):
            var.set(float(value))
        self._show_volume()
        self._show_gaming_hint()
        return True

    def _eq_values(self) -> tuple:
        return tuple(round(v.get(), 1) for v in self.eq_vars)

    def _on_eq(self, _idx: int) -> None:
        # Slider moved: apply at once, save once the user lets go (debounced).
        eq = self._eq_values()
        self.engine.set_eq(*eq)
        if getattr(self, "_eq_job", None):
            self.root.after_cancel(self._eq_job)
        self._eq_job = self.root.after(400, self._save)

    def _eq_flat(self) -> None:
        for v in self.eq_vars:
            v.set(0.0)
        self.engine.set_eq(0.0, 0.0, 0.0)
        self._save()

    def _release_min(self) -> int:
        try:
            return RELEASE_MINUTES[self.release_labels.index(self.release_var.get())]
        except ValueError:
            return 0

    def _source(self) -> Source:
        label = self.source_var.get()
        app = self._app_by_label.get(label)
        if app:
            return Source(process_name=app)
        if label == T["default_source"] or not label:
            return Source()
        return Source(device=label)

    def _step(self) -> int:
        try:
            return int(self.step_var.get())
        except ValueError:
            return 5

    def _selected_names(self) -> list[str]:
        order = [r[0] for r in self.receivers]
        return [n for n in order if n in self.selected] + sorted(
            self.selected - set(order))

    def _engine_settings(self) -> Settings:
        gaming = self.gaming_var.get()
        return Settings(
            eq=self._eq_values(),
            receivers=self._selected_names(),
            latency_ms=self._gaming_latency_ms() if gaming else self._latency_ms(),
            gaming=gaming,
            volume=round(self.volume_var.get()),
            source=self._source(),
            credentials=dict(self.settings.get("credentials", {})),
        )

    def _save(self) -> None:
        src = self._source()
        self.settings.update(
            receivers=self._selected_names(),
            source=src.device or "",
            source_app=src.process_name or "",
            latency=self._latency_ms(),
            volume=round(self.volume_var.get()),
            autoplay=self.autoplay_var.get(),
            auto_connect=self.auto_connect_var.get(),
            auto_release_min=self._release_min(),
            mute_pc=self.mute_pc_var.get(),
            volume_keys=self.keys_var.get(),
            ctrl_alt=self.ctrl_alt_var.get(),
            volume_step=self._step(),
            remote=self.remote_var.get(),
            nowplaying=self.nowplaying_var.get(),
            gaming=self.gaming_var.get(),
            gaming_latency=self._gaming_latency_ms(),
            eq=list(self._eq_values()),
        )
        names = self._selected_names()
        if len(names) == 1:
            self.settings.setdefault("devices", {})[names[0]] = self._profile_values()
        if self.pc_mute.active:
            self.settings["muted_device_id"] = self.pc_mute.device_id
        else:
            self.settings.pop("muted_device_id", None)
        _save_settings(self.settings)

    def _sync_auto(self) -> None:
        self.engine.set_auto(
            self._engine_settings(), self.auto_connect_var.get(), self._release_min()
        )

    def _on_auto(self) -> None:
        self._save()
        self._sync_auto()

    def _on_source(self) -> None:
        self._save()
        self._sync_auto()
        if self.engine.active:
            self.start()  # restart with the new capture

    def _on_speaker(self, name: str) -> None:
        if self.speaker_vars[name].get():
            self.selected.add(name)
        else:
            self.selected.discard(name)
        if len(self.selected) == 1:
            # Show that speaker's own settings. Applied before _save, so the
            # previous speaker's values are not written into this one.
            self._apply_profile(next(iter(self.selected)))
        self._save()
        self._sync_auto()
        if self.engine.active:
            if self.selected:
                self.start()
            else:
                self.engine.stop()
        self.icon.update_menu()

    def _on_mute_option(self) -> None:
        self._apply_pc_mute()
        self._save()

    def _on_keys_option(self) -> None:
        self.keys.ctrl_alt = self.ctrl_alt_var.get()
        self.keys.active = self.playing and self.keys_var.get()
        self._save()

    def _on_extras_option(self) -> None:
        self._save()
        self._apply_extras()

    def _on_autostart(self) -> None:
        try:
            winsys.set_autostart(self.autostart_var.get())
        except Exception as ex:
            self.autostart_var.set(not self.autostart_var.get())
            self._set_status(T["autostart_failed"].format(ex))

    def _apply_pc_mute(self) -> None:
        """Mute the PC output while playing (if wanted), else restore it."""
        try:
            if self.playing and self.mute_pc_var.get():
                self.pc_mute.mute(self._source().device)
            else:
                self.pc_mute.restore()
        except Exception as ex:
            self._set_status(T["mute_failed"].format(ex))
        self._save()

    def _apply_extras(self) -> None:
        """Start or stop the speaker remote and the song-title forwarder."""
        want_remote = self.playing and self.remote_var.get()
        if want_remote and not self._remote_on:
            from .remote import RemoteControlServer

            if self._remote is None:
                self._remote = RemoteControlServer(
                    lambda cmd: self.events.put(("remote", cmd)))
            self.engine.run(self._remote.start())
            self._remote_on = True
        elif not want_remote and self._remote_on:
            self.engine.run(self._remote.stop())
            self._remote_on = False

        want_title = self.playing and self.nowplaying_var.get()
        if want_title and self._nowplaying_job is None:
            from .nowplaying import watch

            async def forward(track):
                await self.engine._set_metadata(*track)

            self._nowplaying_job = self.engine.run(watch(forward))
        elif not want_title and self._nowplaying_job is not None:
            self._nowplaying_job.cancel()
            self._nowplaying_job = None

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
        if not self.selected:
            self._set_status(T["pick_first"])
            self.show()
            return
        self._unmuted_volume = None
        self._save()
        self.engine.play(self._engine_settings())

    def toggle_speaker(self, name: str) -> None:
        var = self.speaker_vars.get(name)
        if var is None:
            return
        var.set(not var.get())
        self._on_speaker(name)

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

    def _active_names(self) -> str:
        names = [n for n, st in self.link_states.items() if st == "playing"]
        return ", ".join(names or self._selected_names()) or "Ondina"

    def on_key(self, action: str) -> None:
        if action == "up":
            self.nudge_volume(self._step())
        elif action == "down":
            self.nudge_volume(-self._step())
        elif action == "mute":
            self.toggle_speaker_mute()
        self.overlay.show(self._active_names(), self.volume_var.get(),
                          self._unmuted_volume is not None)

    def on_remote(self, command: str) -> None:
        if command in ("volumeup", "volumedown", "mute"):
            self.on_key({"volumeup": "up", "volumedown": "down"}.get(command, "mute"))
        else:
            winsys.press_media_key(command)

    def calibrate(self) -> None:
        names = self._selected_names()
        if not names:
            self._set_status(T["pick_first"])
            return
        from .calibrate import list_microphones

        target = names[0]
        dlg = tk.Toplevel(self.root)
        dlg.title(T["cal_title"])
        dlg.resizable(False, False)
        dlg.transient(self.root)
        title_bar(dlg, self.theme == "dark")
        f = ttk.Frame(dlg, padding=18)
        f.grid(sticky="nsew")
        ttk.Label(f, text=T["cal_intro"].format(target), wraplength=340,
                  justify="left").grid(row=0, column=0, columnspan=2, sticky="w")
        ttk.Label(f, text=T["cal_mic"], style="Caption.TLabel").grid(
            row=1, column=0, columnspan=2, sticky="w", pady=(12, 2))
        try:
            mics = list_microphones()
        except Exception:
            mics = []
        mic_var = tk.StringVar(value=T["cal_default_mic"])
        ttk.Combobox(f, textvariable=mic_var, values=[T["cal_default_mic"]] + mics,
                     state="readonly", width=40).grid(row=2, column=0, columnspan=2,
                                                      sticky="ew")

        def go():
            mic = None if mic_var.get() == T["cal_default_mic"] else mic_var.get()
            dlg.destroy()
            self._set_status(T["cal_running"])
            self.engine.calibrate(target, mic, round(self.volume_var.get()))

        ttk.Button(f, text=T["cal_cancel"], command=dlg.destroy).grid(
            row=3, column=0, sticky="e", pady=(16, 0), padx=(0, 8))
        ttk.Button(f, text=T["cal_start"], style="Accent.TButton", command=go).grid(
            row=3, column=1, sticky="e", pady=(16, 0))
        f.columnconfigure(0, weight=1)

    def _ask_pairing(self, name: str) -> None:
        if not messagebox.askyesno(T["pair_title"], T["pair_ask"].format(name),
                                   parent=self.root):
            return
        fut = self.engine.begin_pairing(name)
        fut.add_done_callback(
            lambda f: self.events.put(("pair_ready", name))
            if not f.exception() else None)

    def _ask_pin(self, name: str) -> None:
        pin = simpledialog.askstring(T["pair_title"], T["pair_pin"].format(name),
                                     parent=self.root)
        if pin and pin.strip().isdigit():
            self.engine.finish_pairing(name, pin.strip())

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
        self.playing = False
        self._apply_extras()
        self.engine.shutdown()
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

    def _handle(self, ev: str, data) -> None:  # noqa: C901 - a plain dispatcher
        if ev == "theme":
            theme = "dark" if str(data).lower() == "dark" else "light"
            if theme != self.theme:
                self._apply_theme(theme)
        elif ev == "key":
            if self.playing:
                self.on_key(data)
        elif ev == "remote":
            if self.playing:
                self.on_remote(data)
        elif ev == "receivers":
            self.receivers = list(data)
            self._rebuild_speakers()
            if not self.engine.active:
                self._set_status(
                    T["found"].format(len(data)) if data else T["none_found"])
            self.icon.update_menu()
            if not self._autoplay_done:
                self._autoplay_done = True
                self._sync_auto()
                if self.autoplay_var.get() and self.selected and not self.engine.active:
                    self.start()
        elif ev == "state":
            state = data["state"]
            self.link_states = data["receivers"]
            for name in list(self.quality):
                if name not in self.link_states:
                    del self.quality[name]
                    self._show_quality(name)
            names = ", ".join(data["receivers"]) or ", ".join(self._selected_names())
            self.playing = state == "playing"
            self.play_button.configure(text=self._play_label(state != "idle"))
            if state == "connecting":
                self._last_error = None
                self._set_status(T["connecting"].format(names))
            elif state == "waiting":
                self._set_status(T["waiting"].format(names, data["retry_in"]))
            elif state == "idle":
                # Keep the reason on screen if the stream ended on its own.
                self._set_status(self._last_error or T["idle"])
            self._apply_pc_mute()
            self._apply_extras()
            self.keys.active = self.playing and self.keys_var.get()
            self.icon.icon = make_icon(self.playing)
            self.icon.title = f"Ondina · {self._active_names()}" if self.playing \
                else "Ondina"
            self.icon.update_menu()
        elif ev == "stats" and self.playing:
            total = (data["pc_ms"] + data["receiver_ms"] + RENDER_MS) / 1000
            self._set_status(T["playing"].format(self._active_names(), seconds(total)))
        elif ev == "volume":
            if self._unmuted_volume is None:
                self.volume_var.set(data)
            self._show_volume()
        elif ev == "auto":
            self._set_status(T["auto_connected" if data == "connect"
                               else "auto_released"])
        elif ev == "pairing":
            self._ask_pairing(data)
        elif ev == "pair_ready":
            self._ask_pin(data)
        elif ev == "paired":
            name, creds = data
            self.settings.setdefault("credentials", {})[name] = creds
            _save_settings(self.settings)
            self._set_status(T["paired"].format(name))
            self.start()
        elif ev == "quality":
            name, q = data
            self.quality[name] = q
            self._show_quality(name)
        elif ev == "advice":
            name, ms, _q = data
            self._advice_ms = ms
            if self.gaming_var.get():
                msg = T["gaming_weak"].format(name)
                label = T["gaming_off"]
            else:
                msg = T["advice"].format(name, ms)
                label = T["use_ms"].format(ms)
            self._set_status(msg)
            self.advice_button.configure(text=label)
            self.advice_button.grid(row=1, column=1, sticky="w", pady=(2, 0))
            if not self.root.winfo_viewable():
                try:
                    self.icon.notify(msg, "Ondina")
                except Exception:
                    pass
        elif ev == "linktest_progress":
            d = self._linktest_dialog
            if d and d["win"].winfo_exists():
                d["progress"].configure(text=T["lt_running"].format(data))
        elif ev == "linktest":
            self._show_linktest(data)
        elif ev == "calibration":
            results = data["results"]
            if not results:
                messagebox.showwarning(T["cal_title"], T["cal_failed"],
                                       parent=self.root)
            else:
                pc_ms = GAMING_PC_MS if self.gaming_var.get() else PC_PART_MS
                total = (statistics.median(results) + pc_ms) / 1000
                messagebox.showinfo(
                    T["cal_title"],
                    T["cal_result"].format(seconds(total), len(results)),
                    parent=self.root)
            self._set_status(T["idle"])
        elif ev == "error":
            code, name = data
            if code in ("receiver_closed", "receiver_lost", "pairing_failed"):
                msg = T[code].format(name)
            elif name:
                msg = T["error_on"].format(name, code)
            else:
                msg = T["error"].format(code)
            self._set_status(msg)
            self._last_error = msg
            self._paint_dot()
            if code == "receiver_closed" and not self.root.winfo_viewable():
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
            names = ", ".join(self._selected_names())
            return T["play_on"].format(names) if names else T["play"]

        def toggler(n):
            # pystray decides how to call an action from its argument count, so
            # the closure must take no arguments (no default-arg tricks).
            return lambda: self._later(self.toggle_speaker, n)

        def is_selected(n):
            return lambda _item: n in self.selected

        def speaker_items():
            for name, _addr, _model in self.receivers:
                yield pystray.MenuItem(name, toggler(name), checked=is_selected(name))

        return pystray.Menu(
            pystray.MenuItem(T["show"], lambda: self._later(self.show), default=True),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem(play_text, lambda: self._later(self.toggle)),
            pystray.MenuItem(T["choose"], pystray.Menu(speaker_items)),
            pystray.MenuItem(T["gaming"].split("  ")[-1],
                             lambda: self._later(self.toggle_gaming),
                             checked=lambda _item: self.gaming_var.get()),
            pystray.MenuItem(
                T["vol_up"], lambda: self._later(self.nudge_volume, self._step())),
            pystray.MenuItem(
                T["vol_down"], lambda: self._later(self.nudge_volume, -self._step())),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem(T["quit"], lambda: self._later(self.quit)),
        )

    def run(self, start_hidden: bool = False) -> None:
        if start_hidden:
            self.root.withdraw()
        self.root.mainloop()


def selftest() -> int:
    """Check that every part loads (used on the packaged exe and in CI).

    Opens no window, plays nothing and connects to nothing. Prints one line
    per check and returns the number of failures.
    """
    import asyncio
    import importlib

    failures = 0

    def check(label, fn):
        nonlocal failures
        try:
            result = fn()
            print(f"ok    {label}{'' if result is None else ': ' + str(result)}")
        except Exception as ex:  # report and carry on
            failures += 1
            print(f"FAIL  {label}: {type(ex).__name__}: {ex}")

    for mod in ("pyatv", "miniaudio", "pystray", "pycaw.utils", "sv_ttk",
                "darkdetect", "zeroconf", "aiohttp", "ondina.engine",
                "ondina.remote", "ondina.nowplaying", "ondina.calibrate",
                "winrt.windows.media.control"):
        check(f"import {mod}", lambda m=mod: importlib.import_module(m) and None)

    def theme():
        import sv_ttk

        root = tk.Tk()
        root.withdraw()
        sv_ttk.set_theme("dark")
        root.destroy()

    check("window theme", theme)
    check("output devices", lambda: len(Engine.output_devices()))
    check("windows media session", lambda: asyncio.run(
        importlib.import_module("ondina.nowplaying").current_track()) and "found")
    check("autostart command", winsys.autostart_command)
    print("selftest:", "passed" if not failures else f"{failures} failed")
    return failures


def main(argv=None) -> int:
    args = argv if argv is not None else sys.argv[1:]
    if "--selftest" in args:
        if getattr(sys, "frozen", False) and sys.stdout is None:
            # Windowed exe has no console: write the report next to it.
            log = Path(sys.executable).with_name("selftest.log")
            sys.stdout = sys.stderr = open(log, "w", encoding="utf-8")
        return selftest()
    App().run(start_hidden="--hidden" in args)
    return 0


if __name__ == "__main__":
    sys.exit(main())
