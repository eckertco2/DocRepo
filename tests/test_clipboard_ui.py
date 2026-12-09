"""Copy and paste with Word and Outlook, offscreen (release 5.249, the design workspace's ``docs/mods/notes-tasks-plan.md``,
release J: decisions 1113, 1114 and 1095): a copy in the capture window's text and on a notes page puts clean HTML beside
its text; pastes from Word, Outlook and a web page (hand-written, made-up clipboards in ``fixtures/clipboard``) keep their
headings at levels 1 and 2 and their lists' bold; two notes pages never paste each other's copy. ``test_clip_html.py``
has the HTML itself, without Qt. Every name here is made up."""
from __future__ import annotations

import os
import subprocess
import sys

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from datetime import date  # noqa: E402
from pathlib import Path  # noqa: E402

import pytest  # noqa: E402
from PySide6.QtCore import QMimeData  # noqa: E402
from PySide6.QtGui import QColor, QImage, QTextCursor  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from docrepo import clip_html, colours, notes_page, task_tile  # noqa: E402
from docrepo.config import Settings  # noqa: E402
from docrepo.tile_fields import Fields, line_words  # noqa: E402
from docrepo.ui import clip, tile_edit  # noqa: E402
from docrepo.ui.capture_window import CaptureWindow, ContentEdit  # noqa: E402
from docrepo.ui.context import AppContext  # noqa: E402
from docrepo.ui.notes_edit import PAGE_MIME, NotesEdit  # noqa: E402
from docrepo.ui.rich_edit import MARKUP_MIME  # noqa: E402

CLIPBOARDS = Path(__file__).parent / "fixtures" / "clipboard"


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def content(qapp):
    e = ContentEdit()
    e.resize(600, 300)
    yield e
    e.deleteLater()


def notes() -> NotesEdit:
    n = NotesEdit()
    n.resize(700, 400)
    return n


def html_of(name: str) -> QMimeData:
    md = QMimeData()
    md.setHtml((CLIPBOARDS / f"{name}.html").read_text(encoding="utf-8"))
    return md


def select(edit, start: int, end: int) -> None:
    c = QTextCursor(edit.document())
    c.setPosition(start)
    c.setPosition(end, QTextCursor.MoveMode.KeepAnchor)
    edit.setTextCursor(c)


def to_end(edit) -> None:
    c = edit.textCursor()
    c.movePosition(QTextCursor.MoveOperation.End)
    edit.setTextCursor(c)


def copied(edit) -> QMimeData:
    edit.copy()
    return QApplication.clipboard().mimeData()


def body(html: str) -> str:
    return html[len(clip_html.HEAD):-len(clip_html.TAIL)]


# ---- copying ----
def test_a_copy_in_the_capture_window_puts_clean_html_beside_its_text(content):
    lines = ["# Pump skid", '- **Book the crane** <mark class="green">soon</mark>', "  - Ring Tom Becker", "See https://example.com/a"]
    content.set_value("\n".join(lines), True)
    content.selectAll()
    try:
        colours.use("dark")  # what's copied is written in the light theme's colours, whichever is on
        md = copied(content)
    finally:
        colours.use("light")
    assert md.html() == clip_html.page_html(clip_html.from_markup(lines))
    assert body(md.html()).startswith("<h1>Pump skid</h1><ul") and colours.THEMES["light"]["mark_green"] in md.html()
    assert '<a href="https://example.com/a">' in md.html() and "font" not in md.html()
    assert md.text() == "Pump skid\nBook the crane soon\nRing Tom Becker\nSee https://example.com/a"  # the text as before
    assert md.formats() == ["text/plain", "text/html", MARKUP_MIME]  # none of Qt's own Markdown or OpenDocument


