"""The desktop application: paste AO3 links, get stories onto the PSP.

Layout
    left   "Add stories"  - paste links / import saved HTML, options, progress, activity log
    right  "Library"      - downloaded stories and catalogs, sending them to a memory stick,
                            and fetching the stories that were asked for on the PSP

All network and disk work happens on a worker thread; the UI thread only
drains a queue of events, so the window never freezes while AO3 makes us wait.
"""

from __future__ import annotations

import json
import os
import queue
import sys
import threading
import time
import tkinter as tk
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

# (light mode, dark mode)
ACCENT = ("#990000", "#B43A3A")
ACCENT_HOVER = ("#7A0000", "#953030")
CARD = ("#FFFFFF", "#232326")
PAGE = ("#F3F1EC", "#18181A")
MUTED = ("#6B6B6B", "#9A9A9E")
ROW = ("#F7F5F1", "#2B2B2F")
DISABLED = ("#D9D5CC", "#3A3A3F")
DISABLED_TEXT = ("#9A968E", "#77777C")
OK = ("#1E7B34", "#6CCB7F")
BAD = ("#B00020", "#FF8A8A")
WARN = ("#8A5A00", "#E5B769")

# How much of a listing a catalog takes: AO3 shows twenty works to a page,
# and every page is one request.
CATALOG_PAGES = (1, 2, 5, 10, 25)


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
        "appearance": "System",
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

    def __init__(self, master, item, title: str, lines: list[str], on_send: Callable,
                 on_delete: Callable, can_send: bool) -> None:
        super().__init__(master, fg_color=ROW, corner_radius=8)
        self.item = item
        self.grid_columnconfigure(0, weight=1)

        heading = ctk.CTkLabel(self, text=title, anchor="w", justify="left",
                               font=ctk.CTkFont(size=14, weight="bold"), wraplength=300)
        heading.grid(row=0, column=0, sticky="ew", padx=(12, 8), pady=(8, 0))
        self._labels = [heading]
        for number, line in enumerate(lines, 1):
            last = number == len(lines)             # the last line is the small print
            label = ctk.CTkLabel(self, text=line, anchor="w", justify="left", height=18,
                                 font=ctk.CTkFont(size=12), wraplength=300)
            if last:
                label.configure(text_color=MUTED)
            label.grid(row=number, column=0, sticky="ew", padx=(12, 8), pady=(0, 8 if last else 0))
            self._labels.append(label)

        self.send_button = ctk.CTkButton(
            self, text="Send to PSP", width=96, height=28, fg_color=ACCENT, hover_color=ACCENT_HOVER,
            command=lambda: on_send(item))
        _enable(self.send_button, can_send)
        self.send_button.grid(row=0, column=1, rowspan=len(lines) + 1, padx=(0, 6), pady=8)
        remove = ctk.CTkButton(
            self, text="Remove", width=70, height=28, fg_color="transparent", border_width=1,
            text_color=MUTED, border_color=MUTED, hover_color=("#E6E2DA", "#3A3A3F"),
            command=lambda: on_delete(item))
        remove.grid(row=0, column=2, rowspan=len(lines) + 1, padx=(0, 10), pady=8)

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
    bits = ["Catalog to browse on the PSP", works]
    if info.updated:
        bits.append(info.updated)
    return ["  ·  ".join(bits)]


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
        ctk.set_appearance_mode(self.settings["appearance"])
        super().__init__(fg_color=PAGE)

        if output_dir is not None and not self.settings["output_dir"]:
            self.settings["output_dir"] = str(output_dir)
        self.output_dir = Path(self.settings["output_dir"] or default_library())

        self.title("AO3 to PSP")
        if sys.platform == "win32" and ICON.is_file():
            try:
                self.iconbitmap(str(ICON))          # title bar and taskbar
            except tk.TclError:
                pass
        self.geometry("1040x700")
        self.minsize(900, 600)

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

        self._build_header()
        self._build_add_panel()
        self._build_library_panel()

        self._set_target(self.settings["psp_dir"], announce=False)
        self.refresh_library()
        self.bind("<Control-Return>", lambda e: self.start_download())
        self.protocol("WM_DELETE_WINDOW", self._on_close)
        self.after(80, self._drain_events)
        self.log("Ready. Paste an AO3 link and press Download.", "muted")
        self._refresh_requests()

    # -- construction ------------------------------------------------------

    def _build_header(self) -> None:
        header = ctk.CTkFrame(self, fg_color="transparent")
        header.grid(row=0, column=0, columnspan=2, sticky="ew", padx=20, pady=(16, 6))
        header.grid_columnconfigure(1, weight=1)
        ctk.CTkLabel(header, text="AO3 → PSP", font=ctk.CTkFont(size=24, weight="bold"),
                     text_color=ACCENT).grid(row=0, column=0, sticky="w")
        ctk.CTkLabel(header, text="Download stories from Archive of Our Own and read them on your PSP",
                     text_color=MUTED, font=ctk.CTkFont(size=13)
                     ).grid(row=0, column=1, sticky="w", padx=14, pady=(6, 0))
        self.appearance = ctk.CTkSegmentedButton(
            header, values=["Light", "Dark", "System"], command=self._set_appearance,
            selected_color=ACCENT, selected_hover_color=ACCENT_HOVER)
        self.appearance.set(self.settings["appearance"])
        self.appearance.grid(row=0, column=2, sticky="e")

    def _card(self, column: int, title: str) -> ctk.CTkFrame:
        card = ctk.CTkFrame(self, fg_color=CARD, corner_radius=14)
        pad = (20, 8) if column == 0 else (8, 20)
        card.grid(row=1, column=column, sticky="nsew", padx=pad, pady=(6, 20))
        card.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(card, text=title, font=ctk.CTkFont(size=16, weight="bold"), anchor="w"
                     ).grid(row=0, column=0, sticky="ew", padx=18, pady=(14, 2))
        return card

    def _build_add_panel(self) -> None:
        card = self._card(0, "Add stories")
        card.grid_rowconfigure(7, weight=1)

        ctk.CTkLabel(card, text="Paste AO3 links here, one per line: stories, or pages that list stories",
                     text_color=MUTED, anchor="w", font=ctk.CTkFont(size=12)
                     ).grid(row=1, column=0, sticky="ew", padx=18)
        self.links = ctk.CTkTextbox(card, height=96, wrap="none", border_width=1,
                                    font=ctk.CTkFont(size=13))
        self.links.grid(row=2, column=0, sticky="ew", padx=18, pady=(4, 8))

        buttons = ctk.CTkFrame(card, fg_color="transparent")
        buttons.grid(row=3, column=0, sticky="ew", padx=18)
        buttons.grid_columnconfigure(0, weight=1)
        self.download_button = ctk.CTkButton(
            buttons, text="Download", height=38, font=ctk.CTkFont(size=14, weight="bold"),
            fg_color=ACCENT, hover_color=ACCENT_HOVER, command=self.start_download)
        self.download_button.grid(row=0, column=0, sticky="ew")
        ctk.CTkButton(buttons, text="Paste", width=70, height=38, fg_color="transparent",
                      border_width=1, text_color=("gray20", "gray85"), border_color=MUTED,
                      hover_color=("#E6E2DA", "#3A3A3F"), command=self._paste
                      ).grid(row=0, column=1, padx=(8, 0))
        ctk.CTkButton(buttons, text="Import HTML file…", width=140, height=38,
                      fg_color="transparent", border_width=1, text_color=("gray20", "gray85"),
                      border_color=MUTED, hover_color=("#E6E2DA", "#3A3A3F"),
                      command=self.import_files).grid(row=0, column=2, padx=(8, 0))

        options = ctk.CTkFrame(card, fg_color="transparent")
        options.grid(row=4, column=0, sticky="ew", padx=18, pady=(12, 0))
        self.opt_notes = self._check(options, "Include author's notes and chapter summaries",
                                     "include_notes", 0)
        self.opt_ascii = self._check(options, "Plain ASCII punctuation (straight quotes, -- and ...)",
                                     "ascii_punctuation", 1)
        self.opt_adult = self._check(options, "Allow adult-rated works (I confirm I want to view them)",
                                     "allow_adult", 2)
        self.opt_send = self._check(options, "Send to the PSP automatically after downloading",
                                    "auto_send", 3)
        # a link to a tag, a search or bookmarks makes a catalog: how much of the listing to take
        size = ctk.CTkFrame(options, fg_color="transparent")
        size.grid(row=4, column=0, sticky="w", pady=(4, 0))
        ctk.CTkLabel(size, text="From a page that lists stories, make a catalog of the first",
                     font=ctk.CTkFont(size=12)).grid(row=0, column=0)
        pages = int(self.settings["catalog_pages"] or DEFAULT_PAGES)
        self.catalog_size = ctk.CTkOptionMenu(
            size, values=[_pages_label(n) for n in CATALOG_PAGES], width=104, height=24,
            font=ctk.CTkFont(size=12), command=self._set_catalog_size,
            fg_color=("#E3DFD6", "#3A3A3F"), button_color=("#CFCABF", "#4A4A50"),
            button_hover_color=("#BDB7AA", "#5A5A60"), text_color=("gray15", "gray90"))
        self.catalog_size.set(_pages_label(pages if pages in CATALOG_PAGES else DEFAULT_PAGES))
        self.catalog_size.grid(row=0, column=1, padx=(6, 0))

        self.progress = ctk.CTkProgressBar(card, height=8, progress_color=ACCENT)
        self.progress.set(0)
        self.progress.grid(row=5, column=0, sticky="ew", padx=18, pady=(14, 4))
        self.status = ctk.CTkLabel(card, text="", anchor="w", justify="left", text_color=MUTED,
                                   font=ctk.CTkFont(size=12), wraplength=380)
        self.status.grid(row=6, column=0, sticky="ew", padx=18)

        self.activity = ctk.CTkTextbox(card, wrap="word", border_width=0, fg_color=ROW,
                                       font=ctk.CTkFont(size=12), state="disabled")
        self.activity.grid(row=7, column=0, sticky="nsew", padx=18, pady=(8, 16))
        for tag, color in (("ok", OK), ("bad", BAD), ("warn", WARN), ("muted", MUTED)):
            self.activity.tag_config(tag, foreground=color[0])
        self._log_colors = {"ok": OK, "bad": BAD, "warn": WARN, "muted": MUTED}
        card.bind("<Configure>", lambda e: self.status.configure(wraplength=max(200, e.width - 40)))

    def _check(self, parent, text: str, key: str, row: int) -> ctk.CTkCheckBox:
        var = tk.BooleanVar(value=bool(self.settings[key]))
        box = ctk.CTkCheckBox(parent, text=text, variable=var, checkbox_width=18, checkbox_height=18,
                              fg_color=ACCENT, hover_color=ACCENT_HOVER, font=ctk.CTkFont(size=12),
                              command=lambda: self.settings.__setitem__(key, bool(var.get())))
        box.grid(row=row, column=0, sticky="w", pady=3)
        box.var = var
        return box

    def _build_library_panel(self) -> None:
        card = self._card(1, "Library")
        card.grid_rowconfigure(2, weight=1)

        top = ctk.CTkFrame(card, fg_color="transparent")
        top.grid(row=1, column=0, sticky="ew", padx=18)
        top.grid_columnconfigure(0, weight=1)
        self.folder_label = ctk.CTkLabel(top, text="", text_color=MUTED, anchor="w",
                                         font=ctk.CTkFont(size=12))
        self.folder_label.grid(row=0, column=0, sticky="ew")
        for col, (text, cmd) in enumerate((("Open", self._open_output), ("Change…", self._change_output)), 1):
            ctk.CTkButton(top, text=text, width=70, height=26, fg_color="transparent", border_width=1,
                          text_color=("gray20", "gray85"), border_color=MUTED,
                          hover_color=("#E6E2DA", "#3A3A3F"), command=cmd
                          ).grid(row=0, column=col, padx=(6, 0))

        self.story_list = ctk.CTkScrollableFrame(card, fg_color="transparent")
        self.story_list.grid(row=2, column=0, sticky="nsew", padx=10, pady=(8, 4))
        self.story_list.grid_columnconfigure(0, weight=1)
        self.empty_label = ctk.CTkLabel(
            self.story_list, text="No stories yet.\nDownloaded stories will appear here.",
            text_color=MUTED, font=ctk.CTkFont(size=13), justify="center")
        self.story_list.bind("<Configure>", self._on_list_resize)

        psp = ctk.CTkFrame(card, fg_color=ROW, corner_radius=10)
        psp.grid(row=3, column=0, sticky="ew", padx=18, pady=(4, 16))
        psp.grid_columnconfigure(1, weight=1)
        ctk.CTkLabel(psp, text="PSP", font=ctk.CTkFont(size=13, weight="bold")
                     ).grid(row=0, column=0, padx=(12, 8), pady=(10, 0), sticky="w")
        self.target_menu = ctk.CTkOptionMenu(
            psp, values=["Not set"], command=self._on_target_menu, height=28, dynamic_resizing=False,
            fg_color=("#E3DFD6", "#3A3A3F"), button_color=("#CFCABF", "#4A4A50"),
            button_hover_color=("#BDB7AA", "#5A5A60"), text_color=("gray15", "gray90"))
        self.target_menu.grid(row=0, column=1, sticky="ew", pady=(10, 0))
        ctk.CTkButton(psp, text="Rescan", width=64, height=28, fg_color="transparent", border_width=1,
                      text_color=("gray20", "gray85"), border_color=MUTED,
                      hover_color=("#E6E2DA", "#3A3A3F"), command=lambda: self._refresh_targets(True)
                      ).grid(row=0, column=2, padx=(6, 12), pady=(10, 0))
        self.target_label = ctk.CTkLabel(psp, text="", text_color=MUTED, anchor="w", justify="left",
                                         font=ctk.CTkFont(size=11), wraplength=420)
        self.target_label.grid(row=1, column=0, columnspan=3, sticky="ew", padx=12, pady=(2, 6))
        actions = ctk.CTkFrame(psp, fg_color="transparent")
        actions.grid(row=2, column=0, columnspan=3, sticky="ew", padx=12, pady=(0, 10))
        actions.grid_columnconfigure(0, weight=1)
        self.send_all_button = ctk.CTkButton(actions, text="Send all to PSP", height=30,
                                             fg_color=ACCENT, hover_color=ACCENT_HOVER,
                                             command=self.send_all)
        self.send_all_button.grid(row=0, column=0, sticky="ew")
        self.install_button = ctk.CTkButton(
            actions, text="Install reader app", width=130, height=30, fg_color="transparent",
            border_width=1, text_color=("gray20", "gray85"), border_color=MUTED,
            hover_color=("#E6E2DA", "#3A3A3F"), command=self.install_reader_app)
        self.install_button.grid(row=0, column=1, padx=(8, 0))
        # only there when the PSP has asked for stories (see _refresh_requests)
        self.requests_button = ctk.CTkButton(actions, text="", height=30, fg_color=ACCENT,
                                             hover_color=ACCENT_HOVER, command=self.get_requests)
        self.requests_button.grid(row=1, column=0, columnspan=2, sticky="ew", pady=(8, 0))
        self.requests_button.grid_remove()
        self._refresh_targets(False)

    # -- small helpers -----------------------------------------------------

    def _set_catalog_size(self, choice: str) -> None:
        for pages in CATALOG_PAGES:
            if _pages_label(pages) == choice:
                self.settings["catalog_pages"] = pages

    def _set_appearance(self, mode: str) -> None:
        ctk.set_appearance_mode(mode)
        self.settings["appearance"] = mode
        self.after(50, self._recolor_log)

    def _recolor_log(self) -> None:
        dark = ctk.get_appearance_mode() == "Dark"
        for tag, color in self._log_colors.items():
            self.activity.tag_config(tag, foreground=color[1 if dark else 0])

    def log(self, message: str, tag: str = "") -> None:
        self._recolor_log()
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
        self.folder_label.configure(text=_shorten(str(self.output_dir), 52))
        stories = list_stories(self.output_dir)
        catalogs = list_catalogs(self.output_dir)
        if not stories and not catalogs:
            self.empty_label.grid(row=0, column=0, pady=60)
        else:
            self.empty_label.grid_forget()
        can_send = self._books_dir is not None
        # catalogs first: there are few of them, and a new one should not hide under the stories
        for info in catalogs:
            self._rows.append(LibraryRow(self.story_list, info, info.name, _catalog_lines(info),
                                         self.send_catalog, self.remove_catalog, can_send))
        for story in stories:
            self._rows.append(LibraryRow(self.story_list, story, story.title, _story_lines(story),
                                         self.send_one, self.remove_story, can_send))
        for i, row in enumerate(self._rows):
            row.grid(row=i, column=0, sticky="ew", padx=4, pady=4)
        self._update_send_state()
        self.after(30, lambda: self._on_list_resize(None))

    def _on_list_resize(self, _event) -> None:
        width = self.story_list.winfo_width() - 230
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
        _enable(self.install_button, ready, accent=False)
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


def _enable(button: ctk.CTkButton, enabled: bool, accent: bool = True) -> None:
    """Enable or disable a button and make the difference visible."""
    if accent:
        button.configure(state="normal" if enabled else "disabled",
                         fg_color=ACCENT if enabled else DISABLED,
                         text_color_disabled=DISABLED_TEXT)
    else:
        button.configure(state="normal" if enabled else "disabled",
                         border_color=MUTED if enabled else DISABLED,
                         text_color_disabled=DISABLED_TEXT)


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
