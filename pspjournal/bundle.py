"""Writes a story to disk in the PSP reader's format (docs/FORMAT.md).

    output/<Title>/
        meta.txt     key: value facts + the table of contents
        about.txt    a formatted "about this story" page
        ch01.txt     one file per chapter, in the reader's block markup
        ch02.txt
        ...
        save.dat     written by the PSP (reading position); never touched here
"""

from __future__ import annotations

import datetime as _dt
import re
import shutil
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Optional

from . import FORMAT_VERSION
from .ao3 import Chapter, Work
from .convert import Block, BlockStyle, Converter, Inline, plain_text, render_blocks
from .css import StyleSheet
from .textnorm import Normalizer, slugify

__all__ = ["BundleOptions", "BundleResult", "write_bundle", "read_meta"]

ProgressCallback = Callable[[int, int], None]

_NOTE = BlockStyle(quote=1, dim=True)
_WORDS = re.compile(r"[^\W_]+(?:['’-][^\W_]+)*")

# Order and labels of the facts shown on the About page.
_ABOUT_FIELDS = (
    ("fandoms", "Fandom"), ("rating", "Rating"), ("warnings", "Warnings"),
    ("categories", "Category"), ("relationships", "Relationships"),
    ("characters", "Characters"), ("tags", "Tags"), ("series", "Series"),
    ("language", "Language"), ("publisher", "Publisher"), ("published", "Published"),
    ("updated", "Updated"), ("status", "Status"),
)
_META_KEYS = ("fandoms", "rating", "warnings", "categories", "relationships", "characters",
              "tags", "series", "language", "publisher", "published", "updated", "status")


@dataclass
class BundleOptions:
    include_notes: bool = True          # author's notes and chapter summaries
    ascii_punctuation: bool = False     # flatten curly quotes / dashes / ellipses


@dataclass
class BundleResult:
    path: Path
    title: str
    author: str
    chapters: int
    words: int
    updated_existing: bool = False
    warnings: list[str] = field(default_factory=list)
    # why it is in the folder on the computer and not on the PSP ("" when it
    # is where it was meant to go): see pipeline.run_job
    kept_back: str = ""


# ---------------------------------------------------------------------------

def _heading(text: str, level: int, align: str = "l") -> Block:
    return Block("text", BlockStyle(heading=level, align=align), [[(text, Inline())]])


def _para(text: str, style: Optional[BlockStyle] = None) -> Block:
    return Block("text", style or BlockStyle(), [[(text, Inline())]])


