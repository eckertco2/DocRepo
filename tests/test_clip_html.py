"""The HTML a copy puts on the clipboard (release 5.249, the design workspace's ``docs/mods/notes-tasks-plan.md``, release
J: decisions 1113 and 1095), written from a page's lines without Qt. ``test_clipboard_ui.py`` copies from the editors.
Every name here is made up."""
from __future__ import annotations

import re

from docrepo import clip_html, colours, notes_page
from docrepo.clip_html import HEAD, TAIL, from_markup, page_html, words_html
from docrepo.tile_fields import Fields, Pick, line_words

LIST = 'style="margin-top:0;margin-bottom:0"'


def body(html: str) -> str:
    assert html.startswith(HEAD) and html.endswith(TAIL)
    return html[len(HEAD):-len(TAIL)]


def test_headings_one_and_two_are_word_s_and_three_is_bold_words():
    out = body(page_html(["# Pump skid", "## Crane", "### Spares", "Two of each"]))
    assert out.startswith("<h1>Pump skid</h1><h2>Crane</h2>")
    assert '<p style="margin:0"><b>Spares</b></p>' in out and "<h3" not in out


def test_a_day_heading_and_a_caption_are_grey_lines():
    grey = colours.THEMES["light"]["text2"]
    out = body(page_html(["# Fri 11 Dec 2026", notes_page.caption_line("Fri 11 Dec 2026 · 9:05 am · Note", "C000101"), "Words"]))
    assert out.count(f"color:{grey}") == 2 and "<h1" not in out and "9:05 am" in out


def test_lists_nest_as_real_lists():
    out = body(page_html(["- Book the crane", "  - Ring Tom Becker", "    - Tuesday", "- Order seals", "1. Isolate", "2. Drain", "After"]))
    assert out == (f"<ul {LIST}><li>Book the crane<ul {LIST}><li>Ring Tom Becker<ul {LIST}><li>Tuesday</li></ul></li></ul></li>"
                   f"<li>Order seals</li></ul><ol {LIST}><li>Isolate</li><li>Drain</li></ol>"
                   '<p style="margin:0">After</p>')


def test_a_checklist_line_is_its_box_as_words():
    out = body(page_html(["- [ ] Book the crane", "- [x] Order seals", "  - [ ] Ring Tom Becker"]))
    assert "☐ Book the crane" in out and "☑ Order seals" in out and "<li>" not in out
    assert 'margin:0 0 0 24px">☐ Ring Tom Becker' in out


def test_marks_are_tags_and_a_highlight_is_the_light_theme_s_whichever_theme_is_on():
    words = '**bold** *slanted* <u>under</u> ~~struck~~ <mark class="green">soon</mark>'
    try:
        colours.use("dark")
        out = words_html(words)
    finally:
        colours.use("light")
    light, dark = colours.THEMES["light"]["mark_green"], colours.THEMES["dark"]["mark_green"]
    assert out == (f'<b>bold</b> <i>slanted</i> <u>under</u> <s>struck</s> <span style="background-color:{light}">soon</span>')
    assert dark not in out


def test_a_table_has_a_thin_border_and_padding_and_its_first_row_as_the_header():
    out = body(page_html(["| Part | Qty |", "|---|---|", "| **Seal** | 4 |"]))
    edge = f"border:1px solid {colours.THEMES['light']['control']};padding:4px"
    assert out.startswith('<table style="border-collapse:collapse"><tr><th style="') and out.endswith("</table>")
    assert out.count(edge) == 4 and "<td" in out and "<b>Seal</b>" in out


def test_a_tile_is_its_circle_and_its_task_s_title_a_tick_when_closed():
    page = [notes_page.task_line("Book the crane", "T000020"), notes_page.task_line("Ring Tom Becker", "T000021", 2),
            notes_page.tile_line("Order the seal kit")]
    known = {"T000020": ("Book the 50 t crane", False), "T000021": ("Ring Tom Becker", True)}
    out = body(page_html(page, tile=known.get))
    assert '<p style="margin:0">○ Book the 50 t crane</p>' in out
    assert '<p style="margin:0 0 0 24px">✓ Ring Tom Becker</p>' in out
    assert "○ Order the seal kit" in out and "task:" not in out
    # Without the editor's tiles, a made tile is its line's own words; with release 5.248's details, its words follow.
    assert "○ Book the crane" in page_html(page[:1])
    assert "○ Book the crane · Tom · Fri 11 Dec" in page_html(page[:1], details=lambda t, f: "Tom · Fri 11 Dec")



