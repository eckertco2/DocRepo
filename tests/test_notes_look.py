"""The notes' text (release 5.282, the design workspace's docs/mods/notes-tasks-plan.md, release L, decisions 1311 to 1313,
board E): Georgia at 11 pt wherever the notes' words are written or read, lines 1.45 times the type with 6 px under each
paragraph, and bullets, rings, guide lines, boxes and strikes painted over Qt's own, so nothing written changes.

The offscreen platform has no fonts of its own, so these check the font asked for; ``test_real_look`` checks the one Windows
gives."""
from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest  # noqa: E402
from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtGui import QColor, QFont, QFontInfo, QTextBlockFormat, QTextCursor  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from libra.ui import notes_look, tokens  # noqa: E402
from libra.ui.capture_window import ContentEdit  # noqa: E402
from libra.ui.checklist_summary import LineEdit  # noqa: E402
from libra.ui.notes_edit import NotesEdit  # noqa: E402
from libra.ui.rich_edit import BULLET, HEADING_SIZES, MARKER, RichEdit  # noqa: E402
from libra.ui.style import page_css  # noqa: E402
from libra.ui.task_pane import AllNotesView, TaskPane  # noqa: E402

LONG = ("The seal on the second pump has been weeping since the walkdown on Monday, and the fitter wants the spare from the "
        "store before the outage window opens, so the crane can be booked for the same shift.")
LIST = "\n".join(["Walkdown", "- Pumps", "  - Pump 3 seal", "  - Pump 4 guard", "- Valves", "1. First", "2. Second"])


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


def shown(edit, value: str, formatted: bool = True, width: int = 420):
    """``edit`` with ``value``, laid out off screen at ``width``."""
    if isinstance(edit, NotesEdit):
        edit.set_page(value)
    else:
        edit.set_value(value, formatted)
    edit.resize(width, 600)
    edit.show()
    QApplication.processEvents()
    return edit


def type_px(font: QFont) -> int:
    """The type's pixel size, as ``notes_look`` reads it (the points' at 96 dpi where the platform has no fonts)."""
    px = QFontInfo(font).pixelSize()
    return px if px > 0 else round(font.pointSizeF() * 4 / 3)


def advance(block) -> float:
    layout = block.layout()
    assert layout.lineCount() >= 2, "the line should wrap"
    return layout.lineAt(1).y() - layout.lineAt(0).y()


def block_with(doc, words: str):
    b = doc.begin()
    while b.isValid():
        if words in b.text():
            return b
        b = b.next()
    raise AssertionError(words)


# ---- CW12: the font ----
def test_the_notes_font_is_georgia_at_the_notes_size(qapp):
    f = tokens.notes_font()
    assert tokens.NOTES_FAMILY == "Georgia" and f.family() == "Georgia" and f.families()[:2] == ["Georgia", "Cambria"]
    assert f.pointSizeF() == tokens.NOTES == 11.0 and f.styleHint() == QFont.StyleHint.Serif
    assert tokens.notes_font(14.5, semibold=True).weight() == QFont.Weight.DemiBold
    assert tokens.ui_font().family() != "Georgia"  # the window's own words stay Segoe UI


def test_every_editor_of_the_notes_takes_georgia(qapp):
    pane = TaskPane(page_css(), 16)
    for box in (NotesEdit(), ContentEdit(), RichEdit(), pane.notes, pane.all_view):
        assert box.font().family() == "Georgia" and box.font().pointSizeF() == tokens.NOTES, type(box).__name__
    assert pane.title.font().family() != "Georgia"  # the Notes heading is the window's words
    row = LineEdit()  # a checklist summary's row is a line of the window's, not the notes'
    assert row.font().family() != "Georgia" and not row.notes_words


def test_headings_are_sized_from_the_notes_size_in_both_editors(qapp):
    notes = shown(NotesEdit(), "# Pumps\nText\n## Pump 3\nMore")
    capture = shown(ContentEdit(), "# Pumps\nText\n## Pump 3\nMore")
    for box in (notes, capture):
        doc = box.document()
        h1, h2 = doc.begin(), block_with(doc, "Pump 3")
        assert h1.begin().fragment().charFormat().fontPointSize() == tokens.NOTES + HEADING_SIZES[1], type(box).__name__
        assert h2.begin().fragment().charFormat().fontPointSize() == tokens.NOTES + HEADING_SIZES[2], type(box).__name__


# ---- CW13: the spacing ----
@pytest.mark.parametrize("make", [NotesEdit, ContentEdit])
def test_a_wrapped_line_advances_one_and_a_half_times_the_type(qapp, make):
    box = shown(make(), LONG, width=300)
    b = box.document().begin()
    assert abs(advance(b) - tokens.NOTES_LINE_EM * type_px(box.font())) <= 1
    assert b.blockFormat().lineHeightType() == QTextBlockFormat.LineHeightTypes.MinimumHeight.value
    assert b.blockFormat().lineHeight() == notes_look.line_height(box.font()) == tokens.NOTES_LINE_PX == 22


