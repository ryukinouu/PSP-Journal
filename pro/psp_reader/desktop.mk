# Part of PSP-Journal Pro. Copyright (C) 2026 Mahir Hassan. Licensed under GPL-3.0-or-later (see LICENSE).

# The Pro version's part of psp_reader/desktop.mk, which includes this file
# where it is in the tree: the comic view and browsing are built in, their
# unit tests run with the others, and the scripted tours are the ones here.

PRO_MODULES := comic comicview
OBJS    += $(PRO_MODULES:%=$(BUILD)/%.o)
HEADERS += $(wildcard $(PRO)/src/*.h $(PRO)/src/*.inc $(PRO)/tests/*.inc)
CORE    += $(PRO)/src/comic.c
# libjpeg decodes the pictures of a comic (Debian/Ubuntu: libjpeg-dev; MSYS2:
# mingw-w64-ucrt-x86_64-libjpeg-turbo)
PRO_LIBS   := -ljpeg
PRO_CFLAGS := -DRAVEN_PRO -Isrc -I$(PRO)/src
# The unit tests read the samples from one folder: the story's beside the comics'.
PRO_TEST_CFLAGS := -I$(PRO)/tests -DPRO_TESTS='"$(BUILD)/samples/"'
PRO_SAMPLES     := $(BUILD)/samples

$(BUILD)/%.o: $(PRO)/src/%.c $(HEADERS) | $(BUILD)
	$(CC) $(WARN) $(CFLAGS) -DSDL_MAIN_HANDLED $(SDL_CFLAGS) $(PRO_CFLAGS) -c -o $@ $<

.PHONY: $(BUILD)/samples
$(BUILD)/samples: | $(BUILD)
	rm -rf $@
	mkdir -p $@
	cp -r tests/sample_story tests/sample_catalog $(PRO)/tests/sample_comic $(PRO)/tests/sample_webtoon $@/

# End-to-end test: plays $(PRO)/tests/autotest.txt against the sample story and the
# sample catalogs with no window (SDL's dummy video driver), then compares
# what was on screen at each stop with $(PRO)/tests/autotest.expected, and the
# stories it asked for with $(PRO)/tests/requests.expected.  The run ends by removing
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
	$(MAKE) -f desktop.mk shots-comics

# The same for comics: plays $(PRO)/tests/autotest_comics.txt against the two sample
# comics, with the sample story beside them, and compares with
# $(PRO)/tests/autotest_comics.expected.  This run ends by removing the webtoon: it
# must be gone, the other comic must have its bookmark, and the story must be
# as it was.  The screenshots are left in build/shots_comics/shots/.
.PHONY: shots-comics
shots-comics: $(BUILD)/pspjournal
	rm -rf build/shots_comics
	mkdir -p build/shots_comics/books build/shots_comics/comics
	cp -r tests/sample_story build/shots_comics/books/Sample_Story
	cp -r $(PRO)/tests/sample_comic build/shots_comics/comics/Paper_Lanterns
	cp -r $(PRO)/tests/sample_webtoon build/shots_comics/comics/Night_Tide
	cp $(PRO)/tests/autotest_comics.txt build/shots_comics/autotest.txt
	: > build/shots_comics/timings.txt
	SDL_VIDEODRIVER=dummy SDL_RENDER_DRIVER=software $(BUILD)/pspjournal build/shots_comics
	test -f build/shots_comics/shots/done.txt
	grep -c 'frames in a row' build/shots_comics/timings.txt
	diff -u --strip-trailing-cr $(PRO)/tests/autotest_comics.expected build/shots_comics/shots/states.txt
	test ! -e build/shots_comics/comics/Night_Tide
	test -f build/shots_comics/comics/Paper_Lanterns/save.dat
	test "$$(ls build/shots_comics/comics/Paper_Lanterns | wc -l)" = 5
	test "$$(ls build/shots_comics/books/Sample_Story | wc -l)" = 5

