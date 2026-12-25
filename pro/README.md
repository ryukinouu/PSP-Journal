# PSP-Journal Pro

What the Pro version of PSP-Journal adds to the open-source one: comics (manga,
manhwa, manhua and webtoons).

Copyright (C) 2026 Mahir Hassan. Licensed under GPL-3.0-or-later, like the rest
of the repository (see LICENSE).

| Folder | What it is |
| --- | --- |
| `pspjournal_pro/` | The downloader's part: comics converted for the screen, the Raven Suite Pro check, and what these add to the window and the command line. `pspjournal/edition.py` finds it. |
| `psp_reader/src/` | The reader's part: the comic view. `psp_reader/Makefile` and `desktop.mk` build it in where it is in the tree (`-DRAVEN_PRO`). |
| `psp_reader/tests/` | The reader's unit tests, scripted tours and samples for these. |
| `tests/` | The downloader's tests for these. |
| `tools/` | The script that makes the sample comics. |
| `docs/FORMAT.md` | The file format of comics. |

```sh
python -m pytest tests pro/tests             # both versions' tests
make -C psp_reader -f desktop.mk test shots  # the Pro reader on the desktop: unit tests and tours
RAVEN_BASE=1 ...                             # any of these, and the builds, as the open-source version
```

The packaged program carries the Pro version of the reader: build it first (`make dist`
in `psp_reader`, with pspdev), copy `dist/PSPJournal/EBOOT.PBP` to
`pro/pspjournal_pro/reader/EBOOT.PBP`, then run PyInstaller. `psp_journal.spec` stops
when it is not there.

A release is a `v*` tag: `.github/workflows/pro-release.yml` builds and signs the
programs and publishes them in `raven-suite-pro-releases` as `read-vX.Y.Z`.
