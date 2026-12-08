"""The desktop application: paste AO3 links, get stories onto the PSP.

Layout
    top    the app's tile and name, and whether a PSP is there to send to
    left   "Add stories"  - paste links / import saved HTML, options
           "Activity"     - progress and the log
    right  "Library"      - downloaded stories and catalogs
           "Your PSP"     - sending them to a memory stick, and fetching the
                            stories that were asked for on the PSP

The window wears Raven Suite's look (the hub's src/theme.css): ink surfaces,
and for the main actions the colour this app has in the hub.

All network and disk work happens on a worker thread; the UI thread only
drains a queue of events, so the window never freezes while AO3 makes us wait.
"""

from __future__ import annotations

import json
import math
import os
import queue
import sys
import threading
import time
import tkinter as tk
import tkinter.font as tkfont
from pathlib import Path
from tkinter import filedialog, messagebox
from typing import Callable, Optional

import customtkinter as ctk

from . import __version__
from .ao3 import AO3Error, AdultContentError, WorkNotFoundError
from .bundle import BundleOptions
from .catalog import DEFAULT_PAGES, WORKS_PER_PAGE, CatalogInfo, CatalogResult, list_catalogs
from .fetch import CancelledError, Fetcher
from .library import (ReaderDownloadError, Request, Story, delete_catalog, delete_story,
                      download_reader, downloaded_reader, find_eboot, find_memory_sticks,
                      install_reader, list_stories, read_requests, remove_request,
                      resolve_books_dir, send_catalog, send_to_psp)
from .paths import CHECKOUT, FROZEN, ICON, default_library, downloads_root, settings_dir
from .pipeline import Job, parse_inputs, run_job

APP_NAME = "PSP-Journal"
TAGLINE = "Download stories from Archive of Our Own and read them on your PSP"

# How much of a listing a catalog takes: AO3 shows twenty works to a page,
# and every page is one request.
CATALOG_PAGES = (1, 2, 5, 10, 25)


# ---------------------------------------------------------------------------
# the look
# ---------------------------------------------------------------------------

def _rgb(color: str) -> tuple[int, int, int]:
    return int(color[1:3], 16), int(color[3:5], 16), int(color[5:7], 16)


def _over(under: str, top: str, part: float) -> str:
    """``top`` laid over ``under`` at ``part`` opacity: Tk has no see-through colours."""
    return "#%02x%02x%02x" % tuple(round(u + (t - u) * part) for u, t in zip(_rgb(under), _rgb(top)))


# Raven Suite's colours.  Ink, from the window up to raised surfaces:
INK0, INK1, INK2, INK3, INK4 = "#07080c", "#0b0d13", "#10131b", "#161a24", "#1e2330"
TEXT, TEXT2, TEXT3 = "#eef0f6", "#adb3c4", "#7d8498"
OK, WARN, DANGER = "#3ddc97", "#f5b942", "#f4777a"
ACCENT = "#f0716a"                              # this app's colour in the hub
ACCENT_HOVER = "#ff7c75"                        # (the hub brightens it by a tenth)

PAGE = INK1
SURFACE = _over(INK2, "#ffffff", 0.02)          # cards and panels
LINE = _over(SURFACE, "#ffffff", 0.07)          # hairlines
LINE2 = _over(SURFACE, "#ffffff", 0.13)         # the outline of things to press
FIELD = INK1                                    # where text is typed or listed
GHOST = _over(SURFACE, "#ffffff", 0.03)
GHOST_HOVER = _over(SURFACE, "#ffffff", 0.08)
TINT = _over(SURFACE, ACCENT, 0.10)             # a notice in the app's colour
TINT_HOVER = _over(SURFACE, ACCENT, 0.17)
TINT_LINE = _over(SURFACE, ACCENT, 0.40)

HERO_HEIGHT = 104                               # the band at the top, before scaling
TILE = 60                                       # ... and the app's tile in it
TILE_SIZES = (60, 75, 90, 105, 120, 150, 180)   # assets/tile-N.png (tools/make_art.py)


class Look:
    """Typefaces and the widgets that recur, so every panel is cut from the same cloth."""

    def __init__(self, root: tk.Misc) -> None:
        have = set(tkfont.families(root))

        def pick(*names: str) -> Optional[str]:
            return next((name for name in names if name in have), None)

        # the hub's faces where Windows has them; (Tk shortens long family names)
        self._text = pick("Segoe UI Variable Text", "Segoe UI")
        self._strong = pick("Segoe UI Variable Text Semibold", "Segoe UI Semibold")
        self._display = pick("Segoe UI Variable Display Semib", "Segoe UI Semibold")
        self.display_family = self._display or self._text

    def text(self, size: int = 13) -> ctk.CTkFont:
        return ctk.CTkFont(family=self._text, size=size) if self._text else ctk.CTkFont(size=size)

    def strong(self, size: int = 13) -> ctk.CTkFont:
        if self._strong:
            return ctk.CTkFont(family=self._strong, size=size)
        return ctk.CTkFont(size=size, weight="bold")

    def display(self, size: int) -> ctk.CTkFont:
        if self._display:
            return ctk.CTkFont(family=self._display, size=size)
        return ctk.CTkFont(size=size, weight="bold")

    def button(self, parent, text: str, command: Callable[[], None], kind: str = "ghost",
               small: bool = False, width: int = 0) -> ctk.CTkButton:
        """A button of one of the hub's kinds: primary, ghost, quiet, or tint (a notice to press)."""
        height, radius, size = (30, 8, 12) if small else (36, 10, 13)
        common = dict(text=text, command=command, height=height, corner_radius=radius,
                      width=width or 0, font=self.strong(size), text_color_disabled=TEXT3)
        if kind == "primary":
            button = ctk.CTkButton(parent, fg_color=ACCENT, hover_color=ACCENT_HOVER,
                                   text_color=INK0, **common)
        elif kind == "tint":
            button = ctk.CTkButton(parent, fg_color=TINT, hover_color=TINT_HOVER, text_color=ACCENT,
                                   border_width=1, border_color=TINT_LINE, **common)
        elif kind == "quiet":
            button = ctk.CTkButton(parent, fg_color="transparent", hover_color=GHOST_HOVER,
                                   text_color=TEXT2, **common)
        else:
            button = ctk.CTkButton(parent, fg_color=GHOST, hover_color=GHOST_HOVER, text_color=TEXT,
                                   border_width=1, border_color=LINE2, **common)
        button.kind = kind
        return button

    def section(self, parent, text: str) -> ctk.CTkLabel:
        """A section's small, spaced-out heading."""
        return ctk.CTkLabel(parent, text=" ".join(text.upper()), text_color=TEXT3,
                            font=self.strong(11), anchor="w", height=24)

    def surface(self, parent) -> ctk.CTkFrame:
        """A card: something that sits on the page."""
        return ctk.CTkFrame(parent, fg_color=SURFACE, corner_radius=16, border_width=1,
                            border_color=LINE)

    def rule(self, parent) -> ctk.CTkFrame:
        return ctk.CTkFrame(parent, height=1, fg_color=LINE, corner_radius=0)

    def menu(self, parent, values: list[str], command: Callable[[str], None], **options) -> ctk.CTkOptionMenu:
        return ctk.CTkOptionMenu(
            parent, values=values, command=command, corner_radius=8, font=self.text(13),
            dropdown_font=self.text(13), fg_color=INK4, button_color=INK4,
            button_hover_color=_over(INK4, "#ffffff", 0.08), text_color=TEXT,
            dropdown_fg_color=INK3, dropdown_hover_color=INK4, dropdown_text_color=TEXT, **options)


