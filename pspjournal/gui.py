"""The desktop application: add books, or paste AO3 links, and they are on
the PSP, and links to pages that list works make catalogs to browse there.
The Pro version (pspjournal/edition.py) adds comics.

The library is on the PSP and nowhere else: what is added is written straight
onto its memory stick, and this window lists and removes what is there.

Layout
    top    the app's tile and name, and whether the PSP is connected
    left   "Add books and stories"
                          - paste links / add files (books, saved HTML),
                            options
           "Activity"     - progress and the log
    right  "Your PSP"     - which memory stick, installing the reader app,
                            and fetching the stories asked for on the PSP
           "On your PSP"  - the stories, comics and catalogs on it; below them,
                            whatever is still on the computer from the days
                            when the library was kept there, to move over

The window wears Raven Suite's look (the hub's src/theme.css): ink surfaces,
and for the main actions the colour this app has in the hub.

All network and disk work happens on a worker thread; the UI thread only
drains a queue of events, so the window never freezes while AO3 makes us wait
or a memory stick is slow - or pulled out.

The window is Tk's, on Windows, macOS and Linux alike.  On Linux Tk draws
through X11: on a Wayland desktop that is XWayland (see display.py).  Where
no display can be opened at all, the program says so, and that the command
line needs none, instead of failing with a Tk error.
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

from . import __version__, edition
from .ao3 import AO3Error, AdultContentError, WorkNotFoundError
from .bundle import BundleOptions, read_meta
from .display import (NoDisplayError, desktop_scale, message as no_display_message, missing, x_resources,
                      xft_dpi)
from .fetch import CancelledError, Fetcher
from .library import (CatalogInfo, ReaderDownloadError, Request, Shelf, Story, delete_catalog, delete_story,
                      downloaded_reader, fetch_reader, find_eboot, find_memory_sticks,
                      install_reader, move_catalog, move_to_psp, psp_connected, read_requests,
                      reader_is_pro, reader_version, remove_request, resolve_books_dir, survey,
                      version_tuple)
from .paths import (CHECKOUT, FROZEN, ICON, computer_libraries, default_library, downloads_root,
                    settings_dir)
from .catalog import DEFAULT_PAGES, WORKS_PER_PAGE
from .pipeline import CatalogResult, ComicResult, Job, ProRequiredError, parse_inputs, run_job

APP_NAME = "PSP-Journal"
TAGLINE = "Ebooks, manga, manhwa, manhua, webtoons and AO3 fanfiction on your PSP"

# What is added here: the Pro version converts comics as well.
A_BOOK = "a book or a comic" if edition.PRO else "a book"
BOOKS = "books and comics" if edition.PRO else "books"
ALL = "Books, comics and stories" if edition.PRO else "Books and stories"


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


# Sans-serif faces for Linux, the first one installed is used: the desktops'
# own, then the ones most systems have.  Otherwise Tk's default face.
LINUX_FACES = ("Inter", "Cantarell", "Ubuntu", "Noto Sans", "Open Sans", "DejaVu Sans",
               "Liberation Sans", "Nimbus Sans")


class Look:
    """Typefaces and the widgets that recur, so every panel is cut from the same cloth."""

    def __init__(self, root: tk.Misc) -> None:
        have = set(tkfont.families(root))

        def pick(*names: str) -> Optional[str]:
            return next((name for name in names if name in have), None)

        # (family, weight) for text, for strong text and for the app's name.
        # A family of None is CustomTkinter's own, in that weight.
        if sys.platform == "win32":
            # the hub's faces where Windows has them; (Tk shortens long family names)
            text = pick("Segoe UI Variable Text", "Segoe UI")
            strong = pick("Segoe UI Variable Text Semibold", "Segoe UI Semibold")
            display = pick("Segoe UI Variable Display Semib", "Segoe UI Semibold")
            self._faces = {"text": (text, "normal"),
                           "strong": (strong, "normal") if strong else (None, "bold"),
                           "display": (display, "normal") if display else (None, "bold")}
            self.display_face = (display or text or "TkDefaultFont",
                                 "normal" if display or text else "bold")
        else:
            # macOS: the system's face, which is what Tk's default is there.  Linux:
            # a common sans-serif.  Neither has semibold faces Tk can ask for: bold.
            try:
                default = tkfont.nametofont("TkDefaultFont", root=root).actual("family")
            except (tk.TclError, TypeError):
                default = "TkDefaultFont"
            family = (pick(*LINUX_FACES) if sys.platform != "darwin" else None) or default
            self._faces = {"text": (family, "normal"), "strong": (family, "bold"),
                           "display": (family, "bold")}
            self.display_face = (family, "bold")
        self._fonts: dict[tuple[str, int], ctk.CTkFont] = {}

    def _font(self, kind: str, size: int) -> ctk.CTkFont:
        """One font object for each face and size, shared by everything that uses it.

        A font is a Tk object.  If every label had its own, the ones of rows
        that are thrown away would be cleaned up whenever Python collects its
        garbage - which may be on a worker thread, and Tk is only to be
        called from the thread of the window.
        """
        font = self._fonts.get((kind, size))
        if font is None:
            family, weight = self._faces[kind]
            if family:
                font = ctk.CTkFont(family=family, size=size, weight=weight)
            else:
                font = ctk.CTkFont(size=size, weight=weight)
            self._fonts[(kind, size)] = font
        return font

    def text(self, size: int = 13) -> ctk.CTkFont:
        return self._font("text", size)

    def strong(self, size: int = 13) -> ctk.CTkFont:
        return self._font("strong", size)

    def display(self, size: int) -> ctk.CTkFont:
        return self._font("display", size)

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
        # the library folder of the days when it was kept on the computer:
        # still looked through for stories to move to the PSP
        "output_dir": "",
        "psp_dir": "",
        "include_notes": True,
        "ascii_punctuation": False,
        "allow_adult": False,
        # the Pro version's two choices (kept here, so that it finds them as they were left)
        "catalog_pages": 5,
        "comic_reading": "",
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

# Something to press in a row: its words, what it does, the kind of button
# (see Look.button), its width, and whether it needs the PSP to be there.
Action = tuple[str, Callable[[], None], str, int, bool]


class LibraryRow(ctk.CTkFrame):
    """One story or catalog in the list: on the PSP, or still on the computer."""

    def __init__(self, master, look: Look, title: str, lines: list[str], actions: list[Action],
                 first: bool) -> None:
        super().__init__(master, fg_color="transparent", corner_radius=0)
        self.grid_columnconfigure(0, weight=1)
        if not first:                               # a hairline between rows, as in the hub's lists
            look.rule(self).grid(row=0, column=0, columnspan=1 + len(actions), sticky="ew", padx=6)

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

        self.buttons: list[tuple[ctk.CTkButton, bool]] = []
        for column, (text, command, kind, width, needs_psp) in enumerate(actions, 1):
            button = look.button(self, text, command, kind=kind, small=True, width=width)
            button.grid(row=1, column=column, rowspan=len(lines) + 1,
                        padx=(0, 8 if column == len(actions) else 4))
            self.buttons.append((button, needs_psp))
        self._taken = sum(action[3] for action in actions) + 54     # what the buttons need of the row

    def set_wrap(self, width: int) -> None:
        for label in self._labels:
            label.configure(wraplength=max(120, width - self._taken))


class GroupRow(ctk.CTkFrame):
    """A heading inside the list: what the rows after it are, and something to do with all of them."""

    def __init__(self, master, look: Look, title: str, note: str, action: str,
                 command: Callable[[], None], first: bool) -> None:
        super().__init__(master, fg_color="transparent", corner_radius=0)
        self.grid_columnconfigure(0, weight=1)
        if not first:
            look.rule(self).grid(row=0, column=0, columnspan=2, sticky="ew", padx=6)
        look.section(self, title).grid(row=1, column=0, sticky="ew", padx=(12, 8), pady=(12, 0))
        self._note = ctk.CTkLabel(self, text=note, anchor="w", justify="left", text_color=TEXT3,
                                  font=look.text(12), wraplength=300)
        self._note.grid(row=2, column=0, sticky="ew", padx=(12, 8), pady=(0, 8))
        button = look.button(self, action, command, kind="primary", small=True, width=124)
        button.grid(row=1, column=1, rowspan=2, padx=(0, 8), pady=(8, 0))
        self.buttons = [(button, True)]

    def set_wrap(self, width: int) -> None:
        self._note.configure(wraplength=max(120, width - 178))


def _story_lines(story: Story) -> list[str]:
    bits = [f"{story.chapters} chapter{'s' if story.chapters != 1 else ''}", f"{story.words:,} words"]
    if story.status:
        bits.append(story.status)
    return ["by " + (story.author or "Anonymous"), "  ·  ".join(bits)]


def _comic_lines(comic: Story) -> list[str]:
    read = {"down": "read downwards", "rtl": "read right to left", "ltr": "read left to right"}
    bits = [f"{comic.chapters} chapter{'s' if comic.chapters != 1 else ''}",
            f"{comic.pages:,} page{'s' if comic.pages != 1 else ''}"]
    if comic.reading in read:
        bits.append(read[comic.reading])
    return [("by " + comic.author) if comic.author else "Comic", "  ·  ".join(bits)]


# How much of a listing a catalog takes: AO3 shows twenty works to a page,
# and every page is one request.
CATALOG_PAGES = (1, 2, 5, 10, 25)


def _pages_label(pages: int) -> str:
    return f"{pages * WORKS_PER_PAGE} works"


def _catalog_lines(info: CatalogInfo) -> list[str]:
    works = f"{info.works:,} work{'s' if info.works != 1 else ''}"
    if info.total > info.works:
        works = f"{info.works:,} of {info.total:,} works"
    return ["Catalog to browse on the PSP", "  ·  ".join([works] + ([info.updated] if info.updated else []))]


def _stories(count: int) -> str:
    return f"{count} stor{'y' if count == 1 else 'ies'}"


def _comics(count: int) -> str:
    return f"{count} comic{'' if count == 1 else 's'}"


def _size(count: int) -> str:
    """A number of bytes as people say it: 1.4 GB, 350 MB."""
    if count >= 1024 ** 3:
        return f"{count / 1024 ** 3:.1f} GB"
    return f"{max(count, 0) // 1024 ** 2:,} MB"


# ---------------------------------------------------------------------------
# the application
# ---------------------------------------------------------------------------

NO_PSP = "Connect your PSP first: stories are downloaded straight onto it."
HOW_TO_CONNECT = "Connect it with its USB cable and choose USB Connection in its Settings menu"


class App(ctk.CTk):
    def __init__(self, output_dir: Optional[Path] = None, settings: Optional[Settings] = None) -> None:
        why = missing()
        if why:
            raise NoDisplayError(why)
        scale, dpi = 1.0, None
        if sys.platform not in ("win32", "darwin"):
            # Windows and macOS tell CustomTkinter how the display is scaled; Linux does not
            resources = x_resources()
            scale, dpi = desktop_scale(resources, os.environ), xft_dpi(resources)
            if scale != 1.0:
                ctk.set_widget_scaling(scale)
                ctk.set_window_scaling(scale)
        self.settings = settings or Settings()
        ctk.set_appearance_mode("dark")             # Raven Suite is ink, by day as by night
        try:
            super().__init__(fg_color=PAGE)
        except tk.TclError as exc:
            if "display" in str(exc).lower():       # "couldn't connect to display ..."
                raise NoDisplayError(str(exc)) from exc
            raise
        if dpi is not None:
            # Tk turns sizes in pixels into points with this, and Xft turns them back
            # with Xft.dpi: the same on both sides, a pixel stays a pixel (and a point
            # follows the desktop's scale, as Tk's own faces in its dialogs do)
            self.tk.call("tk", "scaling", dpi / 72)
        if scale != 1.0:
            # Tk's own faces given in pixels (or all of them, when Xft.dpi did not
            # say the scale): enlarge them as well
            for name in tkfont.names(self):
                font = tkfont.nametofont(name, root=self)
                size = int(font.cget("size"))
                if name.startswith("Tk") and (size < 0 or dpi is None):
                    font.configure(size=round(size * scale))
        self.look = Look(self)

        # The library is on the PSP.  This folder on the computer only takes a
        # story that could not be written there; it, and the folders a library
        # was kept in before, are looked through for stories to move over.
        # (``output_dir`` names the one folder to use: for tools and tests.)
        self.computer_dir = Path(output_dir or self.settings["output_dir"] or default_library())
        self._computer_dirs = ([self.computer_dir] if output_dir is not None
                               else computer_libraries(self.settings["output_dir"]))

        self.title(APP_NAME)
        if sys.platform == "win32" and ICON.is_file():
            try:
                self.iconbitmap(str(ICON))          # title bar and taskbar
            except tk.TclError:
                pass
        elif (ICON.parent / "tile-120.png").is_file():
            try:                                    # the window's icon, for the dock or task bar
                self._icon = tk.PhotoImage(master=self, file=str(ICON.parent / "tile-120.png"))
                self.iconphoto(True, self._icon)
            except tk.TclError:
                pass
        self.geometry("1080x740")
        self.minsize(980, 640)

        self._events: queue.Queue = queue.Queue()
        self._worker: Optional[threading.Thread] = None
        self._cancel = threading.Event()
        self._closing = threading.Event()
        self._rows: list = []                       # LibraryRow and GroupRow, top to bottom
        self._shelf = Shelf()
        self._listing = 0                           # the newest request to list the library
        self._sticks: list[Path] = []
        self._books_dir: Optional[Path] = None
        self._connected = False
        self._requests: list[Request] = []          # what the PSP asks for (requests.txt)
        self._announced: list[str] = []             # ... and the ones the log has mentioned
        self._reader_updates: set[tuple] = set()    # readers updated (or tried) this session

        self.grid_columnconfigure(0, weight=5, uniform="cols")
        self.grid_columnconfigure(1, weight=6, uniform="cols")
        self.grid_rowconfigure(1, weight=1)

        self._build_hero()
        self._build_add_panel()
        self._build_psp_panel()

        self._set_target(self.settings["psp_dir"], announce=False)
        if not self._connected and self._sticks:
            # nothing chosen yet, or the PSP has another drive letter this time
            self._set_target(str(self._sticks[0]), announce=False)
        self.bind("<Control-Return>", lambda e: self.start_download())
        if sys.platform == "darwin":
            self.bind("<Command-Return>", lambda e: self.start_download())
        self.protocol("WM_DELETE_WINDOW", self._on_close)
        self.after(80, self._drain_events)
        self.after(120, self._ink_title_bar)
        self.log(f"Ready. Add {A_BOOK} with Add files…, or paste an AO3 link." if self._connected else
                 f"Ready. {ALL} go straight onto your PSP. {HOW_TO_CONNECT}.", "muted")
        self._refresh_requests()            # (says in the log what the PSP is asking for)
        threading.Thread(target=self._watch_psp, args=(list(self._sticks),), daemon=True).start()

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
        family, bold = self.look.display_face
        self._hero_fonts = (tkfont.Font(root=self, family=family, size=-px(27), weight=bold),
                            tkfont.Font(root=self, family=self.look.text().cget("family"), size=-px(13)))
        hero.create_text(left, middle - px(1), anchor="sw", text=APP_NAME, fill=TEXT,
                         font=self._hero_fonts[0])
        hero.create_text(left + px(1), middle + px(5), anchor="nw", text=TAGLINE, fill=TEXT2,
                         font=self._hero_fonts[1])

        # like an app's status in the hub: is the PSP, where the library is, there?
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

        look.section(column, "Add " + ALL.lower()).grid(row=0, column=0, sticky="ew", padx=4, pady=(0, 8))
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
        self.download_button = look.button(buttons, "Download to PSP", self.start_download, kind="primary")
        self.download_button.grid(row=0, column=0, sticky="ew")
        look.button(buttons, "Paste", self._paste, width=64).grid(row=0, column=1, padx=(8, 0))
        look.button(buttons, "Add files…", self.import_files, width=92
                    ).grid(row=0, column=2, padx=(8, 0))
        if edition.PRO:
            edition.pro("window").add_folder_button(self, buttons, look, column=3)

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
        self._catalog_size(options, look, row=3)
        if edition.PRO:
            edition.pro("window").add_options(self, options, look, row=4)
        else:
            ctk.CTkLabel(options, text=edition.PRO_LINE, text_color=TEXT3, anchor="w",
                         font=look.text(12), height=30).grid(row=4, column=0, columnspan=2, sticky="ew")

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

    def _build_psp_panel(self) -> None:
        """The right-hand side: the PSP, and the library that is on it."""
        look = self.look
        column = self._column(1)
        column.grid_rowconfigure(3, weight=1)

        look.section(column, "Your PSP").grid(row=0, column=0, sticky="ew", padx=4, pady=(0, 8))
        psp = look.surface(column)
        psp.grid(row=1, column=0, sticky="ew")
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
        actions.grid_columnconfigure(1, weight=1)
        self.install_button = look.button(actions, "Install reader app", self.install_reader_app,
                                          width=150)
        self.install_button.grid(row=0, column=0, sticky="w")
        # only there when the PSP has asked for stories (see _refresh_requests)
        self.requests_button = look.button(actions, "", self.get_requests, kind="tint")
        self.requests_button.grid(row=0, column=1, sticky="ew", padx=(8, 0))
        self.requests_button.grid_remove()
        psp.bind("<Configure>", lambda e: self.target_label.configure(
            wraplength=max(200, int(e.width / self._scale()) - 36)))

        top = ctk.CTkFrame(column, fg_color="transparent")
        top.grid(row=2, column=0, sticky="ew", padx=4, pady=(20, 8))
        top.grid_columnconfigure(1, weight=1)
        look.section(top, "On your PSP").grid(row=0, column=0, sticky="w")
        # how much is there, and how much room is left
        self.shelf_label = ctk.CTkLabel(top, text="", text_color=TEXT3, anchor="e",
                                        font=look.text(12), height=24)
        self.shelf_label.grid(row=0, column=1, sticky="ew", padx=(12, 4))

        self.story_list = ctk.CTkScrollableFrame(
            column, fg_color=SURFACE, corner_radius=16, border_width=1, border_color=LINE,
            scrollbar_button_color=LINE2, scrollbar_button_hover_color=_over(LINE2, "#ffffff", 0.12))
        self.story_list.grid(row=3, column=0, sticky="nsew")
        self.story_list.grid_columnconfigure(0, weight=1)
        self.empty_label = ctk.CTkLabel(self.story_list, text="", text_color=TEXT3,
                                        font=look.text(13), justify="center")
        self.story_list.bind("<Configure>", self._on_list_resize)
        self._list_targets(find_memory_sticks())

    def _show_psp_state(self) -> None:
        """Say in the pill at the top whether the PSP (or a folder standing in for one) is there."""
        if self._connected:
            text, color = "●  PSP connected", OK
            line, fill = _over(PAGE, OK, 0.40), _over(PAGE, OK, 0.12)
        elif self._books_dir is None:
            text, color, line, fill = "No PSP connected", TEXT3, LINE2, PAGE
        else:
            text, color, line, fill = "PSP not connected", WARN, _over(PAGE, WARN, 0.45), PAGE
        self.pill.configure(border_color=line, fg_color=fill)
        self.pill_label.configure(text=text, text_color=color)

    def _show_target(self) -> None:
        """Under the PSP's name: where its stories are, or what to do to get it there."""
        if self._connected:
            text = f"Stories are kept in  {self._books_dir}"
            if not self._shelf.reader:
                text += "\nThe reader app is not on it yet: press Install reader app."
            elif self._shelf.reader_version:
                text += f"\nReader app {_dotted(self._shelf.reader_version)}"
        elif self._books_dir is None:
            text = f"{HOW_TO_CONNECT.replace('Connect it', 'Connect your PSP')} - or choose a folder."
        else:
            text = f"Not connected right now. {HOW_TO_CONNECT}."
        self.target_label.configure(text=text)

    # -- small helpers -----------------------------------------------------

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

    def _no_psp(self) -> bool:
        """True, after saying so, if there is no PSP to write to: nothing is kept on the computer."""
        self._connected = psp_connected(self._books_dir)    # as it is now, not as it was last looked at
        self._show_psp_state()
        if self._connected:
            return False
        self.set_status(NO_PSP)
        self.log(f"{NO_PSP} {HOW_TO_CONNECT}.", "warn")
        return True

    # -- the library -------------------------------------------------------

    def refresh_library(self, wait: bool = False) -> None:
        """List what is on the PSP, and what is still on the computer.

        The reading is done off the UI thread (a memory stick is slow, and may
        be pulled out half-way); ``wait`` does it here and now instead.
        """
        self._listing += 1
        number, books, folders = self._listing, self._books_dir, list(self._computer_dirs)
        if wait:
            self._show_library(survey(books, folders))
            return
        threading.Thread(target=lambda: self._events.put(("library", number, survey(books, folders))),
                         daemon=True).start()

    def _show_library(self, shelf: Shelf) -> None:
        for row in self._rows:
            row.destroy()
        self._rows = []
        self._shelf = shelf
        self._connected = shelf.connected
        look, parent = self.look, self.story_list

        def add(row) -> None:
            self._rows.append(row)

        # catalogs first: there are few of them, and a new one should not hide under the stories
        for info in shelf.catalogs:
            add(LibraryRow(parent, look, info.name, _catalog_lines(info),
                           [("Remove", lambda i=info: self.remove_catalog(i, True), "ghost", 76, False)],
                           first=not self._rows))
        for story in shelf.comics:
            add(LibraryRow(parent, look, story.title, _comic_lines(story),
                           [("Remove", lambda s=story: self.remove_story(s, True), "ghost", 76, False)],
                           first=not self._rows))
        for story in shelf.stories:
            add(LibraryRow(parent, look, story.title, _story_lines(story),
                           [("Remove", lambda s=story: self.remove_story(s, True), "ghost", 76, False)],
                           first=not self._rows))
        empty = not self._rows
        if empty:
            if shelf.connected:
                text = (f"Nothing to read on the PSP yet.\nAdd {BOOKS} with Add files…, "
                        "or paste an AO3 link and press Download to PSP.")
            else:
                text = ("Your PSP is not connected.\n\n" + HOW_TO_CONNECT.replace(" and ", "\nand ")
                        + f".\n{ALL} go straight onto it.")
            self.empty_label.configure(text=text)
            self.empty_label.grid(row=0, column=0, pady=44)
        else:
            self.empty_label.grid_forget()

        # what an earlier version kept on the computer, or an unplugged cable left there
        waiting = len(shelf.waiting_stories) + len(shelf.waiting_catalogs)
        if waiting:
            add(GroupRow(parent, look, "Still on this computer",
                         "Stories are kept on the PSP now. Move these over to read them.",
                         "Move all to PSP", self.move_all, first=False))
            for info in shelf.waiting_catalogs:
                add(LibraryRow(parent, look, info.name, _catalog_lines(info),
                               [("Move to PSP", lambda i=info: self.move_one_catalog(i), "primary", 96, True),
                                ("Remove", lambda i=info: self.remove_catalog(i, False), "quiet", 70, False)],
                               first=True))
            for story in shelf.waiting_stories:
                first = story is shelf.waiting_stories[0] and not shelf.waiting_catalogs
                add(LibraryRow(parent, look, story.title, _story_lines(story),
                               [("Move to PSP", lambda s=story: self.move_one(s), "primary", 96, True),
                                ("Remove", lambda s=story: self.remove_story(s, False), "quiet", 70, False)],
                               first=first))
        for number, row in enumerate(self._rows, 1 if empty else 0):
            row.grid(row=number, column=0, sticky="ew")

        bits = []
        if shelf.connected:
            bits.append(_stories(len(shelf.stories)))
            if shelf.comics:
                bits.append(_comics(len(shelf.comics)))
            if shelf.catalogs:
                bits.append(f"{len(shelf.catalogs)} catalog{'s' if len(shelf.catalogs) != 1 else ''}")
            if shelf.free is not None:
                bits.append(f"{_size(shelf.free)} free")
        self.shelf_label.configure(text="  ·  ".join(bits))
        self._show_target()
        self._show_psp_state()
        self._update_buttons()
        self.after(30, lambda: self._on_list_resize(None))
        self._update_reader(shelf)

    def _update_reader(self, shelf: Shelf) -> None:
        """Bring the reader on the PSP up to this version of the program, by itself.

        Only a reader that is there and older is replaced: one that is missing
        is installed with the button, and a newer one (from a newer copy of
        this program) is left alone.  Each reader is tried once a session, so
        a failed download is not tried over and over.  While something else is
        being written this waits: the library is listed again when that ends.
        """
        books, old = self._books_dir, shelf.reader_version
        if not (shelf.connected and shelf.reader and old and books is not None):
            return
        if shelf.reader_pro and not edition.PRO:
            return                      # the Pro version's reader: the Pro version keeps it up to date
        # (the Pro version puts its reader in the place of this version's, of the same number)
        if (old, shelf.reader_pro) >= (version_tuple(__version__), edition.PRO) or self._busy():
            return
        key = (str(books), old)
        if key in self._reader_updates:
            return
        self._reader_updates.add(key)
        self.log(f"The reader app on the PSP is version {_dotted(old)}: updating it to {edition.VERSION}…",
                 "muted")
        self._run(lambda: self._reader_worker(books, update_from=old, was_pro=shelf.reader_pro))

    def _on_list_resize(self, _event) -> None:
        width = int(self.story_list.winfo_width() / self._scale())
        for row in self._rows:
            row.set_wrap(width)

    def remove_story(self, story: Story, on_psp: bool) -> None:
        if self._busy():
            return
        if story.comic:
            question = (f"Remove “{story.title}” from the PSP?\n\n"
                        "The comic is deleted from the memory stick, and your bookmark in it with it. "
                        "To read it again, add it once more.")
            if messagebox.askyesno("Remove comic", question, parent=self):
                self._run(lambda: self._remove_worker(story.title, lambda: delete_story(story.path), "the PSP"))
            return
        if on_psp:
            question = (f"Remove “{story.title}” from the PSP?\n\n"
                        "The story is deleted from the memory stick, and your bookmark in it with it. "
                        "To read it again, download it once more.")
        else:
            question = (f"Remove “{story.title}” from this computer?\n\n"
                        "This deletes the copy that was downloaded here. What is on the PSP is not touched.")
        if messagebox.askyesno("Remove story", question, parent=self):
            self._run(lambda: self._remove_worker(story.title, lambda: delete_story(story.path),
                                                  "the PSP" if on_psp else "this computer"))

    def _catalog_size(self, options, look, row: int) -> None:
        """How much of a listing a catalog takes: a link to a tag, a search or
        bookmarks makes one."""
        def set_size(choice: str) -> None:
            for pages in CATALOG_PAGES:
                if _pages_label(pages) == choice:
                    self.settings["catalog_pages"] = pages

        size = ctk.CTkFrame(options, fg_color="transparent")
        size.grid(row=row, column=0, columnspan=2, sticky="ew")
        size.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(size, text="A catalog takes a listing's first", text_color=TEXT, anchor="w",
                     font=look.text(13), height=30).grid(row=0, column=0, sticky="ew")
        pages = int(self.settings["catalog_pages"] or DEFAULT_PAGES)
        self.catalog_size = look.menu(size, [_pages_label(n) for n in CATALOG_PAGES],
                                      set_size, width=112, height=26)
        self.catalog_size.set(_pages_label(pages if pages in CATALOG_PAGES else DEFAULT_PAGES))
        self.catalog_size.grid(row=0, column=1, sticky="e")

    def remove_catalog(self, info: CatalogInfo, on_psp: bool) -> None:
        if self._busy():
            return
        if on_psp:
            question = (f"Remove the catalog “{info.name}” from the PSP?\n\n"
                        "Stories are not touched, and what was asked for from it stays asked for.")
        else:
            question = (f"Remove the catalog “{info.name}” from this computer?\n\n"
                        "What is on the PSP is not touched.")
        if messagebox.askyesno("Remove catalog", question, parent=self):
            self._run(lambda: self._remove_worker(info.name, lambda: delete_catalog(info.path),
                                                  "the PSP" if on_psp else "this computer"))

    # -- the PSP -----------------------------------------------------------

    def _list_targets(self, sticks: list[Path]) -> None:
        """Put the memory sticks that are there, and the folder chosen by hand, in the menu."""
        self._sticks = list(sticks)
        values = [f"{stick}  (memory stick)" for stick in self._sticks]
        custom = self.settings["psp_dir"]
        if custom and all(str(s) != custom for s in self._sticks):
            values.append(custom)
        values.append("Choose folder…")
        self.target_menu.configure(values=values)

    def _refresh_targets(self, announce: bool) -> None:
        """Look for memory sticks now (the Rescan button; it also happens by itself, see _watch_psp)."""
        self._list_targets(find_memory_sticks())
        if announce:
            found = len(self._sticks)
            self.log(f"Found {found} memory stick{'s' if found != 1 else ''}."
                     if found else f"No PSP memory stick found. {HOW_TO_CONNECT}, "
                                   "or choose a folder (for PPSSPP: its memstick folder).", "muted")
        if self._sticks and not psp_connected(self._books_dir):
            self._set_target(str(self._sticks[0]), announce)
        else:
            self._after_target(announce)    # a PSP that was just plugged in may be asking for stories

    def _on_target_menu(self, choice: str) -> None:
        if choice.startswith("Choose folder"):
            chosen = filedialog.askdirectory(
                title="Choose the memory stick (or PPSSPP's memstick folder)")
            if chosen:
                try:
                    # a folder chosen by hand becomes a memory stick: PSP/GAME/PSPJournal/books
                    resolve_books_dir(Path(chosen)).mkdir(parents=True, exist_ok=True)
                except OSError:
                    pass
            self._set_target(chosen or self.settings["psp_dir"])
        else:
            self._set_target(choice.split("  (memory stick)")[0])

    def _set_target(self, folder: str, announce: bool = True) -> None:
        if folder:
            self._books_dir = resolve_books_dir(Path(folder))
            self.settings["psp_dir"] = folder
            self.target_menu.set(_shorten(folder, 38))
            if announce:
                self.log(f"The PSP's stories are in {self._books_dir}", "muted")
        else:
            self._books_dir = None
            self.target_menu.set("Not set")
        self._after_target(announce)

    def _after_target(self, announce: bool = True) -> None:
        """The PSP was chosen, plugged in or pulled out: show how things are now."""
        self._connected = psp_connected(self._books_dir)
        self._show_target()
        self._show_psp_state()
        self._refresh_requests(announce)
        self.refresh_library()

    def _psp_changed(self, sticks: list[Path]) -> None:
        """A memory stick was plugged in or pulled out (see _watch_psp)."""
        was = self._connected
        self._list_targets(sticks)
        if sticks and not psp_connected(self._books_dir):
            # the first PSP ever, or the same one under another drive letter
            self._set_target(str(sticks[0]), announce=False)
        else:
            self._after_target()
        if self._connected != was:
            self.log("PSP connected." if self._connected else "PSP disconnected.", "muted")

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
        self._update_buttons()

    def _update_buttons(self) -> None:
        """Nothing that writes may be pressed while something is being written, or without the PSP."""
        idle = not self._busy()
        ready = idle and self._connected
        _enable(self.install_button, ready)
        _enable(self.requests_button, ready and bool(self._requests))
        for row in self._rows:
            for button, needs_psp in row.buttons:
                _enable(button, ready if needs_psp else idle)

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
        if self._no_psp():
            return                          # (the links stay in their box)
        self.links.delete("1.0", "end")
        books = self._books_dir
        self._run(lambda: self._download_worker(jobs, books))

    def import_files(self) -> None:
        if self._busy() or self._no_psp():
            return
        kinds = "*.epub *.mobi *.azw3 *.azw *.prc *.fb2 *.fbz *.zip *.docx *.txt *.md *.markdown *.html *.htm *.xhtml"
        comics = [("Comics", "*.cbz *.zip")] if edition.PRO else []
        names = filedialog.askopenfilenames(
            title=("Choose books (EPUB, Kindle, FB2, Word, text)" + (", comics (CBZ)" if comics else "")
                   + " or HTML files saved from AO3"),
            filetypes=[(ALL, kinds + (" *.cbz" if comics else ""))] + comics + [("All files", "*.*")])
        jobs = [Job(label=Path(n).name, file=Path(n)) for n in names]
        books = self._books_dir
        if jobs:
            self._run(lambda: self._download_worker(jobs, books))

    def move_one(self, story: Story) -> None:
        if not self._busy() and not self._no_psp():
            books = self._books_dir
            self._run(lambda: self._move_worker([story], [], books))

    def move_one_catalog(self, info: CatalogInfo) -> None:
        if not self._busy() and not self._no_psp():
            books = self._books_dir
            self._run(lambda: self._move_worker([], [info], books))

    def move_all(self) -> None:
        if not self._busy() and not self._no_psp():
            stories, catalogs = list(self._shelf.waiting_stories), list(self._shelf.waiting_catalogs)
            books = self._books_dir
            self._run(lambda: self._move_worker(stories, catalogs, books))

    def get_requests(self) -> None:
        """Download the stories the PSP asked for, onto the PSP."""
        if self._busy() or self._no_psp():
            return
        books = self._books_dir
        requests = read_requests(books)                 # as the list is now, not when last looked at
        if requests:
            self._run(lambda: self._requests_worker(requests, books))
        else:
            self._refresh_requests()

    def install_reader_app(self) -> None:
        if self._busy() or self._no_psp():
            return
        books = self._books_dir
        # The packaged program has no checkout to find a build in, and must not
        # go looking beside itself: an EBOOT.PBP in a Downloads folder could be
        # any PSP program.
        eboot = None if FROZEN else find_eboot(CHECKOUT)
        if eboot is None:
            # nothing built on this machine: fetch the released build
            self._run(lambda: self._reader_worker(books))
            return
        try:
            target = install_reader(eboot, books)
        except OSError as exc:
            self.log(f"Could not install the reader: {exc}", "bad")
            return
        self.log(f"Reader installed: {target}", "ok")
        self.refresh_library()

    def _run(self, target: Callable[[], None]) -> None:
        self._cancel = threading.Event()
        self.download_button.configure(text="Cancel")
        self.progress.set(0)
        self._worker = threading.Thread(target=target, daemon=True)
        self._worker.start()
        self._update_buttons()

    # -- worker threads (no Tk calls in here: only self._events.put) --------

    def _watch_psp(self, sticks: list[Path]) -> None:
        """Notice the PSP being plugged in or pulled out, so nobody has to press Rescan."""
        last = ([str(s) for s in sticks], psp_connected(self._books_dir))
        while not self._closing.wait(2.0):
            try:
                sticks = find_memory_sticks()
                now = ([str(s) for s in sticks], psp_connected(self._books_dir))
            except OSError:
                continue
            if now != last:
                last = now
                self._events.put(("psp", sticks))

    def _attempt(self, job: Job, index: int, total: int, fetcher: Fetcher, options: BundleOptions,
                 books: Path):
        """Run job number ``index`` of ``total``: fetch it and write it onto the PSP.

        Returns ``(result, None)``, or ``(None, error)`` after logging why
        not.  Only a cancellation is raised.  A result whose ``kept_back`` is
        set could not be written to the PSP and is on the computer instead.
        """
        put = self._events.put
        put(("job", index, total, job.label))
        try:
            result = run_job(
                job, books, options, fetcher=fetcher,
                allow_adult=bool(self.settings["allow_adult"]),
                on_status=lambda m: put(("status", m)),
                on_progress=lambda i, n: put(("progress", (index + i / max(n, 1)) / total)),
                catalog_root=books.parent, fallback_root=self.computer_dir,
                still_there=lambda: psp_connected(books),
                pages=int(self.settings["catalog_pages"] or DEFAULT_PAGES),
                # (what the Pro version's jobs go by: its choices in this window)
                **(edition.pro("window").job_options(self.settings) if edition.PRO else {}))
        except CancelledError:
            raise
        except (AdultContentError, ProRequiredError) as exc:
            put(("log", f"{job.label}: {exc}", "warn"))
            return None, exc
        except AO3Error as exc:
            put(("log", f"{job.label}: {exc}", "bad"))
            return None, exc
        except Exception as exc:                                      # noqa: BLE001
            put(("log", f"{job.label}: unexpected error: {exc!r}", "bad"))
            return None, exc
        comic = isinstance(result, ComicResult)
        story = not comic and not isinstance(result, CatalogResult)
        if comic:
            what = (f"“{result.title}” - {result.chapters} chapter{'s' if result.chapters != 1 else ''}, "
                    f"{result.pages:,} pages")
        elif story:
            what = (f"“{result.title}” by {result.author} - "
                    f"{result.chapters} chapters, {result.words:,} words")
        else:
            what = (f"the catalog “{result.name}” - {result.works:,} "
                    f"work{'s' if result.works != 1 else ''} to browse")
        if result.kept_back:
            put(("log", f"Could not write to the PSP ({result.kept_back}). Kept on this computer "
                        f"instead: {what}. Press Move to PSP once the PSP is connected.", "warn"))
        else:
            put(("log", f"{'Updated' if result.updated_existing else 'Saved'} {what} - on the PSP", "ok"))
            if story:
                try:                            # a story that was asked for on the PSP no longer is
                    remove_request(books, read_meta(result.path).get("work_id", ""))
                except OSError:
                    pass
        for warning in result.warnings:
            put(("log", warning, "warn"))
        put(("refresh",))
        return result, None

    def _bundle_options(self) -> BundleOptions:
        return BundleOptions(include_notes=bool(self.settings["include_notes"]),
                             ascii_punctuation=bool(self.settings["ascii_punctuation"]))

    def _download_worker(self, jobs: list[Job], books: Path) -> None:
        put = self._events.put
        options = self._bundle_options()
        fetcher = Fetcher(on_status=lambda m: put(("status", m)), cancel=self._cancel)
        done = 0
        try:
            for index, job in enumerate(jobs):
                if self._cancel.is_set():
                    break
                result, error = self._attempt(job, index, len(jobs), fetcher, options, books)
                if error is None and not result.kept_back:
                    done += 1
        except CancelledError:
            put(("log", "Cancelled.", "muted"))
        put(("finished", f"{done} of {len(jobs)} on the PSP." if len(jobs) > 1 else ""))

    def _requests_worker(self, requests: list[Request], books: Path) -> None:
        """Download what was asked for on the PSP, onto the PSP."""
        put = self._events.put
        options = self._bundle_options()
        fetcher = Fetcher(on_status=lambda m: put(("status", m)), cancel=self._cancel)
        done = 0
        try:
            for index, request in enumerate(requests):
                if self._cancel.is_set():
                    break
                job = Job(label=request.label, work_id=request.work_id)
                result, error = self._attempt(job, index, len(requests), fetcher, options, books)
                if isinstance(error, WorkNotFoundError):
                    # deleted or hidden since the catalog was made: asking again will not help
                    try:
                        remove_request(books, request.work_id)
                        put(("log", f"“{request.label}” was taken off the PSP's list of requests.", "muted"))
                    except OSError:
                        pass
                # anything else that failed stays on the list, for the next time
                if error is None and not result.kept_back:
                    done += 1
                    try:
                        remove_request(books, request.work_id)      # (writing it does this too)
                    except OSError:
                        pass
        except CancelledError:
            put(("log", "Cancelled.", "muted"))
        put(("finished", f"{done} of the {_stories(len(requests))} asked for "
                         f"{'is' if done == 1 else 'are'} on the PSP now."))

    def _move_worker(self, stories: list[Story], catalogs: list[CatalogInfo], books: Path) -> None:
        """Put what is still on the computer on the PSP, and remove it here."""
        put = self._events.put
        total = len(stories) + len(catalogs)
        moved = copied = 0
        for index, story in enumerate(stories):
            if self._cancel.is_set():
                break
            put(("status", f"Moving “{story.title}” to the PSP…"))
            try:
                move_to_psp(story.path, books,
                            progress=lambda i, n, k=index: put(("progress", (k + i / max(n, 1)) / total)))
            except OSError as exc:
                put(("log", f"Could not move “{story.title}”: {exc.strerror or exc}", "bad"))
                continue
            moved += 1
            put(("log", f"Moved “{story.title}” to the PSP.", "ok"))
        for info in catalogs:
            if self._cancel.is_set():
                break
            try:
                move_catalog(info.path, books)
            except OSError as exc:
                put(("log", f"Could not move the catalog “{info.name}”: {exc.strerror or exc}", "bad"))
                continue
            copied += 1
            put(("log", f"Moved the catalog “{info.name}” to the PSP.", "ok"))
        parts = ([_stories(moved)] if moved else []) + \
                ([f"{copied} catalog{'s' if copied != 1 else ''}"] if copied else [])
        put(("refresh",))
        put(("finished", f"{' and '.join(parts)} moved to the PSP." if parts else ""))

    def _remove_worker(self, name: str, remove: Callable[[], None], where: str) -> None:
        put = self._events.put
        put(("status", f"Removing “{name}”…"))
        try:
            remove()
        except OSError as exc:
            put(("log", f"Could not remove “{name}”: {exc.strerror or exc}", "bad"))
        else:
            put(("log", f"Removed “{name}” from {where}.", "muted"))
        put(("refresh",))
        put(("finished", ""))

    def _reader_worker(self, books: Path, update_from: Optional[tuple[int, ...]] = None,
                       was_pro: bool = False) -> None:
        """Install the reader released with this version; ``update_from`` replaces an older one
        (``was_pro``: that one is the Pro version's)."""
        put = self._events.put
        put(("status", "Updating the reader app…" if update_from else "Downloading the reader app…"))
        # run from the source, a reader built here is the one that goes with it
        eboot = None if FROZEN else find_eboot(CHECKOUT)
        if eboot is None and edition.PRO:
            eboot = edition.pro().reader()      # the Pro version carries its reader
        if eboot is None:
            try:
                eboot = fetch_reader(downloads_root(), __version__)
            except ReaderDownloadError as exc:
                eboot = downloaded_reader(downloads_root())
                if eboot is None:
                    put(("log", f"Could not download the reader app: {exc}.", "bad"))
                    put(("finished", ""))
                    return
                put(("log", f"Could not check for a newer reader app ({exc}); "
                            "using the one downloaded earlier.", "warn"))
        new = reader_version(eboot)
        if update_from and (new is None or (new, reader_is_pro(eboot)) <= (update_from, was_pro)):
            put(("log", f"There is no newer reader app than the PSP's {_dotted(update_from)} "
                        "to put on it yet.", "muted"))
            put(("finished", ""))
            return
        try:
            target = install_reader(eboot, books)
        except OSError as exc:
            put(("log", f"Could not install the reader: {exc.strerror or exc}", "bad"))
            put(("finished", ""))
            return
        if update_from:
            put(("log", f"The reader app on the PSP is updated to {_dotted(new)}. "
                        "Its stories, bookmarks and settings are kept.", "ok"))
            done = "Reader app updated"
        else:
            put(("log", f"Reader installed: {target}", "ok"))
            done = "Reader app installed"
        put(("refresh",))
        put(("finished", done))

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
                elif kind == "library":
                    if event[1] == self._listing:   # (an older listing has been overtaken)
                        self._show_library(event[2])
                elif kind == "psp":
                    self._psp_changed(event[1])
                elif kind == "finished":
                    self.progress.set(1.0 if event[1] or not self._cancel.is_set() else 0)
                    self.set_status(event[1])
                    self.download_button.configure(text="Download to PSP")
                    self._worker = None
                    self._refresh_requests()        # (also brings the buttons back)
        except queue.Empty:
            pass
        self.after(80, self._drain_events)

    def _on_close(self) -> None:
        self._cancel.set()
        self.destroy()

    def destroy(self) -> None:
        self._closing.set()                         # (the thread that watches for the PSP)
        super().destroy()


