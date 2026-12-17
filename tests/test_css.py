from bs4 import BeautifulSoup

from pspjournal.css import StyleSheet, parse_color, parse_content, parse_length, to_hex


def el(html, selector=None):
    soup = BeautifulSoup(html, "html.parser")
    return soup.select_one(selector) if selector else soup.find()


# -- values ------------------------------------------------------------------

def test_parse_color_forms():
    assert parse_color("#fff") == (255, 255, 255, 1.0)
    assert parse_color("#1289FE") == (0x12, 0x89, 0xFE, 1.0)
    assert parse_color("rgb(10, 20, 30)") == (10, 20, 30, 1.0)
    assert parse_color("rgba(10,20,30,0.5)") == (10, 20, 30, 0.5)
    assert parse_color("rgb(100% 0% 0%)") == (255, 0, 0, 1.0)
    assert parse_color("hsl(120, 100%, 25%)") == (0, 128, 0, 1.0)
    assert parse_color("rebeccapurple") == (0x66, 0x33, 0x99, 1.0)
    assert parse_color("transparent")[3] == 0.0
    assert parse_color("#80808080")[3] == 128 / 255
    assert parse_color("not-a-color") is None
    assert parse_color("#12") is None


def test_to_hex_flattens_alpha_onto_white():
    assert to_hex((0, 0, 0, 0.5)) == "808080"
    assert to_hex((18, 137, 254, 1.0)) == "1289FE"


def test_parse_length():
    assert parse_length("16px") == 16
    assert parse_length("2em") == 32
    assert parse_length("50%") == 320
    assert parse_length("12pt") == 16
    assert parse_length("auto") is None


def test_parse_content():
    assert parse_content('"Hello"') == "Hello"
    assert parse_content("'a' \"b\"") == "ab"
    assert parse_content(r'"\201C quoted\201D"') == "“quoted”"
    assert parse_content(r'"line\A two"') == "line\ntwo"
    assert parse_content("none") == ""
    assert parse_content('attr(data-who) ": "', el('<i data-who="Sam"></i>')) == "Sam: "


# -- parsing and matching ----------------------------------------------------

def test_workskin_prefix_is_transparent():
    css = StyleSheet("#workskin .a { color: red } #workskin p.b { color: blue }")
    assert css.style_for(el('<p class="a">x</p>'))["color"] == "red"
    assert css.style_for(el('<p class="b">x</p>'))["color"] == "blue"
    assert css.style_for(el('<div class="b">x</div>')) == {}


def test_comments_media_and_at_rules():
    css = StyleSheet("""
        @import url("x.css");
        /* a comment { with braces } */
        @font-face { font-family: X; src: url(x.woff); }
        @media print { .a { color: red } }
        @media screen and (min-width: 1px) { .a { color: green } }
        @keyframes spin { from { color: red } to { color: blue } }
        .b { color: blue }
    """)
    assert css.style_for(el('<p class="a">x</p>'))["color"] == "green"
    assert css.style_for(el('<p class="b">x</p>'))["color"] == "blue"


def test_specificity_and_order():
    css = StyleSheet("""
        p { color: red }
        .x { color: green }
        p.x { color: blue }
        .x { font-weight: bold }
        .x { font-weight: normal }
    """)
    style = css.style_for(el('<p class="x">t</p>'))
    assert style["color"] == "blue"
    assert style["font-weight"] == "normal"


def test_important_wins():
    css = StyleSheet("p.x { color: blue } .x { color: red !important }")
    assert css.style_for(el('<p class="x">t</p>'))["color"] == "red"


def test_combinators():
    html = '<div class="phone"><p><span class="t">a</span><b>b</b><i>c</i></p></div><span class="t">z</span>'
    soup = BeautifulSoup(html, "html.parser")
    inner, outer = soup.select("span.t")
    css = StyleSheet("""
        .phone .t { color: red }
        .phone > .t { color: blue }
        .t + b { color: green }
        .t ~ i { color: purple }
    """)
    assert css.style_for(inner)["color"] == "red"       # descendant, not child
    assert css.style_for(outer) == {}
    assert css.style_for(soup.b)["color"] == "green"
    assert css.style_for(soup.i)["color"] == "purple"