#: Each of DocRepo's copies, as a script's lines leaving it on the clipboard: only the copy there as the app closes counts.
COPIES = {
    "the capture window's text": ["from docrepo.ui.capture_window import ContentEdit", "edit = ContentEdit()",
                                  "edit.setPlainText('Pump skid')", "edit.selectAll()", "edit.copy()"],
    "a notes page": ["from docrepo.ui.notes_edit import NotesEdit", "edit = NotesEdit()", "edit.setPlainText('Pump skid')",
                     "edit.selectAll()", "edit.copy()"],
    "the decision register": ["from docrepo.ui import decision_register",  # release 5.124's Copy
                              "decision_register.put(lambda said: None, [('2026-10-08', 'Pump skid', 'Reactor', 'Weekly')])"],
    "the quick summary": ["from docrepo.ui import clip", "clip.put('<b>Pump skid</b>', 'Pump skid')"],  # release 5.131's
}


@pytest.mark.parametrize("copy", COPIES)
def test_the_app_closes_cleanly_with_a_copy_on_the_clipboard(copy):
    # A copy was a QMimeData made in Python, still the clipboard's as the app closes, after Python has gone, and the
    # app crashed as it closed (found in the Qt suite's runs, joined with release 5.248): J's copy, and the decision
    # register's and the quick summary's before it.
    script = "\n".join(["from PySide6.QtWidgets import QApplication", "app = QApplication([])", *COPIES[copy],
                        "print(QApplication.clipboard().mimeData().text())"])
    done = subprocess.run([sys.executable, "-c", script], cwd=Path(__file__).parent.parent, capture_output=True, text=True,  # noqa: S603 - this repo's own Python, with a fixed script
                          timeout=120, env={**os.environ, "QT_QPA_PLATFORM": "offscreen"})
    assert done.returncode == 0, done.stderr[-2000:]
    assert "Pump skid" in done.stdout


def test_a_copy_of_docrepos_own_puts_its_html_and_its_text(qapp):
    clip.put("<b>Pump skid</b>", "**Pump skid**")
    md = QApplication.clipboard().mimeData()
    assert "<b>Pump skid</b>" in md.html() and md.text() == "**Pump skid**"


def test_only_clip_puts_data_on_the_clipboard():
    # So a copy's data is always Qt's (``clip.put``), never a QMimeData made in Python; a text box's copy is Qt's own.
    root = Path(__file__).parent.parent / "docrepo"
    puts = sorted(p.relative_to(root).as_posix() for p in root.rglob("*.py") if "clipboard().setMimeData(" in p.read_text(encoding="utf-8"))
    assert puts == ["ui/clip.py"]


def test_a_copy_cuts_its_first_and_last_lines(content, qapp):
    content.set_value("# Pump skid\n- Book the crane\nAfter", True)
    select(content, 5, 14)  # "skid" to "Book"
    assert body(copied(content).html()) == '<h1>skid</h1><ul style="margin-top:0;margin-bottom:0"><li>Book</li></ul>'
    content.set_value("**Book** the crane", True)
    select(content, 0, 8)  # part of one line: its words alone, to paste into a line
    assert body(copied(content).html()) == "<b>Book</b> the"
    n = notes()
    n.set_page("# Pump skid\n- Book the crane\nAfter")
    select(n, 5, 14)
    assert body(copied(n).html()) == '<h1>skid</h1><ul style="margin-top:0;margin-bottom:0"><li>Book</li></ul>'


