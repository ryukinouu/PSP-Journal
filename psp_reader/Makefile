# PSP-Journal - PSP build (pspdev toolchain).
#
# From the repository root:
#
#   docker run --rm -v "$PWD":/src -w /src/psp_reader pspdev/pspdev make
#
# This produces EBOOT.PBP in this folder.  `make dist` also lays out the
# folder to copy to the Memory Stick in ../dist/PSPJournal/.
#
# For a build that runs on your computer instead, see desktop.mk.

TARGET = PSPJournal

OBJS = src/main.o src/platform.o src/gfx.o src/fonts.o src/markup.o \
       src/stream.o src/layout.o src/library.o src/save.o src/catalog.o \
       src/ui.o src/reader.o src/util.o src/assets.o

# The Pro version is built where its files are in the tree (../pro/psp_reader,
# which is not part of this repository); RAVEN_BASE=1 builds this version there.
PRO := $(if $(filter 1,$(RAVEN_BASE)),,$(wildcard ../pro/psp_reader))
ifneq ($(PRO),)
include $(PRO)/psp.mk
endif

# SDL_MAIN_HANDLED: we supply main() and the HOME-button callback ourselves,
# so the reading position can be saved before the app exits (src/platform.c).
# pkg-config knows what SDL2 and SDL2_ttf need (FreeType, the GU libraries,
# ...).  It also lists -pthread, which psp-gcc does not accept: threads are
# part of the PSP's C library and need no flag.
SDL_CFLAGS := $(filter-out -pthread,$(shell psp-pkg-config --cflags SDL2_ttf sdl2))
SDL_LIBS   := $(filter-out -pthread,$(shell psp-pkg-config --static --libs SDL2_ttf sdl2))

CFLAGS = -O2 -G0 -std=gnu11 -Wall -Wextra -DSDL_MAIN_HANDLED $(SDL_CFLAGS) $(PRO_CFLAGS)
LIBS   = $(SDL_LIBS) $(PRO_LIBS) -lpsprtc -lpsppower -lpspctrl -lm

BUILD_PRX       = 1
# Do not ask for the extra memory of the PSP-2000 and later: the reader needs
# a few megabytes, and this way it behaves the same on every model.
PSP_LARGE_MEMORY = 0
EXTRA_TARGETS   = EBOOT.PBP
PSP_EBOOT_TITLE = PSP-Journal
PSP_EBOOT_ICON  = assets/ICON0.PNG
PSP_EBOOT_PIC1  = assets/PIC1.PNG

PSPSDK = $(shell psp-config --pspsdk-path)
include $(PSPSDK)/lib/build.mak

# The fonts are embedded with .incbin: rebuild when they change.
src/assets.o: src/assets.S $(wildcard assets/fonts/*.ttf assets/fonts/*.otf)

# Every source includes a few of the headers; rebuilding all of them when
# one changes keeps this file simple and the build correct.
$(filter-out src/assets.o,$(OBJS)): $(wildcard src/*.h) $(PRO_HEADERS)

# The application is another program in each version: it is built again when
# the version asked for is not the one that was built last.
VERSION_MARK := src/.$(if $(PRO),pro,base)-version
src/main.o: $(VERSION_MARK)
$(VERSION_MARK):
	rm -f src/.*-version
	touch $@

.PHONY: dist
dist: EBOOT.PBP
	mkdir -p $(addprefix ../dist/PSPJournal/,books catalog $(PRO_FOLDERS))
	cp EBOOT.PBP ../dist/PSPJournal/EBOOT.PBP