def test_all_notes_lines_take_the_notes_line_and_gap(qapp):
    view = AllNotesView()
    view.setFont(tokens.notes_font())
    view.document().setDefaultStyleSheet(page_css())
    # As detail.note_line_html writes a note's line since release 5.282: the class gives its gap, no inline one.
    view.setHtml(f'<p class="nl" style="margin-top: 0px">{LONG}</p><p class="nl" style="margin-top: 0px">Next line</p>')
    view.resize(300, 600)
    view.show()
    QApplication.processEvents()
    b = view.document().begin()
    assert abs(advance(b) - tokens.NOTES_LINE_EM * type_px(tokens.notes_font())) <= 1
    assert b.blockFormat().bottomMargin() == tokens.NOTES_GAP == 6


@pytest.mark.parametrize("make", [NotesEdit, ContentEdit])
def test_six_px_under_a_paragraph_and_a_list_item_and_the_headings_room(qapp, make):
    box = shown(make(), "Intro words\n# Pumps\n- an item\nA paragraph\n## Pump 3\nMore")
    doc = box.document()
    for words in ("Intro words", "an item", "A paragraph", "More"):
        f = block_with(doc, words).blockFormat()
        assert f.bottomMargin() == 6, (type(box).__name__, words)
        assert f.topMargin() == (0 if words != "Intro words" or make is ContentEdit else 2)  # the page's first line, 2 over it
    h1, h2 = block_with(doc, "Pumps").blockFormat(), block_with(doc, "Pump 3").blockFormat()
    assert (h1.topMargin(), h1.bottomMargin(), h1.lineHeight()) == (16, 4, 115)
    assert (h2.topMargin(), h2.bottomMargin(), h2.lineHeight()) == (10, 4, 115)


def test_enter_and_a_new_box_keep_the_notes_spacing(qapp):
    box = ContentEdit()  # as the capture window opens it, empty
    box.show()
    assert box.document().begin().blockFormat().bottomMargin() == 6  # the empty box's first line has it already
    box.setFocus()
    c = box.textCursor()
    c.insertText("One")
    c.insertBlock()
    c.insertText("Two")
    box.setTextCursor(c)
    assert all(block_with(box.document(), w).blockFormat().bottomMargin() == 6 for w in ("One", "Two"))
    assert box.value() == ("One\nTwo", False)  # nothing of the spacing is written


def test_a_picture_line_keeps_its_own_height(qapp):
    notes = NotesEdit()
    f = notes._block_format("picture")
    assert f.lineHeightType() == QTextBlockFormat.LineHeightTypes.ProportionalHeight.value and f.lineHeight() == 100
    assert notes._block_format("text").lineHeight() == tokens.NOTES_LINE_PX  # a line of words, its least height


def test_the_spacing_needs_no_undo_and_isn_t_written(qapp):
    box = shown(NotesEdit(), LIST)
    assert box.page() == LIST
    assert not box.document().isUndoAvailable()


def test_a_capture_texts_value_given_is_unchanged_with_nothing_to_undo(qapp):
    box = shown(ContentEdit(), LIST)
    for value, formatted in ((LIST, True), ("One\nTwo", False), ("", True)):
        box.set_value(value, formatted)
        doc = box.document()
        assert not doc.isModified() and not doc.isUndoAvailable(), value
        assert notes_look.same_spacing(doc.begin().blockFormat(), notes_look.text_format(box.font()))  # spaced all the same
    box.setPlainText("Walkdown done.\nSeal weeping.")
    assert not box.document().isModified() and not box.document().isUndoAvailable()
    box.insertPlainText("!")
    assert box.document().isModified() and box.document().isUndoAvailable()  # an edit is one


# ---- CW14: the marks ----
def colour_at(img, point) -> QColor:
    return QColor(img.pixel(round(point.x()), round(point.y())))


def dark(c: QColor) -> bool:
    return c.lightness() < 200


def test_bullets_are_discs_and_rings_by_level_over_qts_own(qapp):
    box = shown(NotesEdit(), LIST)
    assert box.page() == LIST  # painted, so the Markdown doesn't change
    img = box.viewport().grab().toImage()
    one, two = block_with(box.document(), "Pumps"), block_with(box.document(), "Pump 3 seal")
    c1, c2 = box.bullet_centre(one), box.bullet_centre(two)
    middle = [QColor(img.pixel(int(c.x()), int(c.y()))).lightness() for c in (c1, c2)]  # the pixel the centre is on
    assert middle[0] < 200 and middle[1] > middle[0] + 30  # a disc at level 1, filled; a ring at level 2, open in its middle
    assert any(dark(QColor(img.pixel(int(c2.x() + dx), int(c2.y())))) for dx in (-2, 2))  # its edge drawn
    # Qt's own mark is covered: left of the words, on the item's first line, nothing dark but the bullet (the 3 px next to
    # the words aside, where a first letter's edge can fall, as another file's style sheet may leave the type).
    r = box.cursorRect(QTextCursor(one))
    for x in range(int(r.left() - 22), int(r.left()) - 3):
        for y in range(r.top(), r.bottom()):
            if dark(QColor(img.pixel(x, y))):
                assert abs(x - c1.x()) <= BULLET / 2 + 1.5 and abs(y - c1.y()) <= BULLET / 2 + 1.5, (x, y, c1)