def test_a_copy_on_a_notes_page_puts_its_tiles_tasks_its_pictures_files_and_its_tables(qapp, tmp_path):
    path = tmp_path / "lug.png"
    image = QImage(300, 120, QImage.Format.Format_RGB32)
    image.fill(QColor("#3b78c4"))
    image.save(str(path))
    titles = {"T000020": ("Book the 50 t crane", False), "T000021": ("Ring Tom Becker", True)}
    n = notes()
    n.picture_path = lambda d: path if d == "D000031" else None
    n.tile_of = lambda t: task_tile.Tile(t, titles[t][0], "Not started", "", False, "", -1, "", (None, None, None), None,
                                         titles[t][1]) if t in titles else None
    page = ["# Pump skid", "## Crane", notes_page.task_line("Book the crane", "T000020"),
            notes_page.task_line("Ring Tom Becker", "T000021", 2), "- Seals", "  - Two of each",
            notes_page.item_line("picture", "lug.png", "D000031"), "| Part | Qty |", "|---|---|", "| Seal | 2 |", "After"]
    n.set_page("\n".join(page))
    n.selectAll()
    md = copied(n)
    out = body(md.html())
    assert out.startswith("<h1>Pump skid</h1><h2>Crane</h2>")
    assert "○ Book the 50 t crane" in out and "✓ Ring Tom Becker" in out and "task:" not in out
    assert f'<img src="{path.resolve().as_uri()}" width="300" height="120"' in out and "docimg" not in out
    assert "<table" in out and "<th" in out and "Seal" in out and out.endswith('<p style="margin:0">After</p>')
    assert md.hasFormat(PAGE_MIME) and not md.hasFormat(MARKUP_MIME) and "Pump skid" in md.text()


def test_a_copy_with_task_details_on_says_each_tile_s_who_and_due(qapp):
    """Release 5.248's Task details (decision 1091) in a copy: off, a tile is its circle and name, a tile to make without
    the fields its line keeps; on, each tile's people and Due follow, as its line's end shows them."""
    n = notes()
    n.tile_of = lambda t: task_tile.Tile(t, "Book the 50 t crane", "Not started", "", False, "", -1, "", (None, None, None),
                                         None, False) if t == "T000020" else None
    n.tile_people_of = lambda t: (["Tom Becker", "Priya Shah"], "2026-12-11", False)
    n.tile_today = lambda: date(2026, 12, 7)
    to_make = notes_page.tile_line(line_words("Order the seals", Fields((("P004", "Mike Ortiz"),), "2026-12-15")))
    n.set_page("\n".join([notes_page.task_line("Book the crane", "T000020"), to_make, "After"]))
    n.selectAll()
    out = body(copied(n).html())
    assert "○ Book the 50 t crane</p>" in out and "○ Order the seals</p>" in out
    assert "P004" not in out and "due" not in out and "Mike" not in out
    n.set_task_details(True)
    n.selectAll()
    out = body(copied(n).html())
    assert "○ Book the 50 t crane · Tom, Priya · Fri 11 Dec</p>" in out and "○ Order the seals · Mike · Tue 15 Dec</p>" in out


# ---- pasting from Word, Outlook and a web page ----
WORD = ("# Pump skid\nWalked the skid with Tom Becker on Friday.\n## Crane\n- **Book the crane** for Tuesday\n"
        "  - Ring the rigging crew\n- Order the *seal kit*\n**Spares**\nTwo of each.")
OUTLOOK = ("Hi Tom,\n## Pump skid lift\n- **Book the crane**\n  - **Fifty tonne**, Tuesday morning\n- **Order the seal kit**\n\n"
           'The plan is on <a href="https://example.com/pump-skid">the project page</a>.\n\nThanks,')  # a link (release 5.257)
WEB = ("## Pump skid checklist\nBefore the lift, **confirm the crane** and the *rigging plan*.\n- **Book the crane**\n"
       "  - Ring the crane hire\n- Order the seal kit\n**Spares**\nSee <a href=\"https://example.com/spares\">the spares list</a>.")


@pytest.mark.parametrize("name, expected", [("word", WORD), ("outlook", OUTLOOK), ("web", WEB)])
def test_a_paste_keeps_its_headings_and_its_lists_bold(content, name, expected):
    content.insertFromMimeData(html_of(name))
    assert content.value() == (expected, True)
    n = notes()
    n.set_page("")
    n.insertFromMimeData(html_of(name))
    assert n.page() == expected
    heads = [(b.text(), b.blockFormat().headingLevel()) for b in n.blocks() if n.kind(b) == "heading"]
    assert heads == [(line.lstrip("# "), line.count("#")) for line in expected.split("\n") if line.startswith("#")]