def test_structural_pseudo_classes():
    soup = BeautifulSoup("<ul><li>1</li><li>2</li><li>3</li><li>4</li></ul>", "html.parser")
    css = StyleSheet("""
        li:first-child { color: red }
        li:last-child { color: blue }
        li:nth-child(even) { font-weight: bold }
        li:nth-child(3) { font-style: italic }
    """)
    items = soup.find_all("li")
    assert css.style_for(items[0])["color"] == "red"
    assert css.style_for(items[3])["color"] == "blue"
    assert "font-weight" in css.style_for(items[1]) and "font-weight" in css.style_for(items[3])
    assert "font-weight" not in css.style_for(items[0])
    assert css.style_for(items[2]).get("font-style") == "italic"


def test_interactive_pseudo_classes_never_match():
    css = StyleSheet(".s:hover { color: red } .s:not(.x) { color: blue } .s::selection { color: green }")
    assert css.style_for(el('<span class="s">x</span>')) == {}


def test_attribute_selectors():
    css = StyleSheet('p[align=center] { color: red } a[href^="http"] { color: blue } [lang] { font-style: italic }')
    assert css.style_for(el('<p align="center">x</p>'))["color"] == "red"
    assert css.style_for(el('<a href="https://x">x</a>'))["color"] == "blue"
    assert css.style_for(el('<i lang="fr">x</i>'))["font-style"] == "italic"
    assert css.style_for(el('<p align="left">x</p>')) == {}


def test_pseudo_elements():
    css = StyleSheet(r"""
        .who::before { content: attr(data-n) ": "; font-weight: bold }
        .who:after { content: " \2713"; color: green }
        .bubble::after { content: ""; position: absolute }
    """)
    who = el('<span class="who" data-n="Ana">hi</span>')
    assert css.pseudo(who, "before") == ("Ana: ", {"content": 'attr(data-n) ": "', "font-weight": "bold"})
    assert css.pseudo(who, "after")[0] == " ✓"
    assert css.pseudo(el('<span class="bubble">x</span>'), "after")[0] == ""
    assert css.style_for(who) == {}                       # pseudo rules do not style the element


def test_shorthand_expansion():
    css = StyleSheet("""
        .a { background: #e5e5ea url(red.png) no-repeat; border: 1px solid #999; margin: 0 auto 1em 2em; }
        .b { background: linear-gradient(to right, #112233, #445566); border: none; }
        .c { font: italic bold 0.8em/1.2 "Courier New", monospace; text-decoration-line: underline; }
        .d { background: none; border-left: 3px double black; }
    """)
    a = css.style_for(el('<p class="a">x</p>'))
    assert parse_color(a["background-color"])[:3] == (0xE5, 0xE5, 0xEA)
    assert a["-border-left"] == "1" and a["-border-top"] == "1"
    assert (a["margin-left"], a["margin-right"], a["margin-top"]) == ("2em", "auto", "0")
    b = css.style_for(el('<p class="b">x</p>'))
    assert parse_color(b["background-color"])[:3] == (0x11, 0x22, 0x33)
    assert b["-border-left"] == "0"
    c = css.style_for(el('<p class="c">x</p>'))
    assert c["font-weight"] == "bold" and c["font-style"] == "italic" and c["font-size"] == "0.8em"
    assert "monospace" in c["font-family"] and c["text-decoration"] == "underline"
    d = css.style_for(el('<p class="d">x</p>'))
    assert parse_color(d["background-color"])[3] == 0.0
    assert d["-border-left"] == "1" and "-border-top" not in d


def test_broken_css_does_not_crash():
    css = StyleSheet(".a { color: red; ;; : ; color } }} .b { color: blue .c { font-weight: bold } p { ")
    assert css.style_for(el('<p class="a">x</p>'))["color"] == "red"
    StyleSheet("{{{{").style_for(el("<p>x</p>"))
    StyleSheet('.a { content: "unterminated }').style_for(el("<p>x</p>"))