def test_a_numbered_list_keeps_its_numbers(qapp):
    box = shown(NotesEdit(), LIST)
    first = block_with(box.document(), "First")
    assert first.textList().itemText(first) == "1." and box.page() == LIST


def test_a_guide_line_runs_from_under_a_mark_to_its_last_nested_item(qapp):
    box = shown(NotesEdit(), LIST)
    doc = box.document()
    parent, a, b, after = (block_with(doc, w) for w in ("Pumps", "Pump 3 seal", "Pump 4 guard", "Valves"))
    (x, top, bottom), = box.guide_lines(parent)
    assert abs(x - box.bullet_centre(parent).x()) <= 1  # under its own mark
    assert top > box.bullet_centre(parent).y() and bottom == pytest.approx(box._block_rect(a).top())
    (xa, _ta, ba), = box.guide_lines(a)  # through the nested item, down to the next
    (xb, _tb, bb), = box.guide_lines(b)  # and through the last, to its words' end
    assert xa == xb == x and ba == pytest.approx(box._block_rect(b).top()) and bb <= box._block_rect(after).top()
    assert box.guide_lines(after) == []  # nothing nested under it
    img = box.viewport().grab().toImage()
    mid = round((top + bottom) / 2)
    assert QColor(img.pixel(int(x), mid)).name() == tokens.colour("stroke_strong")


def test_a_ticked_item_is_struck_in_paint_and_saved_without_a_strike(qapp):
    page = "- [x] Order the seal\n- [ ] Book the crane"
    box = shown(NotesEdit(), page)
    ticked, open_ = box.document().begin(), box.document().begin().next()
    assert ticked.blockFormat().marker() == MARKER.Checked and box.strike_lines(ticked)
    assert not ticked.begin().fragment().charFormat().fontStrikeOut()  # not a format: nothing saved as struck
    assert box.page() == page and "~~" not in box.page()
    img = box.viewport().grab().toImage()
    (y, left, right), = box.strike_lines(ticked)
    # Between two words, where no letter is, the stroke shows on its own: the strike's colour on its row, none just over it.
    c = QTextCursor(ticked)
    c.setPosition(ticked.position() + len("Order"))
    x0 = box.cursorRect(c).left()
    c.setPosition(ticked.position() + len("Order "))
    x1 = box.cursorRect(c).left()
    x = round((x0 + x1) / 2)
    assert x1 - x0 >= 2 and left < x < right
    strike = tokens.colour("stroke_strong")
    assert strike != tokens.colour("ticked")
    assert QColor(img.pixel(x, int(y))).name() == strike
    assert QColor(img.pixel(x, int(y) - 3)).name() != strike and QColor(img.pixel(x, int(y) + 3)).name() != strike
    assert box.checkbox_point(open_) is not None


def test_a_right_to_left_line_keeps_qts_own_marks(qapp, monkeypatch):
    """A list item or a checklist line in a right-to-left script has its mark on its right, where Qt draws it: the painted
    marks, made for the left, would cover its words' start and sit on the wrong side, so it has none of them."""
    page = "- Pumps\n- \u05e9\u05d0\u05d9\u05d1\u05d4 \u05e8\u05d0\u05e9\u05d5\u05e0\u05d4\n- [x] Order the seal\n- [x] \u05d4\u05d6\u05de\u05e0\u05ea \u05d0\u05d8\u05dd"
    box = shown(NotesEdit(), page)
    painted: list[tuple[str, str]] = []
    for name in ("_paint_bullet", "_paint_box", "_paint_guides", "_paint_strike"):
        real = getattr(RichEdit, name)
        monkeypatch.setattr(RichEdit, name, lambda self, p, b, n=name, f=real: (painted.append((n, b.text())), f(self, p, b))[1])
    box.viewport().grab()
    rtl = [b for b in (box.document().findBlockByNumber(n) for n in range(4)) if b.textDirection() == Qt.LayoutDirection.RightToLeft]
    assert len(rtl) == 2
    assert ("_paint_bullet", "Pumps") in painted and ("_paint_box", "Order the seal") in painted
    assert ("_paint_strike", "Order the seal") in painted
    assert not [x for x in painted if x[1] in {b.text() for b in rtl}]


def test_a_checkbox_is_fourteen_px_with_four_px_corners(qapp):
    from libra.ui.rich_edit import CHECK_BOX

    assert CHECK_BOX == 14 and tokens.RADIUS_CHECK == 4
    box = shown(NotesEdit(), "- [x] Order the seal")
    img = box.viewport().grab().toImage()
    point = box.checkbox_point(box.document().begin())
    c = QColor(img.pixel(point.x(), point.y()))  # the tick's white, or the ticked box's teal to mint (release 5.346)
    assert c.name() == tokens.colour("on_accent") or c.green() > c.red() + 60
