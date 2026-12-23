"""A drafted email's words read into the few marks they may hold (release 5.311, decision 1498; ``docrepo/mail_words.py``):
the boundary between an LLM's file and an email's HTML."""
from __future__ import annotations

import re

import pytest

from docrepo import mail_words
from docrepo.mail_words import BLANK, BULLET, HEAD, NUMBER, PARAGRAPH, Span

P = "<p class=MsoNormal>"
UL = '<ul style="margin-top:0;margin-bottom:0">'
OL = '<ol style="margin-top:0;margin-bottom:0">'
LI = "<li class=MsoNormal>"
#: The only tags that may ever come out, with nothing in them but what's written here.
ALLOWED = re.compile(r'</?(?:p|b|i|li|ul|ol)>|<(?:p|li) class=MsoNormal>|<(?:p|li) style="margin:0">'
                     r'|<(?:ul|ol)(?: start="\d{1,3}")? style="margin-top:0;margin-bottom:0">')


def nothing_else(out: str) -> bool:
    """Whether no ``<`` or ``>`` is left once the tags written here are taken out."""
    return not re.search(r"[<>]", ALLOWED.sub("", out))


def test_paragraphs_marks_and_an_empty_line():
    out = mail_words.outlook_html("Hi all,\n\nThe seal on **P-204A** was *partly* blocked.\nThanks,")
    assert out == (f"{P}Hi all,</p>{P}&nbsp;</p>{P}The seal on <b>P-204A</b> was <i>partly</i> blocked.</p>{P}Thanks,</p>")


def test_a_head_is_a_bold_line_never_a_heading():
    assert mail_words.outlook_html("## Follow-ups") == f"{P}<b>Follow-ups</b></p>"
    assert mail_words.read("## A *b*")[0].spans == (Span("A ", True), Span("b", True, True))
    for typed in ("# Big", "### Small", "##None", "##"):
        assert mail_words.read(typed)[0].kind == PARAGRAPH and mail_words.plain(typed) == typed


def test_lists_nest_to_two_levels_inside_the_item_above():
    words = "- Dana: the plan\n  - the reach\n  - the date\n- Mike: the packing\n1. Drain\n2. Change"
    assert mail_words.outlook_html(words) == (
        f"{UL}{LI}Dana: the plan{UL}{LI}the reach</li>{LI}the date</li></ul></li>{LI}Mike: the packing</li></ul>"
        f"{OL}{LI}Drain</li>{LI}Change</li></ol>")


def test_a_third_level_is_shown_at_the_second_and_four_spaces_or_a_tab_nest_too():
    assert [b.level for b in mail_words.read("- a\n    - b\n        - c\n- d\n\t- e")] == [1, 2, 2, 1, 2]
    assert [b.level for b in mail_words.read("  - first of all\n  - and under it")] == [1, 2]


def test_a_numbered_list_under_a_bullet_and_one_that_goes_on_after_words():
    out = mail_words.outlook_html("- a\n  1. b\n  2. c\n\nBetween\n\n3. d")
    assert f"{LI}a{OL}{LI}b</li>{LI}c</li></ol></li></ul>" in out
    assert '<ol start="3" style="margin-top:0;margin-bottom:0"><li class=MsoNormal>d</li></ol>' in out


def test_blank_lines_are_one_each_none_at_the_ends_and_none_inside_a_list():
    kinds = [b.kind for b in mail_words.read("\n\na\n\n\n\nb\n\n- c\n\n- d\n\ne\n\n")]
    assert kinds == [PARAGRAPH, BLANK, PARAGRAPH, BLANK, BULLET, BULLET, BLANK, PARAGRAPH]
    assert mail_words.read("") == [] and mail_words.read(" \n\t\n") == [] and mail_words.outlook_html("") == ""


def test_a_line_stepped_in_under_an_item_goes_on_with_it():
    blocks = mail_words.read("- one line\n  and its rest\nafter")
    assert [(b.kind, b.text) for b in blocks] == [(BULLET, "one line and its rest"), (PARAGRAPH, "after")]