def _enable(button: ctk.CTkButton, enabled: bool) -> None:
    """Enable or disable a button and make the difference visible."""
    button.configure(state="normal" if enabled else "disabled")
    kind = getattr(button, "kind", "ghost")
    if kind == "primary":
        button.configure(fg_color=ACCENT if enabled else INK4)
    elif kind == "tint":
        button.configure(fg_color=TINT if enabled else SURFACE,
                         border_color=TINT_LINE if enabled else LINE)
    elif kind == "ghost":
        button.configure(border_color=LINE2 if enabled else LINE)


def _aura(root: tk.Misc, width: int, height: int) -> tk.PhotoImage:
    """The app's colour as light from the top of the window, as on its page in the hub."""
    step = 4                                    # drawn small and enlarged: it is all soft
    w, h = max(1, width // step), max(1, height // step)
    under, light = _rgb(PAGE), _rgb(ACCENT)
    rows = []
    for y in range(h):
        row = []
        for x in range(w):
            # 1.0 on an ellipse around a point on the top edge; the light is gone at 0.7
            away = math.hypot((x + 0.5 - 0.2 * w) / (0.8 * w), (y + 0.5) * 0.7 / h)
            part = 0.2 * max(0.0, 1 - away / 0.7)
            row.append("#%02x%02x%02x" % tuple(round(u + (c - u) * part) for u, c in zip(under, light)))
        rows.append("{" + " ".join(row) + "}")
    small = tk.PhotoImage(master=root, width=w, height=h)
    small.put(" ".join(rows))
    return small.zoom(step)


# ---------------------------------------------------------------------------
# settings
# ---------------------------------------------------------------------------

def _settings_path() -> Path:
    return settings_dir() / "settings.json"


class Settings:
    """Small JSON-backed preferences store."""

    DEFAULTS = {
        "output_dir": "",
        "psp_dir": "",
        "include_notes": True,
        "ascii_punctuation": False,
        "allow_adult": False,
        "auto_send": False,
        "catalog_pages": DEFAULT_PAGES,
    }

    def __init__(self, path: Optional[Path] = None) -> None:
        self.path = path or _settings_path()
        self.data = dict(self.DEFAULTS)
        try:
            loaded = json.loads(self.path.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                self.data.update({k: v for k, v in loaded.items() if k in self.DEFAULTS})
        except (OSError, ValueError):
            pass

    def __getitem__(self, key: str):
        return self.data[key]

    def __setitem__(self, key: str, value) -> None:
        if self.data.get(key) != value:
            self.data[key] = value
            self.save()

    def save(self) -> None:
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self.path.write_text(json.dumps(self.data, indent=2), encoding="utf-8")
        except OSError:
            pass                      # preferences are a convenience, never fatal


# ---------------------------------------------------------------------------
# widgets
# ---------------------------------------------------------------------------

class LibraryRow(ctk.CTkFrame):
    """One story or catalog in the library list."""

    def __init__(self, master, look: Look, item, title: str, lines: list[str], on_send: Callable,
                 on_delete: Callable, can_send: bool, first: bool) -> None:
        super().__init__(master, fg_color="transparent", corner_radius=0)
        self.item = item
        self.grid_columnconfigure(0, weight=1)
        if not first:                               # a hairline between rows, as in the hub's lists
            look.rule(self).grid(row=0, column=0, columnspan=3, sticky="ew", padx=6)

        heading = ctk.CTkLabel(self, text=title, anchor="w", justify="left", text_color=TEXT,
                               font=look.strong(14), wraplength=300)
        heading.grid(row=1, column=0, sticky="ew", padx=(12, 8), pady=(10, 0))
        self._labels = [heading]
        for number, line in enumerate(lines, 1):
            last = number == len(lines)             # the last line is the small print
            label = ctk.CTkLabel(self, text=line, anchor="w", justify="left", height=18,
                                 text_color=TEXT3 if last else TEXT2, font=look.text(12),
                                 wraplength=300)
            label.grid(row=number + 1, column=0, sticky="ew", padx=(12, 8), pady=(0, 10 if last else 0))
            self._labels.append(label)

        self.send_button = look.button(self, "Send to PSP", lambda: on_send(item), kind="primary",
                                       small=True, width=96)
        _enable(self.send_button, can_send)
        self.send_button.grid(row=1, column=1, rowspan=len(lines) + 1, padx=(0, 4))
        remove = look.button(self, "Remove", lambda: on_delete(item), kind="quiet", small=True, width=70)
        remove.grid(row=1, column=2, rowspan=len(lines) + 1, padx=(0, 8))

    def set_wrap(self, width: int) -> None:
        for label in self._labels:
            label.configure(wraplength=max(120, width))


def _story_lines(story: Story) -> list[str]:
    bits = [f"{story.chapters} chapter{'s' if story.chapters != 1 else ''}", f"{story.words:,} words"]
    if story.status:
        bits.append(story.status)
    return ["by " + (story.author or "Anonymous"), "  ·  ".join(bits)]


def _catalog_lines(info: CatalogInfo) -> list[str]:
    works = f"{info.works:,} work{'s' if info.works != 1 else ''}"
    if info.total > info.works:
        works = f"{info.works:,} of {info.total:,} works"
    return ["Catalog to browse on the PSP", "  ·  ".join([works] + ([info.updated] if info.updated else []))]


def _stories(count: int) -> str:
    return f"{count} stor{'y' if count == 1 else 'ies'}"


def _pages_label(pages: int) -> str:
    return f"{pages * WORKS_PER_PAGE} works"


# ---------------------------------------------------------------------------
# the application
# ---------------------------------------------------------------------------

class App(ctk.CTk):
    def __init__(self, output_dir: Optional[Path] = None, settings: Optional[Settings] = None) -> None:
        self.settings = settings or Settings()
        ctk.set_appearance_mode("dark")             # Raven Suite is ink, by day as by night
        super().__init__(fg_color=PAGE)
        self.look = Look(self)

        if output_dir is not None and not self.settings["output_dir"]:
            self.settings["output_dir"] = str(output_dir)
        self.output_dir = Path(self.settings["output_dir"] or default_library())

        self.title(APP_NAME)
        if sys.platform == "win32" and ICON.is_file():
            try:
                self.iconbitmap(str(ICON))          # title bar and taskbar
            except tk.TclError:
                pass
        self.geometry("1080x740")
        self.minsize(980, 640)

        self._events: queue.Queue = queue.Queue()
        self._worker: Optional[threading.Thread] = None
        self._cancel = threading.Event()
        self._rows: list[LibraryRow] = []
        self._books_dir: Optional[Path] = None
        self._requests: list[Request] = []          # what the PSP asks for (requests.txt)
        self._announced: list[str] = []             # ... and the ones the log has mentioned

        self.grid_columnconfigure(0, weight=5, uniform="cols")
        self.grid_columnconfigure(1, weight=6, uniform="cols")
        self.grid_rowconfigure(1, weight=1)

        self._build_hero()
        self._build_add_panel()
        self._build_library_panel()

        self._set_target(self.settings["psp_dir"], announce=False)
        self.refresh_library()
        self.bind("<Control-Return>", lambda e: self.start_download())
        self.protocol("WM_DELETE_WINDOW", self._on_close)
        self.after(80, self._drain_events)
        self.after(120, self._ink_title_bar)
        self.log("Ready. Paste an AO3 link and press Download.", "muted")
        self._refresh_requests()

    # -- construction ------------------------------------------------------

    def _scale(self) -> float:
        """How much larger than its design this window is drawn (the display's scaling)."""
        try:
            return float(ctk.ScalingTracker.get_window_scaling(self))
        except (KeyError, AttributeError, TypeError, ValueError):
            return 1.0

    def _ink_title_bar(self) -> None:
        """Give the window's own title bar the page's colour (Windows 11; elsewhere nothing happens)."""
        if sys.platform != "win32":
            return
        try:
            import ctypes
            from ctypes import wintypes

            user32, dwmapi = ctypes.windll.user32, ctypes.windll.dwmapi
            user32.GetParent.restype = wintypes.HWND
            user32.GetParent.argtypes = [wintypes.HWND]
            dwmapi.DwmSetWindowAttribute.argtypes = [wintypes.HWND, wintypes.DWORD,
                                                     ctypes.c_void_p, wintypes.DWORD]
            red, green, blue = _rgb(PAGE)
            color = wintypes.DWORD(red | green << 8 | blue << 16)
            caption_color = 35                      # DWMWA_CAPTION_COLOR
            dwmapi.DwmSetWindowAttribute(user32.GetParent(self.winfo_id()), caption_color,
                                         ctypes.byref(color), ctypes.sizeof(color))
        except (OSError, AttributeError, tk.TclError):
            pass

    def _build_hero(self) -> None:
        """The band at the top: the app's tile and name in its own light, and the PSP's state."""
        scale = self._scale()

        def px(value: float) -> int:
            return round(value * scale)

        height = px(HERO_HEIGHT)
        hero = tk.Canvas(self, height=height, bg=PAGE, highlightthickness=0, borderwidth=0)
        hero.grid(row=0, column=0, columnspan=2, sticky="ew")
        self._pictures = [_aura(self, px(1040), height)]    # (Tk drops pictures nobody holds on to)
        hero.create_image(0, 0, anchor="nw", image=self._pictures[0])

        left, middle = px(28), height // 2 + px(4)
        want = TILE * scale
        tile = ICON.parent / f"tile-{min(TILE_SIZES, key=lambda size: abs(size - want))}.png"
        if tile.is_file():
            try:
                self._pictures.append(tk.PhotoImage(master=self, file=str(tile)))
                hero.create_image(left, middle, anchor="w", image=self._pictures[-1])
                left += self._pictures[-1].width() + px(18)
            except tk.TclError:
                pass
        family = self.look.display_family or "TkDefaultFont"
        bold = "normal" if self.look.display_family else "bold"
        self._hero_fonts = (tkfont.Font(root=self, family=family, size=-px(27), weight=bold),
                            tkfont.Font(root=self, family=self.look.text().cget("family"), size=-px(13)))
        hero.create_text(left, middle - px(1), anchor="sw", text=APP_NAME, fill=TEXT,
                         font=self._hero_fonts[0])
        hero.create_text(left + px(1), middle + px(5), anchor="nw", text=TAGLINE, fill=TEXT2,
                         font=self._hero_fonts[1])

        # like an app's status in the hub: is there a PSP to send to?
        self.pill = ctk.CTkFrame(hero, height=26, corner_radius=13, border_width=1, bg_color=PAGE,
                                 fg_color=PAGE, border_color=LINE2)
        self.pill_label = ctk.CTkLabel(self.pill, text="", height=20, font=self.look.strong(12),
                                       text_color=TEXT3, fg_color="transparent")
        self.pill_label.pack(padx=12, pady=3)
        self.pill.place(relx=1.0, x=-28, y=HERO_HEIGHT // 2 + 4, anchor="e")

    def _column(self, column: int) -> ctk.CTkFrame:
        frame = ctk.CTkFrame(self, fg_color="transparent", corner_radius=0)
        frame.grid(row=1, column=column, sticky="nsew", padx=(28, 10) if column == 0 else (10, 28),
                   pady=(4, 26))
        frame.grid_columnconfigure(0, weight=1)
        return frame

    def _build_add_panel(self) -> None:
        look = self.look
        column = self._column(0)
        column.grid_rowconfigure(3, weight=1)

        look.section(column, "Add stories").grid(row=0, column=0, sticky="ew", padx=4, pady=(0, 8))
        card = look.surface(column)
        card.grid(row=1, column=0, sticky="ew")
        card.grid_columnconfigure(0, weight=1)

        ctk.CTkLabel(card, text="Paste AO3 links here, one per line: stories, or pages that list stories",
                     text_color=TEXT2, anchor="w", font=look.text(12), height=18
                     ).grid(row=0, column=0, sticky="ew", padx=16, pady=(14, 0))
        self.links = ctk.CTkTextbox(card, height=84, wrap="none", border_width=1, corner_radius=10,
                                    fg_color=FIELD, border_color=LINE, text_color=TEXT,
                                    scrollbar_button_color=LINE2,
                                    scrollbar_button_hover_color=_over(LINE2, "#ffffff", 0.12),
                                    font=look.text(13))
        self.links.grid(row=1, column=0, sticky="ew", padx=16, pady=(6, 10))

        buttons = ctk.CTkFrame(card, fg_color="transparent")
        buttons.grid(row=2, column=0, sticky="ew", padx=16)
        buttons.grid_columnconfigure(0, weight=1)
        self.download_button = look.button(buttons, "Download", self.start_download, kind="primary")
        self.download_button.grid(row=0, column=0, sticky="ew")
        look.button(buttons, "Paste", self._paste, width=70).grid(row=0, column=1, padx=(8, 0))
        look.button(buttons, "Import HTML file…", self.import_files, width=140
                    ).grid(row=0, column=2, padx=(8, 0))

        look.rule(card).grid(row=3, column=0, sticky="ew", padx=1, pady=(14, 4))
        options = ctk.CTkFrame(card, fg_color="transparent")
        options.grid(row=4, column=0, sticky="ew", padx=16, pady=(0, 10))
        options.grid_columnconfigure(0, weight=1)
        self.opt_notes = self._switch(options, "Include author's notes and chapter summaries",
                                      "include_notes", 0)
        self.opt_ascii = self._switch(options, "Plain ASCII punctuation (straight quotes, -- and ...)",
                                      "ascii_punctuation", 1)
        self.opt_adult = self._switch(options, "Allow adult-rated works (I confirm I want to view them)",
                                      "allow_adult", 2)
        self.opt_send = self._switch(options, "Send to the PSP automatically after downloading",
                                     "auto_send", 3)
        # a link to a tag, a search or bookmarks makes a catalog: how much of the listing to take
        size = ctk.CTkFrame(options, fg_color="transparent")
        size.grid(row=4, column=0, columnspan=2, sticky="ew")
        size.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(size, text="A catalog takes a listing's first", text_color=TEXT, anchor="w",
                     font=look.text(13), height=30).grid(row=0, column=0, sticky="ew")
        pages = int(self.settings["catalog_pages"] or DEFAULT_PAGES)
        self.catalog_size = look.menu(size, [_pages_label(n) for n in CATALOG_PAGES],
                                      self._set_catalog_size, width=112, height=26)
        self.catalog_size.set(_pages_label(pages if pages in CATALOG_PAGES else DEFAULT_PAGES))
        self.catalog_size.grid(row=0, column=1, sticky="e")

        look.section(column, "Activity").grid(row=2, column=0, sticky="ew", padx=4, pady=(20, 8))
        activity = look.surface(column)
        activity.grid(row=3, column=0, sticky="nsew")
        activity.grid_columnconfigure(0, weight=1)
        activity.grid_rowconfigure(2, weight=1)
        self.progress = ctk.CTkProgressBar(activity, height=6, corner_radius=3, fg_color=INK4,
                                           progress_color=ACCENT, border_width=0)
        self.progress.set(0)
        self.progress.grid(row=0, column=0, sticky="ew", padx=16, pady=(16, 4))
        self.status = ctk.CTkLabel(activity, text="", anchor="w", justify="left", text_color=TEXT2,
                                   font=look.text(12), wraplength=380, height=18)
        self.status.grid(row=1, column=0, sticky="ew", padx=16)
        self.activity = ctk.CTkTextbox(activity, wrap="word", border_width=1, corner_radius=10,
                                       fg_color=FIELD, border_color=LINE, text_color=TEXT,
                                       scrollbar_button_color=LINE2,
                                       scrollbar_button_hover_color=_over(LINE2, "#ffffff", 0.12),
                                       font=look.text(12), state="disabled")
        self.activity.grid(row=2, column=0, sticky="nsew", padx=16, pady=(6, 16))
        for tag, color in (("ok", OK), ("bad", DANGER), ("warn", WARN), ("muted", TEXT3)):
            self.activity.tag_config(tag, foreground=color)
        activity.bind("<Configure>",
                      lambda e: self.status.configure(wraplength=max(200, int(e.width / self._scale()) - 40)))

    def _switch(self, parent, text: str, key: str, row: int) -> ctk.CTkSwitch:
        """One preference as a row: what it is on the left, its switch on the right."""
        var = tk.BooleanVar(value=bool(self.settings[key]))
        label = ctk.CTkLabel(parent, text=text, text_color=TEXT, anchor="w", font=self.look.text(13),
                             height=30)
        label.grid(row=row, column=0, sticky="ew")
        def changed() -> None:
            switch.configure(button_color="#ffffff" if var.get() else TEXT2)
            self.settings[key] = bool(var.get())

        switch = ctk.CTkSwitch(parent, text="", variable=var, width=38, switch_width=38,
                               switch_height=20, fg_color=INK4, progress_color=ACCENT,
                               button_color="#ffffff" if var.get() else TEXT2,
                               button_hover_color="#ffffff", border_width=0, command=changed)
        switch.grid(row=row, column=1, sticky="e")
        label.bind("<Button-1>", lambda e: switch.toggle())     # the words are part of the switch
        switch.var = var
        return switch

    def _build_library_panel(self) -> None:
        look = self.look
        column = self._column(1)
        column.grid_rowconfigure(1, weight=1)

        top = ctk.CTkFrame(column, fg_color="transparent")
        top.grid(row=0, column=0, sticky="ew", padx=(4, 4), pady=(0, 8))
        top.grid_columnconfigure(1, weight=1)
        look.section(top, "Library").grid(row=0, column=0, sticky="w")
        self.folder_label = ctk.CTkLabel(top, text="", text_color=TEXT3, anchor="e",
                                         font=look.text(12), height=24)
        self.folder_label.grid(row=0, column=1, sticky="ew", padx=(12, 4))
        for col, (text, cmd) in enumerate((("Open", self._open_output), ("Change…", self._change_output)), 2):
            button = look.button(top, text, cmd, kind="quiet", small=True, width=60)
            button.configure(height=24)
            button.grid(row=0, column=col, padx=(2, 0))

        self.story_list = ctk.CTkScrollableFrame(
            column, fg_color=SURFACE, corner_radius=16, border_width=1, border_color=LINE,
            scrollbar_button_color=LINE2, scrollbar_button_hover_color=_over(LINE2, "#ffffff", 0.12))
        self.story_list.grid(row=1, column=0, sticky="nsew")
        self.story_list.grid_columnconfigure(0, weight=1)
        self.empty_label = ctk.CTkLabel(
            self.story_list, text="No stories yet.\nDownloaded stories will appear here.",
            text_color=TEXT3, font=look.text(13), justify="center")
        self.story_list.bind("<Configure>", self._on_list_resize)

        look.section(column, "Your PSP").grid(row=2, column=0, sticky="ew", padx=4, pady=(20, 8))
        psp = look.surface(column)
        psp.grid(row=3, column=0, sticky="ew")
        psp.grid_columnconfigure(0, weight=1)
        self.target_menu = look.menu(psp, ["Not set"], self._on_target_menu, height=32,
                                     dynamic_resizing=False)
        self.target_menu.grid(row=0, column=0, sticky="ew", padx=(16, 0), pady=(16, 0))
        rescan = look.button(psp, "Rescan", lambda: self._refresh_targets(True), width=74)
        rescan.configure(height=32)
        rescan.grid(row=0, column=1, padx=(8, 16), pady=(16, 0))
        self.target_label = ctk.CTkLabel(psp, text="", text_color=TEXT3, anchor="w", justify="left",
                                         font=look.text(12), wraplength=420, height=18)
        self.target_label.grid(row=1, column=0, columnspan=2, sticky="ew", padx=16, pady=(6, 10))
        actions = ctk.CTkFrame(psp, fg_color="transparent")
        actions.grid(row=2, column=0, columnspan=2, sticky="ew", padx=16, pady=(0, 16))
        actions.grid_columnconfigure(0, weight=1)
        self.send_all_button = look.button(actions, "Send all to PSP", self.send_all, kind="primary")
        self.send_all_button.grid(row=0, column=0, sticky="ew")
        self.install_button = look.button(actions, "Install reader app", self.install_reader_app,
                                          width=140)
        self.install_button.grid(row=0, column=1, padx=(8, 0))
        # only there when the PSP has asked for stories (see _refresh_requests)
        self.requests_button = look.button(actions, "", self.get_requests, kind="tint")
        self.requests_button.grid(row=1, column=0, columnspan=2, sticky="ew", pady=(8, 0))
        self.requests_button.grid_remove()
        psp.bind("<Configure>", lambda e: self.target_label.configure(
            wraplength=max(200, int(e.width / self._scale()) - 36)))
        self._refresh_targets(False)

    def _show_psp_state(self) -> None:
        """Say in the pill at the top whether there is a PSP (or a folder standing in for one)."""
        if self._books_dir is None:
            text, color, line, fill = "No PSP chosen", TEXT3, LINE2, PAGE
        else:
            try:
                there = self._books_dir.parents[1].is_dir()        # .../PSP/GAME
            except (OSError, IndexError):
                there = False
            if there:
                text, color = "●  PSP ready", OK
                line, fill = _over(PAGE, OK, 0.40), _over(PAGE, OK, 0.12)
            else:
                text, color, line, fill = "PSP not connected", WARN, _over(PAGE, WARN, 0.45), PAGE
        self.pill.configure(border_color=line, fg_color=fill)
        self.pill_label.configure(text=text, text_color=color)

    # -- small helpers -----------------------------------------------------

    def _set_catalog_size(self, choice: str) -> None:
        for pages in CATALOG_PAGES:
            if _pages_label(pages) == choice:
                self.settings["catalog_pages"] = pages

    def log(self, message: str, tag: str = "") -> None:
        self.activity.configure(state="normal")
        stamp = time.strftime("%H:%M")
        self.activity.insert("end", f"{stamp}  ", "muted")
        self.activity.insert("end", message + "\n", tag or ())
        self.activity.see("end")
        self.activity.configure(state="disabled")

    def set_status(self, text: str) -> None:
        self.status.configure(text=text)

    def _busy(self) -> bool:
        return self._worker is not None and self._worker.is_alive()

    def _paste(self) -> None:
        try:
            text = self.clipboard_get()
        except tk.TclError:
            return
        current = self.links.get("1.0", "end").strip()
        self.links.insert("end", ("\n" if current else "") + text.strip() + "\n")

    def _open_output(self) -> None:
        self.output_dir.mkdir(parents=True, exist_ok=True)
        if sys.platform == "win32":
            os.startfile(self.output_dir)                           # noqa: S606
        else:
            import subprocess
            subprocess.Popen(["open" if sys.platform == "darwin" else "xdg-open", str(self.output_dir)])

    def _change_output(self) -> None:
        chosen = filedialog.askdirectory(title="Choose the library folder",
                                         initialdir=str(self.output_dir if self.output_dir.exists()
                                                        else default_library().parent))
        if chosen:
            self.output_dir = Path(chosen)
            self.settings["output_dir"] = chosen
            self.refresh_library()

    # -- library -----------------------------------------------------------

    def refresh_library(self) -> None:
        for row in self._rows:
            row.destroy()
        self._rows = []
        self.folder_label.configure(text=_shorten(str(self.output_dir), 44))
        stories = list_stories(self.output_dir)
        catalogs = list_catalogs(self.output_dir)
        if not stories and not catalogs:
            self.empty_label.grid(row=0, column=0, pady=60)
        else:
            self.empty_label.grid_forget()
        can_send = self._books_dir is not None
        # catalogs first: there are few of them, and a new one should not hide under the stories
        for info in catalogs:
            self._rows.append(LibraryRow(self.story_list, self.look, info, info.name,
                                         _catalog_lines(info), self.send_catalog,
                                         self.remove_catalog, can_send, first=not self._rows))
        for story in stories:
            self._rows.append(LibraryRow(self.story_list, self.look, story, story.title,
                                         _story_lines(story), self.send_one, self.remove_story,
                                         can_send, first=not self._rows))
        for i, row in enumerate(self._rows):
            row.grid(row=i, column=0, sticky="ew")
        self._update_send_state()
        self.after(30, lambda: self._on_list_resize(None))

    def _on_list_resize(self, _event) -> None:
        width = int(self.story_list.winfo_width() / self._scale()) - 220
        for row in self._rows:
            row.set_wrap(width)

    def remove_story(self, story: Story) -> None:
        if not messagebox.askyesno("Remove story", f"Remove “{story.title}” from the library?\n\n"
                                   "This deletes the downloaded files on this computer. "
                                   "Copies already on the PSP are not touched.", parent=self):
            return
        try:
            delete_story(story.path)
        except OSError as exc:
            self.log(f"Could not remove {story.title}: {exc}", "bad")
        self.refresh_library()

    def remove_catalog(self, info: CatalogInfo) -> None:
        if not messagebox.askyesno("Remove catalog", f"Remove the catalog “{info.name}”?\n\n"
                                   "This deletes it on this computer and, if the PSP is connected, "
                                   "on the PSP. Stories are not touched.", parent=self):
            return
        try:
            delete_catalog(info.path, self._books_dir)
        except OSError as exc:
            self.log(f"Could not remove the catalog {info.name}: {exc}", "bad")
        self.refresh_library()

    # -- PSP target --------------------------------------------------------

    def _refresh_targets(self, announce: bool) -> None:
        self._sticks = find_memory_sticks()
        values = [f"{stick}  (memory stick)" for stick in self._sticks]
        custom = self.settings["psp_dir"]
        if custom and all(str(s) != custom for s in self._sticks):
            values.append(custom)
        values.append("Choose folder…")
        self.target_menu.configure(values=values)
        if announce:
            found = len(self._sticks)
            self.log(f"Found {found} memory stick{'s' if found != 1 else ''}."
                     if found else "No PSP memory stick found. Connect the PSP in USB mode, "
                                   "or choose a folder (for PPSSPP: its memstick folder).", "muted")
            if found and not self.settings["psp_dir"]:
                self._set_target(str(self._sticks[0]))
            self._show_psp_state()
            self._refresh_requests()        # a PSP that was just plugged in may be asking for stories

    def _on_target_menu(self, choice: str) -> None:
        if choice.startswith("Choose folder"):
            chosen = filedialog.askdirectory(
                title="Choose the memory stick (or PPSSPP's memstick folder)")
            self._set_target(chosen or self.settings["psp_dir"])
        else:
            self._set_target(choice.split("  (memory stick)")[0])

    def _set_target(self, folder: str, announce: bool = True) -> None:
        if folder:
            self._books_dir = resolve_books_dir(Path(folder))
            self.settings["psp_dir"] = folder
            self.target_menu.set(_shorten(folder, 38))
            self.target_label.configure(text=f"Stories go to  {self._books_dir}")
            if announce:
                self.log(f"PSP folder set to {self._books_dir}", "muted")
        else:
            self._books_dir = None
            self.target_menu.set("Not set")
            self.target_label.configure(
                text="Connect your PSP with USB mode on, then press Rescan - or choose a folder.")
        self._show_psp_state()
        self._refresh_requests(announce)

    def _refresh_requests(self, announce: bool = True) -> None:
        """Look for stories asked for in the reader's Browse screen, and offer to get them."""
        self._requests = read_requests(self._books_dir) if self._books_dir is not None else []
        count = len(self._requests)
        if count:
            self.requests_button.configure(text=f"Get the {_stories(count)} asked for on the PSP")
            self.requests_button.grid()
        else:
            self.requests_button.grid_remove()
        ids = [request.work_id for request in self._requests]
        if announce and ids != self._announced:
            self._announced = ids
            if count:
                names = ", ".join(f"“{request.label}”" for request in self._requests[:3])
                more = f" and {count - 3} more" if count > 3 else ""
                self.log(f"The PSP asks for {_stories(count)}: {names}{more}.", "muted")
        self._update_send_state()

    def _update_send_state(self) -> None:
        ready = self._books_dir is not None and not self._busy()
        _enable(self.send_all_button, ready and bool(self._rows))
        _enable(self.install_button, ready)
        _enable(self.requests_button, ready and bool(self._requests))
        for row in self._rows:
            _enable(row.send_button, ready)

    # -- starting work -----------------------------------------------------

    def start_download(self) -> None:
        if self._busy():
            self._cancel.set()
            self.set_status("Cancelling…")
            return
        jobs = parse_inputs(self.links.get("1.0", "end"))
        if not jobs:
            self.set_status("Paste at least one AO3 link first.")
            return
        self.links.delete("1.0", "end")
        self._run(lambda: self._download_worker(jobs))

    def import_files(self) -> None:
        if self._busy():
            return
        names = filedialog.askopenfilenames(
            title="Choose HTML files saved from AO3 (a story's Download > HTML, or a saved listing)",
            filetypes=[("HTML saved from AO3", "*.html *.htm"), ("All files", "*.*")])
        jobs = [Job(label=Path(n).name, file=Path(n)) for n in names]
        if jobs:
            self._run(lambda: self._download_worker(jobs))

    def send_one(self, story: Story) -> None:
        if not self._busy() and self._books_dir is not None:
            self._run(lambda: self._send_worker([story], []))

    def send_catalog(self, info: CatalogInfo) -> None:
        if not self._busy() and self._books_dir is not None:
            self._run(lambda: self._send_worker([], [info]))

    def send_all(self) -> None:
        if not self._busy() and self._books_dir is not None:
            stories = [row.item for row in self._rows if isinstance(row.item, Story)]
            catalogs = [row.item for row in self._rows if isinstance(row.item, CatalogInfo)]
            self._run(lambda: self._send_worker(stories, catalogs))

    def get_requests(self) -> None:
        """Download the stories the PSP asked for, and send them to it."""
        if self._busy() or self._books_dir is None:
            return
        requests = read_requests(self._books_dir)       # as the list is now, not when last looked at
        if requests:
            self._run(lambda: self._requests_worker(requests))
        else:
            self._refresh_requests()

    def install_reader_app(self) -> None:
        if self._busy() or self._books_dir is None:
            return
        # The packaged program has no checkout to find a build in, and must not
        # go looking beside itself: an EBOOT.PBP in a Downloads folder could be
        # any PSP program.
        eboot = None if FROZEN else find_eboot(CHECKOUT)
        if eboot is None:
            # nothing built on this machine: fetch the latest released build
            self._run(self._reader_worker)
            return
        try:
            target = install_reader(eboot, self._books_dir)
        except OSError as exc:
            self.log(f"Could not install the reader: {exc}", "bad")
            return
        self.log(f"Reader installed: {target}", "ok")

    def _run(self, target: Callable[[], None]) -> None:
        self._cancel = threading.Event()
        self.download_button.configure(text="Cancel")
        self.progress.set(0)
        self._worker = threading.Thread(target=target, daemon=True)
        self._worker.start()
        self._update_send_state()

    # -- worker threads (no Tk calls in here: only self._events.put) --------

    def _attempt(self, job: Job, index: int, total: int, fetcher: Fetcher, options: BundleOptions):
        """Run job number ``index`` of ``total``.

        Returns ``(result, None)``, or ``(None, error)`` after logging why
        not.  Only a cancellation is raised.
        """
        put = self._events.put
        put(("job", index, total, job.label))
        try:
            result = run_job(
                job, self.output_dir, options, fetcher=fetcher,
                allow_adult=bool(self.settings["allow_adult"]),
                pages=int(self.settings["catalog_pages"] or DEFAULT_PAGES),
                on_status=lambda m: put(("status", m)),
                on_progress=lambda i, n: put(("progress", (index + i / max(n, 1)) / total)))
        except CancelledError:
            raise
        except AdultContentError as exc:
            put(("log", f"{job.label}: {exc}", "warn"))
            return None, exc
        except AO3Error as exc:
            put(("log", f"{job.label}: {exc}", "bad"))
            return None, exc
        except Exception as exc:                                      # noqa: BLE001
            put(("log", f"{job.label}: unexpected error: {exc!r}", "bad"))
            return None, exc
        verb = "Updated" if result.updated_existing else "Saved"
        if isinstance(result, CatalogResult):
            put(("log", f"{verb} the catalog “{result.name}” - {result.works:,} "
                        f"work{'s' if result.works != 1 else ''} to browse on the PSP", "ok"))
        else:
            put(("log", f"{verb} “{result.title}” by {result.author} - "
                        f"{result.chapters} chapters, {result.words:,} words", "ok"))
        for warning in result.warnings:
            put(("log", warning, "warn"))
        put(("refresh",))
        return result, None

    def _deliver(self, result, books: Path) -> bool:
        """Copy a fresh story or catalog to the PSP.  True if it got there."""
        put = self._events.put
        try:
            if isinstance(result, CatalogResult):
                send_catalog(result.path, books)
                put(("log", f"Sent the catalog “{result.name}” to the PSP.", "ok"))
            else:
                send_to_psp(result.path, books)
                put(("log", f"Sent “{result.title}” to the PSP.", "ok"))
        except OSError as exc:
            put(("log", f"Could not copy to the PSP: {exc.strerror or exc}", "bad"))
            return False
        return True

    def _bundle_options(self) -> BundleOptions:
        return BundleOptions(include_notes=bool(self.settings["include_notes"]),
                             ascii_punctuation=bool(self.settings["ascii_punctuation"]))

    def _download_worker(self, jobs: list[Job]) -> None:
        put = self._events.put
        options = self._bundle_options()
        books = self._books_dir if self.settings["auto_send"] else None
        fetcher = Fetcher(on_status=lambda m: put(("status", m)), cancel=self._cancel)
        done = 0
        try:
            for index, job in enumerate(jobs):
                if self._cancel.is_set():
                    break
                result, error = self._attempt(job, index, len(jobs), fetcher, options)
                if error is not None:
                    continue
                done += 1
                if books is not None:
                    self._deliver(result, books)
        except CancelledError:
            put(("log", "Cancelled.", "muted"))
        put(("finished", f"{done} of {len(jobs)} downloaded." if len(jobs) > 1 else ""))

    def _requests_worker(self, requests: list[Request]) -> None:
        """Download what was asked for on the PSP and send it there."""
        put = self._events.put
        options = self._bundle_options()
        books = self._books_dir
        fetcher = Fetcher(on_status=lambda m: put(("status", m)), cancel=self._cancel)
        sent = 0
        try:
            for index, request in enumerate(requests):
                if self._cancel.is_set():
                    break
                job = Job(label=request.label, work_id=request.work_id)
                result, error = self._attempt(job, index, len(requests), fetcher, options)
                if isinstance(error, WorkNotFoundError):
                    # deleted or hidden since the catalog was made: asking again will not help
                    try:
                        remove_request(books, request.work_id)
                        put(("log", f"“{request.label}” was taken off the PSP's list of requests.", "muted"))
                    except OSError:
                        pass
                # anything else that failed stays on the list, for the next time
                if error is None and self._deliver(result, books):
                    sent += 1
                    try:
                        remove_request(books, request.work_id)      # (sending it does this too)
                    except OSError:
                        pass
        except CancelledError:
            put(("log", "Cancelled.", "muted"))
        put(("finished", f"{sent} of the {_stories(len(requests))} asked for "
                         f"{'is' if sent == 1 else 'are'} on the PSP now."))

    def _send_worker(self, stories: list[Story], catalogs: list[CatalogInfo]) -> None:
        put = self._events.put
        total = len(stories) + len(catalogs)
        sent = copied = 0
        for index, story in enumerate(stories):
            if self._cancel.is_set():
                break
            put(("status", f"Copying “{story.title}” to the PSP…"))
            try:
                send_to_psp(story.path, self._books_dir,
                            progress=lambda i, n, k=index: put(("progress", (k + i / n) / total)))
            except OSError as exc:
                put(("log", f"Could not copy “{story.title}”: {exc.strerror or exc}", "bad"))
                continue
            sent += 1
            put(("log", f"Sent “{story.title}” to the PSP.", "ok"))
        for info in catalogs:
            if self._cancel.is_set():
                break
            try:
                send_catalog(info.path, self._books_dir)
            except OSError as exc:
                put(("log", f"Could not copy the catalog “{info.name}”: {exc.strerror or exc}", "bad"))
                continue
            copied += 1
            put(("log", f"Sent the catalog “{info.name}” to the PSP.", "ok"))
        parts = ([_stories(sent)] if sent else []) + \
                ([f"{copied} catalog{'s' if copied != 1 else ''}"] if copied else [])
        put(("finished", f"{' and '.join(parts)} copied to {self._books_dir.parent}" if parts else ""))

    def _reader_worker(self) -> None:
        put = self._events.put
        put(("status", "Downloading the reader app…"))
        try:
            eboot = download_reader(downloads_root())
        except ReaderDownloadError as exc:
            eboot = downloaded_reader(downloads_root())
            if eboot is None:
                put(("log", f"Could not download the reader app: {exc}.", "bad"))
                put(("finished", ""))
                return
            put(("log", f"Could not check for a newer reader app ({exc}); "
                        "installing the one downloaded earlier.", "warn"))
        try:
            target = install_reader(eboot, self._books_dir)
        except OSError as exc:
            put(("log", f"Could not install the reader: {exc.strerror or exc}", "bad"))
            put(("finished", ""))
            return
        put(("log", f"Reader installed: {target}", "ok"))
        put(("finished", "Reader app installed"))

    # -- UI thread: apply events -------------------------------------------

    def _drain_events(self) -> None:
        try:
            while True:
                event = self._events.get_nowait()
                kind = event[0]
                if kind == "status":
                    self.set_status(event[1])
                elif kind == "progress":
                    self.progress.set(min(1.0, event[1]))
                elif kind == "job":
                    _, index, total, label = event
                    prefix = f"({index + 1}/{total}) " if total > 1 else ""
                    self.set_status(f"{prefix}{label}")
                    self.progress.set(index / total)
                elif kind == "log":
                    self.log(event[1], event[2])
                elif kind == "refresh":
                    self.refresh_library()
                elif kind == "finished":
                    self.progress.set(1.0 if event[1] or not self._cancel.is_set() else 0)
                    self.set_status(event[1])
                    self.download_button.configure(text="Download")
                    self._worker = None
                    self._refresh_requests()        # (also brings the buttons back)
        except queue.Empty:
            pass
        self.after(80, self._drain_events)

    def _on_close(self) -> None:
        self._cancel.set()
        self.destroy()


def _shorten(text: str, limit: int) -> str:
    """Middle-ellipsis for long paths."""
    if len(text) <= limit:
        return text
    keep = (limit - 1) // 2
    return text[:keep] + "…" + text[-(limit - 1 - keep):]


def run(output_dir: Optional[Path] = None) -> int:
    app = App(output_dir)
    app.mainloop()
    return 0


def self_test() -> int:
    """Open the window, let it draw once, and close it again.

    This is how a packaged build is checked: it fails if Tk, the theme files
    or the fonts did not make it into the package.  Preferences are
    throw-away, so the user's own are neither read nor written.
    """
    import tempfile

    with tempfile.TemporaryDirectory() as tmp:
        app = App(settings=Settings(Path(tmp) / "settings.json"))
        app.update()
        widgets = len(app.winfo_children())
        app.destroy()
    print(f"self-test passed: the window opened ({widgets} panels)")
    return 0