def test_a_tile_to_make_is_its_name_and_its_fields_go_to_its_details():
    # Release 5.248 keeps a tile to make's fields on its line after its name: a copy writes its name alone, and hands the
    # fields to Task details' words.
    fields = Fields((("P004", "Mike Ortiz"),), "2026-12-15", (Pick("today"),))
    line = notes_page.tile_line(line_words("Order the seals", fields))
    assert body(page_html([line, "After"])).startswith('<p style="margin:0">○ Order the seals</p>')
    seen = []
    out = page_html([line, "After"], details=lambda t, f: seen.append((t, f)) or "Mike · Tue 15 Dec")
    assert "○ Order the seals · Mike · Tue 15 Dec</p>" in out and seen == [("", fields)]
    assert "○ Order the seals</p>" in page_html([notes_page.tile_line("Order the seals")], details=lambda t, f: "x")


def test_a_picture_is_its_own_file_s_address(tmp_path):
    path = tmp_path / "Pump skid.png"
    page = ["Photo of the lug", notes_page.item_line("picture", "Pump skid.png", "D000031")]
    out = body(page_html(page, picture=lambda d: (str(path), 560, 300) if d == "D000031" else None))
    assert f'<img src="{path.as_uri()}" width="560" height="300" alt="Pump skid.png">' in out
    assert out.count("file:///") == 1 and "%20" in out and "docimg" not in out
    assert "Pump skid.png" in body(page_html(page)) and "<img" not in page_html(page)  # no file: its name


def test_web_addresses_are_links_and_a_spelled_out_link_keeps_its_words():
    out = words_html("See https://example.com/pumps. Or the plan \\<https://example.com/plan>")
    assert '<a href="https://example.com/pumps">https://example.com/pumps</a>. ' in out
    assert 'the plan &lt;<a href="https://example.com/plan">https://example.com/plan</a>&gt;' in out


def test_a_link_shown_as_its_words_is_a_link_on_them():
    """Release 5.257 (release I, decision 1112): the markup's link is the copy's, a path's as a file: address."""
    out = words_html('See <a href="https://example.com/view?id=7&amp;tab=2">the **seal kit** order</a> and '
                     r'<a href="C:\Docs\Trial plan.xlsx">the trial plan</a>.')
    assert '<a href="https://example.com/view?id=7&amp;tab=2">the <b>seal kit</b> order</a>' not in out  # one anchor a segment
    assert out.count('<a href="https://example.com/view?id=7&amp;tab=2">') == 3 and "<b>seal kit</b></a>" in out
    assert '<a href="file:///C:/Docs/Trial%20plan.xlsx">the trial plan</a>.' in out


def test_one_line_of_words_is_only_its_words():
    assert body(page_html(["**Book** the crane"])) == "<b>Book</b> the crane"
    assert body(page_html(["- Book the crane"])).startswith("<ul")


def test_no_typeface_or_size_is_named_anywhere(tmp_path):
    page = ["# Pump skid", "## Crane", "### Spares", "- **Book** the crane", "  1. Ring Tom Becker", "- [ ] Seals",
            '<mark class="yellow">soon</mark>', "| A | B |", "|---|---|", "| 1 | 2 |",
            notes_page.task_line("Book the crane", "T000020"), notes_page.item_line("picture", "p.png", "D000031"),
            notes_page.caption_line("Fri 11 Dec 2026 · 9:05 am · Note", "C000101")]
    out = page_html(page, picture=lambda d: (str(tmp_path / "p.png"), 10, 10), tile=lambda t: ("Book the crane", False))
    assert not re.search(r"font|<style|class=|pt;|em;", out.replace(str(tmp_path.as_uri()), ""), re.IGNORECASE)


def test_the_capture_window_s_markup_reads_as_a_page_s_lines():
    lines = from_markup(["# Pump skid", "[Book the crane](task:T000020)", "- Order seals"])
    assert lines == ["# Pump skid", "\\[Book the crane](task:T000020)", "- Order seals"]
    out = body(page_html(lines))
    assert "[Book the crane](task:T000020)" in out and "○" not in out  # words that look like a link stay words


def test_words_are_escaped():
    assert words_html("Tom & Jo <b>") == "Tom &amp; Jo &lt;b&gt;"
    assert clip_html.page_html(["# A & B"]).count("<h1>A &amp; B</h1>") == 1
