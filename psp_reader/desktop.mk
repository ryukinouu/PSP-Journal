# PSP-Journal - desktop build, for development and tests.
#
# Needs a C compiler, SDL2 and SDL2_ttf (Debian/Ubuntu: libsdl2-dev
# libsdl2-ttf-dev; MSYS2: mingw-w64-ucrt-x86_64-SDL2 and -SDL2_ttf).
#
#   make -f desktop.mk            build/desktop/pspjournal
#   make -f desktop.mk test       unit tests of the layout engine (no SDL needed)
#   make -f desktop.mk shots      end-to-end test: scripted run, checked, with screenshots
#
#   build/desktop/pspjournal DIR   run with DIR/books/ as the library
#
# Keys: arrows = D-pad, Z = Cross, X = Circle, T = Triangle, S = Square,
#       A / D = L / R, Space = Start, Tab = Select, [ ] = analog stick.

PKG_CONFIG ?= pkg-config
BUILD      := build/desktop

MODULES := main platform gfx fonts markup stream layout library catalog save ui reader util
OBJS    := $(MODULES:%=$(BUILD)/%.o) $(BUILD)/assets.o
HEADERS := $(wildcard src/*.h)

WARN    := -std=gnu11 -Wall -Wextra
CFLAGS  ?= -O2 -g
SDL_CFLAGS := $(shell $(PKG_CONFIG) --cflags sdl2 SDL2_ttf)
SDL_LIBS   := $(shell $(PKG_CONFIG) --libs sdl2 SDL2_ttf)

# Sources the unit tests need: the layout engine, the library, the catalog
# reader and the save files have no SDL dependency.
CORE := src/layout.c src/markup.c src/stream.c src/library.c src/catalog.c src/save.c src/util.c

.PHONY: all test shots clean
all: $(BUILD)/pspjournal

$(BUILD)/pspjournal: $(OBJS)
	$(CC) $(LDFLAGS) -o $@ $^ $(SDL_LIBS) -lm

$(BUILD)/%.o: src/%.c $(HEADERS) | $(BUILD)
	$(CC) $(WARN) $(CFLAGS) -DSDL_MAIN_HANDLED $(SDL_CFLAGS) -c -o $@ $<

$(BUILD)/assets.o: src/assets.S $(wildcard assets/fonts/*.ttf assets/fonts/*.otf) | $(BUILD)
	$(CC) -c -o $@ $<

$(BUILD)/test_layout: tests/test_layout.c $(CORE) $(HEADERS) | $(BUILD)
	$(CC) $(WARN) -g -Isrc -o $@ tests/test_layout.c $(CORE)

test: $(BUILD)/test_layout
	$(BUILD)/test_layout $(BUILD)

# End-to-end test: plays tests/autotest.txt against the sample story and the
# sample catalogs with no window (SDL's dummy video driver), then compares
# what was on screen at each stop with tests/autotest.expected, and the
# stories it asked for with tests/requests.expected.  The run ends by removing
# a catalog and the story, so those must be gone from the folder and nothing
# else.  The screenshots are left in build/shots/shots/.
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

$(BUILD):
	mkdir -p $@

clean:
	rm -rf build
