/*
 * Embeds the fonts in the executable, so EBOOT.PBP is the whole app: nothing
 * to copy next to it and nothing that can go missing on the memory stick.
 *
 * Each file becomes two symbols, NAME and NAME_end.  Paths are relative to
 * psp_reader/ (the directory make runs in).
 */

.macro blob name, file
    .balign 16
    .global \name
\name:
    .incbin "\file"
    .global \name\()_end
\name\()_end:
.endm

    .section .rodata

    blob font_serif_regular,     "assets/fonts/ReaderSerif-Regular.ttf"
    blob font_serif_bold,        "assets/fonts/ReaderSerif-Bold.ttf"
    blob font_serif_italic,      "assets/fonts/ReaderSerif-Italic.ttf"
    blob font_serif_bolditalic,  "assets/fonts/ReaderSerif-BoldItalic.ttf"
    blob font_sans_regular,      "assets/fonts/ReaderSans-Regular.ttf"
    blob font_sans_bold,         "assets/fonts/ReaderSans-Bold.ttf"
    blob font_sans_italic,       "assets/fonts/ReaderSans-Italic.ttf"
    blob font_sans_bolditalic,   "assets/fonts/ReaderSans-BoldItalic.ttf"
    blob font_classic_regular,   "assets/fonts/ReaderClassic-Regular.ttf"
    blob font_classic_bold,      "assets/fonts/ReaderClassic-Bold.ttf"
    blob font_classic_italic,    "assets/fonts/ReaderClassic-Italic.ttf"
    blob font_classic_bolditalic, "assets/fonts/ReaderClassic-BoldItalic.ttf"
    blob font_slab_regular,      "assets/fonts/ReaderSlab-Regular.ttf"
    blob font_slab_bold,         "assets/fonts/ReaderSlab-Bold.ttf"
    blob font_slab_italic,       "assets/fonts/ReaderSlab-Italic.ttf"
    blob font_slab_bolditalic,   "assets/fonts/ReaderSlab-BoldItalic.ttf"
    blob font_rounded_regular,   "assets/fonts/ReaderRounded-Regular.ttf"
    blob font_rounded_bold,      "assets/fonts/ReaderRounded-Bold.ttf"
    blob font_rounded_italic,    "assets/fonts/ReaderRounded-Italic.ttf"
    blob font_rounded_bolditalic, "assets/fonts/ReaderRounded-BoldItalic.ttf"
    blob font_dyslexic_regular,  "assets/fonts/ReaderDyslexic-Regular.otf"
    blob font_dyslexic_bold,     "assets/fonts/ReaderDyslexic-Bold.otf"
    blob font_dyslexic_italic,   "assets/fonts/ReaderDyslexic-Italic.otf"
    blob font_dyslexic_bolditalic, "assets/fonts/ReaderDyslexic-BoldItalic.otf"
    blob font_mono_regular,      "assets/fonts/ReaderMono-Regular.ttf"
    blob font_symbols,           "assets/fonts/ReaderSymbols-Regular.ttf"
    blob font_emoji,             "assets/fonts/ReaderEmoji-Regular.ttf"

#if defined(__linux__) && defined(__ELF__)
    .section .note.GNU-stack, "", %progbits
#endif
