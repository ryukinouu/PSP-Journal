from pspjournal.textnorm import NBSP, Normalizer, slugify


def clean(text, **kw):
    return Normalizer(**kw).clean(text)


def test_plain_ascii_is_untouched():
    assert clean("Hello, world! (1 + 1 = 2)") == "Hello, world! (1 + 1 = 2)"


def test_typographic_punctuation_is_kept_by_default():
    text = "“Quote” ‘single’ em—dash en–dash ellipsis…"
    assert clean(text) == text


def test_ascii_mode_flattens_punctuation():
    text = "“Quote” it’s em—dash en–dash wait… «hm»"
    assert clean(text, ascii_punctuation=True) == '"Quote" it\'s em--dash en-dash wait... "hm"'


def test_lookalike_dashes_and_quotes_are_canonicalised():
    assert clean("a‐b‑c‒d") == "a-b-c-d"          # hyphen variants
    assert clean("x―y") == "x—y"                      # horizontal bar -> em dash
    assert clean("5′ 10″") == "5' 10\""                # primes
    assert clean("‛reversed‟") == "‘reversed“"


def test_exotic_spaces_and_invisibles():
    assert clean("a b c　d") == "a b c d"
    assert clean("a b") == "a" + NBSP + "b"                 # narrow no-break space
    assert clean("zero​width‍﻿join­soft") == "zerowidthjoinsoft"
    assert clean("tab\there") == "tab here"
    assert clean("bell\x07\x00gone") == "bellgone"


def test_accented_latin_is_kept():
    text = "Zoë naïve café Łódź Ångström"
    assert clean(text) == text


def test_decomposed_accents_are_composed():
    assert clean("café") == "café"


def test_compatibility_forms_fold_to_plain_text():
    assert clean("Ｆｕｌｌｗｉｄｔｈ") == "Fullwidth"
    assert clean("\U0001d4ef\U0001d4ea\U0001d4f7\U0001d4ec\U0001d502") == "fancy"   # maths script
    assert clean("ﬁne ﬂow") == "fine flow"                              # ligatures


def test_emoji_sequences_are_simplified():
    n = Normalizer()
    assert n.clean("\U0001f44d\U0001f3fd") == "\U0001f44d"            # skin tone dropped
    assert n.clean("❤️") == "❤"                         # variation selector dropped
    assert n.clean("\U0001f1ef\U0001f1f5 \U0001f1fa\U0001f1f8") == "[JP] [US]"   # flags
    assert n.clean("1️⃣") == "1"                             # keycap


def test_unsupported_scripts_are_counted():
    n = Normalizer()
    assert n.clean("ab 日本 cd") == "ab ?? cd"
    assert sum(n.unsupported.values()) == 2
    assert 0 < n.unsupported_ratio < 1


def test_zalgo_is_tamed():
    out = clean("e" + "́̂̃̄̅̆" + "nd")
    assert out.endswith("nd") and len(out) <= 5


def test_every_output_character_is_drawable():
    n = Normalizer()
    sample = "".join(chr(cp) for cp in range(0x20, 0x3000)) + "\U0001f600\U0001f9ff中가"
    out = n.clean(sample)
    assert all(n.supported(ch) or ch == "\n" for ch in out)


def test_slugify():
    assert slugify("The Lighthouse Letters") == "The_Lighthouse_Letters"
    assert slugify("  Café: a  “story”?!  ") == "Cafe_a_story"
    assert slugify("日本語") == "story"
    assert len(slugify("x" * 200)) <= 48
    assert slugify("a/b\\c:d*e") == "a_b_c_d_e"
