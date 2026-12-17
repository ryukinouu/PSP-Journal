# PSP-Journal - desktop build, for development and tests.
#
# Needs a C compiler, SDL2 and SDL2_ttf (Debian/Ubuntu: libsdl2-dev
# libsdl2-ttf-dev; MSYS2: mingw-w64-ucrt-x86_64-SDL2 and -SDL2_ttf).
#
#   make -f desktop.mk            build/desktop/pspjournal
#   make -f desktop.mk test       unit tests of the layout engine and the files (no SDL needed)
#   make -f desktop.mk shots      end-to-end test: scripted runs, checked, with screenshots
#
#   build/desktop/pspjournal DIR   run with DIR/books/ as the library
#
# Keys: arrows = D-pad, Z = Cross, X = Circle, T = Triangle, S = Square,
#       A / D = L / R, Space = Start, Tab = Select, [ ] = analog stick.

PKG_CONFIG ?= pkg-config

# The Pro version is built where its files are in the tree (../pro/psp_reader,
# which is not part of this repository), into build/desktop-pro; RAVEN_BASE=1
# builds this version there.
PRO   := $(if $(filter 1,$(RAVEN_BASE)),,$(wildcard ../pro/psp_reader))
BUILD := build/desktop$(if $(PRO),-pro)

MODULES := main platform gfx fonts markup stream layout library save ui reader util catalog
OBJS    := $(MODULES:%=$(BUILD)/%.o) $(BUILD)/assets.o
HEADERS := $(wildcard src/*.h)

WARN    := -std=gnu11 -Wall -Wextra
CFLAGS  ?= -O2 -g
SDL_CFLAGS := $(shell $(PKG_CONFIG) --cflags sdl2 SDL2_ttf)
SDL_LIBS   := $(shell $(PKG_CONFIG) --libs sdl2 SDL2_ttf)

# Sources the unit tests need: the layout engine, the library and the save
# files have no SDL dependency.
CORE := src/layout.c src/markup.c src/stream.c src/library.c src/save.c src/util.c src/catalog.c

.PHONY: all test shots clean
all: $(BUILD)/pspjournal

ifneq ($(PRO),)
include $(PRO)/desktop.mk
endif

$(BUILD)/pspjournal: $(OBJS)
	$(CC) $(LDFLAGS) -o $@ $^ $(SDL_LIBS) $(PRO_LIBS) -lm

$(BUILD)/%.o: src/%.c $(HEADERS) | $(BUILD)
	$(CC) $(WARN) $(CFLAGS) -DSDL_MAIN_HANDLED $(SDL_CFLAGS) $(PRO_CFLAGS) -c -o $@ $<

$(BUILD)/assets.o: src/assets.S $(wildcard assets/fonts/*.ttf assets/fonts/*.otf) | $(BUILD)
	$(CC) -c -o $@ $<

$(BUILD)/test_layout: tests/test_layout.c $(CORE) $(HEADERS) | $(BUILD)
	$(CC) $(WARN) -g -Isrc $(PRO_CFLAGS) $(PRO_TEST_CFLAGS) -o $@ tests/test_layout.c $(CORE) $(PRO_LIBS)

test: $(BUILD)/test_layout $(PRO_SAMPLES)
	$(BUILD)/test_layout $(BUILD)

# End-to-end test: plays tests/autotest.txt against the sample story with no
# window (SDL's dummy video driver), then compares what was on screen at each
# stop with tests/autotest.expected.  The run ends by removing the story, so
# that must be gone from the folder and nothing else.  The screenshots are
# left in build/shots/shots/.
ifeq ($(PRO),)
shots: $(BUILD)/pspjournal
	rm -rf build/shots
	mkdir -p build/shots/books build/shots/catalog
	cp -r tests/sample_story build/shots/books/Sample_Story
	cp tests/sample_catalog/*.txt build/shots/catalog/
	cp tests/autotest.txt build/shots/autotest.txt
	SDL_VIDEODRIVER=dummy SDL_RENDER_DRIVER=software $(BUILD)/pspjournal build/shots
	test -f build/shots/shots/done.txt
	diff -u --strip-trailing-cr tests/autotest.expected build/shots/shots/states.txt
	diff -u --strip-trailing-cr tests/requests.expected build/shots/shots/requests.txt
	test ! -e build/shots/books/Sample_Story
	test -d build/shots/books
	test "$$(ls build/shots/catalog)" = Bookmarks_by_harrow_reader.txt
	$(MAKE) -f desktop.mk shots-shelf

# A comic on the shelf (tests/autotest_shelf.txt): listed, not opened and not
# removed.  It must be there afterwards as it was.
.PHONY: shots-shelf
shots-shelf: $(BUILD)/pspjournal
	rm -rf build/shots_shelf
	mkdir -p build/shots_shelf/books build/shots_shelf/comics
	cp -r tests/sample_story build/shots_shelf/books/Sample_Story
	cp -r tests/sample_shelf build/shots_shelf/comics/Night_Tide
	cp tests/autotest_shelf.txt build/shots_shelf/autotest.txt
	SDL_VIDEODRIVER=dummy SDL_RENDER_DRIVER=software $(BUILD)/pspjournal build/shots_shelf
	test -f build/shots_shelf/shots/done.txt
	diff -u --strip-trailing-cr tests/autotest_shelf.expected build/shots_shelf/shots/states.txt
	test "$$(ls build/shots_shelf/comics/Night_Tide)" = meta.txt
endif

$(BUILD):
	mkdir -p $@

clean:
	rm -rf build