def _dotted(version: tuple[int, ...]) -> str:
    """``(1, 4, 0)`` as ``1.4.0``."""
    return ".".join(str(part) for part in version)


def _shorten(text: str, limit: int) -> str:
    """Middle-ellipsis for long paths."""
    if len(text) <= limit:
        return text
    keep = (limit - 1) // 2
    return text[:keep] + "…" + text[-(limit - 1 - keep):]


def run(output_dir: Optional[Path] = None) -> int:
    try:
        app = App(output_dir)
    except NoDisplayError as exc:
        print(no_display_message(str(exc)), file=sys.stderr)
        return 2
    app.mainloop()
    return 0


def self_test() -> int:
    """Open the window, let it draw once, and close it again.

    This is how a packaged build is checked: it fails if Tk, the theme files
    or the fonts did not make it into the package.  Preferences are
    throw-away, so the user's own are neither read nor written, and the
    library shown is an empty folder standing in for a PSP.
    """
    import tempfile

    with tempfile.TemporaryDirectory() as tmp:
        stick = Path(tmp) / "stick"
        resolve_books_dir(stick).mkdir(parents=True)
        settings = Settings(Path(tmp) / "settings.json")
        settings.data["psp_dir"] = str(stick)
        try:
            app = App(output_dir=Path(tmp) / "computer", settings=settings)
        except NoDisplayError as exc:
            print(no_display_message(str(exc)), file=sys.stderr)
            print("self-test failed: no display")
            return 2
        app.refresh_library(wait=True)
        app.update()
        widgets = len(app.winfo_children())
        connected = app._connected
        app.destroy()
    if not connected:
        print("self-test failed: the folder standing in for a PSP was not found")
        return 1
    print(f"self-test passed: the window opened ({widgets} panels)")
    return 0
