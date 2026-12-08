from bs4 import BeautifulSoup

from pspjournal.convert import BlockStyle, Converter, render_blocks
from pspjournal.css import StyleSheet
from pspjournal.textnorm import NBSP

IMESSAGE = """
#workskin .messagebody { background-color: #FFFFFF; display: table; padding: 15px; }
#workskin .header { display: block; background-color: #f6f6f6; color: #000; font-weight: bold; text-align: center; }
#workskin .text { float: left; color: #2A2A2A; border-radius: 1em; background: #e5e5ea; max-width: 75%; clear: both; }
#workskin .breply { float: right; color: #FFFFFF; border-radius: 1em; background: #1289fe; max-width: 75%; clear: both; }
#workskin .text::after { content: ""; position: absolute; }
#workskin .hide { display: none; }
"""


def conv(html, css="", base=None):
    soup = BeautifulSoup(f"<div>{html}</div>", "html.parser")
    return render_blocks(Converter(StyleSheet(css)).convert(soup.div, base))


def blocks(html, css=""):
    return conv(html, css).split("\n\n")


# -- paragraphs and white space ----------------------------------------------

def test_paragraphs_become_blocks():
    assert blocks("<p>One.</p><p>Two.</p>") == ["One.", "Two."]


def test_whitespace_collapses_like_a_browser():
    assert conv("<p>  a \n\n  b\t<i> c </i> d  </p>") == "a b{i} c{/i} d"


def test_loose_text_between_blocks_is_its_own_paragraph():
    assert blocks("loose<p>para</p>tail") == ["loose", "para", "tail"]


def test_br_is_a_forced_line_break():
    assert conv("<p>line one<br>line two<br/>line three</p>") == "line one\nline two\nline three"


def test_double_br_splits_paragraphs_and_triple_adds_a_gap():
    assert blocks("<p>a<br><br>b</p>") == ["a", "b"]
    assert blocks("<p>a<br><br><br>b</p>") == ["a", "{gap}", "b"]


def test_nbsp_paragraph_is_a_gap_and_gaps_are_tidied():
    assert blocks("<p>a</p><p>&nbsp;</p><p>&nbsp;</p><p>b</p><p>&nbsp;</p>") == ["a", "{gap}", "b"]
    assert blocks("<p>&nbsp;</p><p>a</p><p>&nbsp;</p><hr><p>&nbsp;</p><p>b</p>") == ["a", "{hr}", "b"]


def test_braces_are_escaped():
    assert conv("<p>{b}not a tag{/b}</p>") == "{{b}not a tag{{/b}"


# -- inline formatting -------------------------------------------------------

def test_basic_inline_tags():
    # formatting resets at the end of every block, so trailing tags are not closed
    assert conv("<p><b>b</b> <strong>s</strong> <i>i</i> <em>e</em> <u>u</u> <s>x</s> <del>d</del>.</p>") == \
        "{b}b{/b} {b}s{/b} {i}i{/i} {i}e{/i} {u}u{/u} {s}x{/s} {s}d{/s}."
    assert conv("<p>ends <b>bold</b></p>") == "ends {b}bold"


def test_nested_and_overlapping_styles():
    assert conv("<p><b>bold <i>both</i></b> plain</p>") == "{b}bold {i}both{/b}{/i} plain"


def test_code_and_pre():
    assert conv("<p>run <code>ls -la</code></p>") == "run {m}ls -la"
    out = conv("<pre>def f():\n    return  1</pre>")
    assert out == "{m}def f():\n" + NBSP * 4 + "return" + NBSP * 2 + "1"


def test_css_driven_inline_styles():
    css = """
        .loud { font-weight: 700; text-transform: uppercase }
        .soft { font-style: italic; font-size: 0.7em }
        .type { font-family: "Courier New", monospace }
        .red { color: #c00 }
        .hl { background: yellow }
        .plain { font-weight: normal; font-style: normal }
    """
    assert conv('<p><span class="loud">hey</span></p>', css) == "{b}HEY"
    assert conv('<p><span class="soft">psst</span></p>', css) == "{i}{sm}psst"
    assert conv('<p><span class="type">beep</span></p>', css) == "{m}beep"
    assert conv('<p>a <span class="red">b</span> c</p>', css) == "a {fg=CC0000}b{/fg} c"
    assert conv('<p>a <span class="hl">b</span> c</p>', css) == "a {fg=2A2A2A}{bg=FFFF00}b{/fg}{/bg} c"
    assert conv('<p><b><i>x <span class="plain">y</span></i></b></p>', css) == "{b}{i}x {/b}{/i}y"


def test_hidden_content_is_dropped():
    css = ".hide { display: none } .ghost { visibility: hidden } .zero { font-size: 0 } .clear { color: transparent }"
    html = ('<p>a<span class="hide">H</span><span class="ghost">G</span>'
            '<span class="zero">Z</span><span class="clear">C</span>b</p>')
    assert conv(html, css) == "ab"


def test_ao3_landmark_headings_are_dropped():
    assert conv('<h3 class="landmark heading">Chapter Text</h3><p>Body.</p>') == "Body."


def test_images_and_media_leave_a_placeholder():
    assert conv('<p><img src="x.png" alt="a map of the coast"></p>') == "{i}[image: a map of the coast]"
    assert conv('<p><img src="x.png"></p>') == "{i}[image]"
    assert conv('<p><iframe src="https://example.com"></iframe></p>') == "{i}[embedded media]"