def _one_line(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


def count_words(blocks: list[Block]) -> int:
    return sum(len(_WORDS.findall(b.text())) for b in blocks if b.kind == "text")


def read_meta(story_dir: Path) -> dict[str, str]:
    """Read the ``key: value`` part of a story's meta.txt (not the chapter list)."""
    meta: dict[str, str] = {}
    try:
        with open(story_dir / "meta.txt", encoding="utf-8") as fh:
            for line in fh:
                line = line.rstrip("\n")
                if line.startswith("["):
                    break
                key, sep, value = line.partition(":")
                if sep:
                    meta[key.strip()] = value.strip()
    except OSError:
        pass
    return meta


def _choose_folder(out_root: Path, work: Work, title: str, author: str) -> tuple[Path, bool]:
    """Pick the story folder; reuse it when it already holds the same work.

    A story from AO3 is the same work when its number is the same.  A book from
    a file has no number: it is the same when title and author both are.
    """
    def same(path: Path) -> bool:
        existing = read_meta(path)
        if work.work_id:
            return existing.get("work_id") == work.work_id
        return existing.get("title") == title and (
            not work.source or existing.get("author") == author)

    base = slugify(title)
    candidates = [base]
    if work.work_id:
        candidates.append(f"{base}_{work.work_id}")
    for name in candidates:
        path = out_root / name
        if not path.exists():
            return path, False
        if same(path):
            return path, True
    n = 2
    while (out_root / f"{base}_{n}").exists():
        # (a book's only other name is a numbered one: two books with one
        # title, or with titles that have no letter a folder's name may have)
        if work.source and same(out_root / f"{base}_{n}"):
            return out_root / f"{base}_{n}", True
        n += 1
    return out_root / f"{base}_{n}", False


class _Writer:
    def __init__(self, work: Work, options: BundleOptions) -> None:
        self.work = work
        self.options = options
        self.norm = Normalizer(ascii_punctuation=options.ascii_punctuation)
        self.conv = Converter(StyleSheet(work.skin_css), self.norm, colours=not work.source)

    def clean(self, text: str) -> str:
        return _one_line(self.norm.clean(text))

    def notes(self, label: str, element) -> list[Block]:
        if element is None:
            return []
        blocks = self.conv.convert(element, _NOTE)
        if not blocks:
            return []
        return [_heading(label, 3)] + blocks

    def chapter(self, ch: Chapter, total: int) -> tuple[list[Block], int]:
        title = self.clean(ch.title)
        if total == 1:
            heading = self.clean(self.work.title)
        elif self.work.source:
            # a book names its own chapters ("Letter 2", "Part One", "XIV")
            heading = title or f"Chapter {ch.number}"
        else:
            heading = f"Chapter {ch.number}: {title}" if title else f"Chapter {ch.number}"
        blocks: list[Block] = [_heading(heading, 1, "c")]

        if self.options.include_notes:
            front = self.notes("Summary", ch.summary) + self.notes("Notes", ch.notes)
            if front:
                blocks += front + [Block("hr")]

        body = self.conv.convert(ch.body)
        blocks += body

        if self.options.include_notes:
            back = self.notes("Notes", ch.end_notes)
            if ch.number == total:
                back += self.notes("End Notes" if back else "Notes", self.work.end_notes)
            if back:
                blocks += [Block("hr")] + back
        return blocks, count_words(body)

    def about(self, words: int, chapters: int) -> list[Block]:
        work = self.work
        blocks: list[Block] = [
            _heading(self.clean(work.title), 1, "c"),
            _para("by " + self.clean(work.author), BlockStyle(align="c")),
            Block("hr"),
        ]
        if work.summary is not None:
            summary = self.conv.convert(work.summary, BlockStyle(quote=1))
            if summary:
                blocks += [_heading("Summary", 3)] + summary

        facts: list[list[tuple[str, Inline]]] = []
        bold = Inline(bold=True)
        for key, label in _ABOUT_FIELDS:
            value = self.clean(work.meta.get(key, ""))
            if value:
                facts.append([(label + ": ", bold), (value, Inline())])
        planned = self.clean(work.meta.get("chapters", "")) or str(chapters)
        facts.append([("Chapters: ", bold), (planned, Inline())])
        facts.append([("Words: ", bold), (f"{words:,}", Inline())])
        blocks.append(_heading("Details", 3))
        # one block per fact: each wraps on its own and gets normal spacing
        blocks += [Block("text", BlockStyle(), [fact]) for fact in facts]

        if self.options.include_notes:
            blocks += self.notes("Notes", work.notes)
        if work.url:
            blocks += [Block("hr"), _para(work.url, BlockStyle(align="c", dim=True))]
        return blocks


def _write(path: Path, text: str) -> None:
    with open(path, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(text)
        if not text.endswith("\n"):
            fh.write("\n")


def write_bundle(work: Work, out_root: Path, options: Optional[BundleOptions] = None,
                 progress: Optional[ProgressCallback] = None) -> BundleResult:
    """Convert ``work`` and write its folder under ``out_root``."""
    options = options or BundleOptions()
    writer = _Writer(work, options)
    title = writer.clean(work.title) or "Untitled"
    author = writer.clean(work.author) or "Anonymous"

    out_root = Path(out_root)
    out_root.mkdir(parents=True, exist_ok=True)
    folder, existed = _choose_folder(out_root, work, title, author)
    try:
        return _fill(folder, existed, work, writer, title, author, progress)
    except OSError:
        # The memory stick was pulled out, or is full.  Half of a new story
        # is no story: the reader would list its chapters as one.  (A story
        # that was there before keeps its old meta.txt and stays readable.)
        if not existed:
            shutil.rmtree(folder, ignore_errors=True)
        raise


def _fill(folder: Path, existed: bool, work: Work, writer: _Writer, title: str, author: str,
          progress: Optional[ProgressCallback]) -> BundleResult:
    """Write the story's files into ``folder``; meta.txt, which makes it a story, last."""
    folder.mkdir(parents=True, exist_ok=True)

    total = len(work.chapters)
    width = max(2, len(str(total)))
    toc: list[tuple[str, int, str]] = []
    total_words = 0
    for index, chapter in enumerate(work.chapters, 1):
        chapter.number = index
        blocks, words = writer.chapter(chapter, total)
        name = f"ch{index:0{width}d}.txt"
        _write(folder / name, render_blocks(blocks))
        toc.append((name, words, writer.clean(chapter.title)))
        total_words += words
        if progress:
            progress(index, total)

    # A re-download may have fewer or differently numbered files than before.
    keep = {name for name, _, _ in toc}
    for old in folder.glob("ch*.txt"):
        if old.name not in keep and re.fullmatch(r"ch\d+\.txt", old.name):
            old.unlink()

    _write(folder / "about.txt", render_blocks(writer.about(total_words, total)))

    summary_blocks = writer.conv.convert(work.summary) if work.summary is not None else []
    lines = [
        f"format: {FORMAT_VERSION}",
        f"title: {title}",
        f"author: {author}",
    ]
    if work.source:
        lines.append(f"source: {work.source}")      # (readers pass over keys they do not know)
    else:
        lines += [f"work_id: {work.work_id}", f"url: {work.url}"]
    for key in _META_KEYS:
        value = writer.clean(work.meta.get(key, ""))
        if value:
            lines.append(f"{key}: {value}")
    lines += [
        f"words: {total_words}",
        f"chapters: {total}",
        f"chapters_planned: {writer.clean(work.meta.get('chapters', '')) or total}",
        f"downloaded: {_dt.date.today().isoformat()}",
        f"summary: {_one_line(plain_text(summary_blocks))}",
        "",
        "[chapters]",
    ]
    lines += [f"{name}\t{words}\t{ch_title}" for name, words, ch_title in toc]
    _write(folder / "meta.txt", "\n".join(lines))

    result = BundleResult(folder, title, author, total, total_words, updated_existing=existed)
    if work.partial:
        result.warnings.append(
            f"Only {total} of {work.meta.get('chapters', '?').split('/')[0]} posted chapters were "
            "in this page. Use the full-work view or AO3's Download > HTML to get all of them.")
    ratio = writer.norm.unsupported_ratio
    if ratio > 0.02:
        result.warnings.append(
            f"About {ratio:.0%} of this story uses characters the PSP reader's fonts cannot "
            "draw (for example Chinese, Japanese or Korean); they were replaced with '?'.")
    return result