def test_a_deeper_heading_comes_in_as_bold_words_leading_its_line(content):
    md = QMimeData()
    md.setHtml("<h3>Spares</h3><p>Two of each</p>")
    content.insertFromMimeData(md)
    assert content.value() == ("**Spares**\nTwo of each", True)
    content.set_value("Notes:", False)
    to_end(content)
    md.setHtml("<h1>Pump skid</h1><p>Two of each</p>")  # into a line with words: its first heading is bold words there
    content.insertFromMimeData(md)
    assert content.value() == ("Notes:**Pump skid**\nTwo of each", True)


def test_a_table_pasted_on_a_page_keeps_its_headings_and_word_s_lists(qapp):
    n = notes()
    n.set_page("Before")
    to_end(n)
    md = QMimeData()
    raw = (CLIPBOARDS / "word.html").read_text(encoding="utf-8")
    md.setHtml(raw.replace("<h3>", "<table><tr><td>Part</td><td>Qty</td></tr></table><h3>"))
    n.insertFromMimeData(md)
    assert n.page() == "Before\n" + WORD.replace("**Spares**", "| Part | Qty |\n|---|---|\n**Spares**")


def test_pictures_among_pasted_words_are_counted_in_the_message(content):
    said: list[str] = []
    content.message.connect(said.append)
    content.insertFromMimeData(html_of("web"))
    content.insertFromMimeData(html_of("outlook"))
    content.insertFromMimeData(html_of("word"))
    assert said == ["2 pictures among the pasted words weren't kept: copy each on its own to paste it.",
                    "The picture among the pasted words wasn't kept: copy it on its own to paste it."]
    n = notes()
    n.message.connect(said.append)
    n.insertFromMimeData(html_of("outlook"))
    assert said[-1].startswith("The picture among")


def test_the_capture_window_and_its_pinned_window_say_the_pictures_left_out(qapp, sample_root):
    conn, root, fs = sample_root
    w = CaptureWindow(AppContext(conn, root, fs, Settings(me="P001")))
    try:
        w.show_capture()
        w.content.insertFromMimeData(html_of("outlook"))
        assert w.error.text().startswith("The picture among") and not w.error.isHidden()
        w.pin()
        w.pin_window.text.insertFromMimeData(html_of("web"))
        assert w.pin_window.message.toolTip().startswith("2 pictures among") and not w.pin_window.message.isHidden()
    finally:
        w.hide()
        if w.pin_window is not None:
            w.pin_window.hide()
            w.pin_window.deleteLater()
        w.deleteLater()


# ---- a copy pasted back ----
def test_a_copy_pasted_in_its_own_box_keeps_its_tiles_checklists_and_headings(content):
    value = "# Pump skid\n" + notes_page.tile_line("Book the crane") + "\n- [ ] Order seals"
    content.set_value(value, True)
    content.tiles_from_lists()
    assert content.value() == (value, True)
    content.selectAll()
    copied(content)
    content.set_value("", False)
    content.paste()
    assert content.value() == (value, True)
    assert [b.text() for b in content.blocks() if tile_edit.is_tile(b)] == ["Book the crane"]


def test_two_notes_pages_never_paste_each_other_s_copy(qapp):
    # Each page's copy had a count of its own: two pages that had each copied once took the other's copy as their own.
    a, b = notes(), notes()
    a.set_page("# Alpha\nAlpha line")
    b.set_page("Beta line")
    select(a, 6, 16)  # "Alpha line"
    a.copy()
    b.selectAll()
    b.copy()
    to_end(a)
    a.paste()
    assert a.page() == "# Alpha\nAlpha lineBeta line"
    b.selectAll()
    b.copy()
    to_end(b)
    b.paste()  # its own copy still comes back as its lines
    assert b.page() == "Beta lineBeta line"
