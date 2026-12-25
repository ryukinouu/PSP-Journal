# Part of PSP-Journal Pro. Copyright (C) 2026 Mahir Hassan. Licensed under GPL-3.0-or-later (see LICENSE).

# The Pro version's part of psp_reader/Makefile, which includes this file where
# it is in the tree.

OBJS += $(PRO)/src/comic.o $(PRO)/src/comicview.o
PRO_CFLAGS  := -DRAVEN_PRO -Isrc -I$(PRO)/src
PRO_HEADERS := $(wildcard $(PRO)/src/*.h $(PRO)/src/*.inc)
# libjpeg decodes the pictures of a comic (comic.c); it comes with pspdev.
PRO_LIBS    := -ljpeg
# the folders beside books/ in a memory stick's PSPJournal folder
PRO_FOLDERS := comics
