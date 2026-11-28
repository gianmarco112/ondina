"""Theme, icon and small custom widgets for the window."""

from __future__ import annotations

import tkinter as tk

from PIL import Image, ImageDraw

from .i18n import T

PALETTE = {
    "dark": {"bg": "#1c1c1c", "card": "#2b2b2b", "text": "#ffffff",
             "muted": "#9d9d9d", "track": "#454545", "accent": "#4cc2ff",
             "ok": "#6ccb5f", "warn": "#fce100", "err": "#ff99a4"},
    "light": {"bg": "#fafafa", "card": "#ffffff", "text": "#1a1a1a",
              "muted": "#5f5f5f", "track": "#d6d6d6", "accent": "#005fb8",
              "ok": "#0f7b0f", "warn": "#9d5d00", "err": "#c42b1c"},
}


def system_theme() -> str:
    try:
        import darkdetect

        return "dark" if (darkdetect.theme() or "").lower() == "dark" else "light"
    except Exception:
        return "light"


def title_bar(win: tk.Misc, dark: bool) -> None:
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


def round_rect(c: tk.Canvas, x0, y0, x1, y1, r, **kw):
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
        round_rect(c, 1, 1, self.W - 1, self.H - 1, 14, fill=p["card"],
                   outline=p["track"])
        glyph = "\U0001F507" if muted or volume == 0 else "\U0001F50A"
        c.create_text(24, self.H // 2, text=glyph, fill=p["text"],
                      font=("Segoe UI Emoji", 15))
        if len(name) > 30:
            name = name[:29] + "…"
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


class SignalBars(tk.Canvas):
    """Three bars like a phone's signal icon: -1 unknown, 0 poor ... 3 good."""

    W, H = 22, 14

    def __init__(self, master, theme: str) -> None:
        super().__init__(master, width=self.W, height=self.H, highlightthickness=0, bd=0)
        self.theme = theme
        self.level = -1

    def set(self, level: int, theme: str | None = None, bg: str | None = None) -> None:
        self.level = level
        if theme:
            self.theme = theme
        p = PALETTE[self.theme]
        if bg:
            self.configure(bg=bg)
        color = {3: p["ok"], 2: p["ok"], 1: p["warn"], 0: p["err"]}.get(level)
        self.delete("all")
        for i in range(3):
            x0 = 2 + i * 7
            top = self.H - 4 - i * 4
            lit = color is not None and (i < max(level, 1))
            self.create_rectangle(x0, top, x0 + 4, self.H - 1,
                                  fill=color if lit else p["track"], width=0)


class Tooltip:
    """Small text box shown while the pointer is over a widget."""

    def __init__(self, widget: tk.Widget, text: str = "") -> None:
        self.widget, self.text, self.tip = widget, text, None
        widget.bind("<Enter>", self._show, add="+")
        widget.bind("<Leave>", self._hide, add="+")

    def _show(self, _event=None) -> None:
        if not self.text or self.tip is not None:
            return
        self.tip = tk.Toplevel(self.widget)
        self.tip.overrideredirect(True)
        self.tip.attributes("-topmost", True)
        x = self.widget.winfo_rootx() + self.widget.winfo_width() + 6
        y = self.widget.winfo_rooty() - 4
        self.tip.geometry(f"+{x}+{y}")
        tk.Label(self.tip, text=self.text, justify="left", bg="#2b2b2b", fg="#ffffff",
                 padx=8, pady=5, font=("Segoe UI", 9)).pack()

    def _hide(self, _event=None) -> None:
        if self.tip is not None:
            self.tip.destroy()
            self.tip = None