def test_quotes_ruby_and_superscripts():
    assert conv("<p><q>hi</q></p>") == "“hi”"
    assert conv("<p><ruby>école<rp>(</rp><rt>school</rt><rp>)</rp></ruby></p>") == "école{sm} (school)"
    assert conv("<p>E = mc<sup>2</sup></p>") == "E = mc²"
    assert conv("<p>the 1<sup>st</sup> time</p>") == "the 1{sm}st{/sm} time"


def test_generated_content():
    css = r'.who::before { content: attr(data-n) ": "; font-weight: bold } .who::after { content: " \2713" }'
    assert conv('<p><span class="who" data-n="Ana">hi</span></p>', css) == "{b}Ana: {/b}hi ✓"


# -- block formatting --------------------------------------------------------

def test_alignment_sources():
    assert conv('<p align="center">* * *</p>') == "{center}* * *"
    assert conv("<center>mid</center>") == "{center}mid"
    assert conv('<p class="r">sig</p>', ".r { text-align: right }") == "{right}sig"
    assert conv('<div align="center"><p>a</p><p align="left">b</p></div>') == "{center}a\n\nb"


def test_headings_rules_and_quotes():
    assert conv("<h2>Part One</h2>") == "{h2}Part One"
    assert conv("<h4>Minor</h4>") == "{h3}Minor"
    assert conv("<hr>") == "{hr}"
    assert blocks("<blockquote><p>a</p><blockquote><p>b</p></blockquote></blockquote>") == \
        ["{quote}a", "{quote=2}b"]


def test_lists():
    html = "<ul><li>one</li><li>two<ol start='3'><li>three</li><li>four</li></ol></li></ul>"
    assert blocks(html) == ["{indent=1}• one", "{indent=1}• two",
                            "{indent=2}3. three", "{indent=2}4. four"]


def test_table_rows_become_lines():
    html = "<table><tr><th>Name</th><th>HP</th></tr><tr><td>Zoë</td><td>12</td></tr></table>"
    assert blocks(html) == [f"{{b}}Name{{/b}}{NBSP}| {{b}}HP", f"Zoë{NBSP}| 12"]


def test_margin_indentation():
    assert conv('<p class="in">x</p>', ".in { margin-left: 4em }") == "{indent=2}x"
    assert conv('<p class="in">x</p>', ".in { margin: 0 auto }") == "x"


def test_base_style_applies_to_every_block():
    out = conv("<p>a</p><p align='center'>b</p>", base=BlockStyle(quote=1, dim=True))
    assert out == "{quote}{dim}a\n\n{quote}{center}{dim}b"


# -- work skins --------------------------------------------------------------

def test_imessage_skin_becomes_bubbles():
    html = """
      <div class="phone"><p class="messagebody">
        <span class="header">Mom</span><br />
        <span class="text"><span class="hide">Mom: </span>Where are you?</span><br />
        <span class="breply"><span class="hide">Me: </span>On my way!</span><br />
      </p></div>
      <p>She sighed.</p>
    """
    assert blocks(html, IMESSAGE) == [
        "{center}{bubble=F:F6F6F6:000000}{b}Mom",
        "{bubble=L:E5E5EA:2A2A2A}Where are you?",
        "{bubble=R:1289FE:FFFFFF}On my way!",
        "She sighed.",
    ]


def test_without_the_skin_the_fallback_labels_show():
    html = '<p><span class="text"><span class="hide">Mom: </span>Where are you?</span></p>'
    assert conv(html) == "Mom: Where are you?"


def test_coloured_container_becomes_joined_full_width_boxes():
    css = ".sys { background: #102040; color: #cfe8ff; border: 2px solid #4af; padding: 1em }"
    html = '<div class="sys"><p align="center">LEVEL UP</p><p>You gained <b>+5 STR</b>.</p></div>'
    assert blocks(html, css) == [
        "{center}{bubble=F:102040:CFE8FF}LEVEL UP",
        "{bubble=F:102040:CFE8FF}You gained {b}+5 STR{/b}.",
    ]


def test_bordered_container_becomes_a_quote():
    css = ".letter { border: 1px solid #999; padding: 1em }"
    html = '<div class="letter"><p>Dear T.,</p><p>Yours, E.</p></div>'
    assert blocks(html, css) == ["{quote}Dear T.,", "{quote}Yours, E."]


def test_bubble_side_rules():
    def side(decl):
        out = conv('<p class="b">x</p>', ".b { background: #eee; %s }" % decl)
        return out.split("=")[1][0]
    assert side("float: right") == "R"
    assert side("float: left") == "L"
    assert side("margin-left: auto") == "R"
    assert side("margin: 0 auto; width: 60%") == "C"
    assert side("display: table") == "L"
    assert side("max-width: 70%; text-align: right") == "R"
    assert side("padding: 1em") == "F"


def test_redaction_bar():
    css = ".redact { background: black; color: black }"
    assert conv('<p>file <span class="redact">SECRET</span></p>', css) == \
        "file {fg=000000}{bg=000000}SECRET"


def test_translucent_backgrounds_are_flattened_or_ignored():
    assert "bubble=F:808080" in conv('<p class="b">x</p>', ".b { background: rgba(0,0,0,0.5) }")
    assert conv('<p class="b">x</p>', ".b { background: rgba(0,0,0,0.02) }") == "x"