@pytest.mark.parametrize("typed", [
    "a stray * here", "*not closed", "**not closed", "closed only**", "3*4*5 mm", "2 * 3 * 4", "**", "****", "* a star list",
    "\\*as typed\\*", "~~struck~~", "a_b_c __d__", "`code`", "C:\\made-up\\*.txt", "\\\\ and \\", "1.No space", "-no space",
    "2026. A year", "+ plus",
])
def test_what_isnt_a_mark_is_shown_as_typed(typed):
    blocks = mail_words.read(typed)
    assert [b.kind for b in blocks] == [PARAGRAPH] and blocks[0].spans == (Span(typed),)
    assert mail_words.plain(typed) == typed


def test_a_stray_star_doesnt_reach_past_its_line_or_a_closed_pair():
    assert mail_words.read("**see *note** then")[0].spans == (Span("see *note", True), Span(" then"))
    first, second = mail_words.read("*open\nnext*")
    assert first.spans == (Span("*open"),) and second.spans == (Span("next*"),)


def test_marks_inside_marks():
    assert mail_words.read("***both*** and **b *bi* b**")[0].spans == (
        Span("both", True, True), Span(" and "), Span("b ", True), Span("bi", True, True), Span(" b", True))
    assert mail_words.outlook_html("**b *bi***") == f"{P}<b>b </b><b><i>bi</i></b></p>"


HOSTILE = [
    "<script>alert(1)</script>", "<img src=x onerror=alert(1)>", "<b>bold by tag</b>", "<u>under</u> <mark>lit</mark>",
    '<a href="https://example.invalid/x">click</a>', "[words](https://example.invalid)", "https://example.invalid/page",
    "![pic](cid:one)", "| a | b |\n|---|---|", "</p></body></html>", "**<script>**x**</script>**", "*<i onclick=x>*",
    "<!--[if mso]><v:shape><![endif]-->", "&lt;script&gt; &amp; &#60;b&#62;", '" onmouseover="x', "<\x00script>", "```\n<style>\n```",
    "- <li><ul>", "## <h1>x</h1>", "1. </ol><img>", "\\<u>x\\</u>", "<\u2028script>", "\ud800<b>",
]


@pytest.mark.parametrize("words", HOSTILE)
def test_nothing_but_the_listed_tags_ever_comes_out(words):
    for out in (mail_words.outlook_html(words), mail_words.view_html(words)):
        assert nothing_else(out), out
        assert "href" not in ALLOWED.sub("", out) or "&" in out  # an address is only ever escaped words
        assert out.isascii() and "\x00" not in out


def test_a_tag_an_entity_and_an_address_are_words():
    assert mail_words.outlook_html("<img src=x>") == f"{P}&lt;img src=x&gt;</p>"
    assert mail_words.outlook_html("&lt;b&gt;") == f"{P}&amp;lt;b&amp;gt;</p>"
    assert "<a" not in mail_words.outlook_html("See https://example.invalid/page now")
    assert mail_words.plain("<u>x</u>") == "<u>x</u>"


def test_no_font_no_size_and_letters_past_ascii_as_numbers():
    out = mail_words.outlook_html("## Größe\n\n- 5 °C  apart")
    assert "font" not in out and "size" not in out and "<h" not in out
    assert "Gr&#246;&#223;e" in out and "5 &#176;C&#160; apart" in out


def test_plain_has_no_marks_and_keeps_the_lists():
    words = "Hi,\r\n\r\n## What's next\n- **Dana**: the plan\n    - the *reach*\n1. Drain\n"
    assert mail_words.plain(words) == "Hi,\n\nWhat's next\n- Dana: the plan\n  - the reach\n1. Drain"


def test_the_clipboards_html_is_the_emails_in_its_frame():
    out = mail_words.clip("**a**")
    assert "<!--StartFragment-->" + mail_words.outlook_html("**a**") + "<!--EndFragment-->" in out


def test_the_blocks_say_what_a_writer_of_its_own_needs():
    blocks = mail_words.read("## Head\n2. two\n  - under")
    assert [(b.kind, b.level, b.number, b.text) for b in blocks] == [
        (HEAD, 0, 0, "Head"), (NUMBER, 1, 2, "two"), (BULLET, 2, 0, "under")]


def test_long_and_odd_words_are_read_quickly():
    from time import perf_counter

    began = perf_counter()
    for words in ("*a " * 6000, "**a" * 6000, "*" * 20_000, "- a\n  - b\n" * 2000, "<" * 20_000):
        assert nothing_else(mail_words.outlook_html(words))
    assert perf_counter() - began < 5
