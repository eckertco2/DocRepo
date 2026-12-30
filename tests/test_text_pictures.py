"""Pictures and files in the capture window's text, offscreen (release 5.255, the design workspace's
``docs/mods/notes-tasks-plan.md``, release G: decisions 1108, 1109 and 1114's second half): a pasted picture stays where
it was put, with no row, and Save keeps it there on the page; a file dropped on the text keeps its row and gets a line;
drafts, Clear's Undo and the pinned window keep them; a drawing pastes as a picture and Ctrl+Shift+V as its words; the
pictures among pasted words come in where they sat. ``test_placed_lines.py`` has the rest without Qt. Every name here is
made up."""
from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from datetime import datetime  # noqa: E402
from pathlib import Path  # noqa: E402

import pytest  # noqa: E402
from PySide6.QtCore import QMimeData, QPoint, Qt, QUrl  # noqa: E402
from PySide6.QtGui import QColor, QGuiApplication, QImage, QTextCursor, QTextDocument  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from docrepo import capacity, captures, db, drafts, markup, notes_page, prompts  # noqa: E402
from docrepo.config import Settings  # noqa: E402
from docrepo.model import Model  # noqa: E402
from docrepo.sample import load_sample  # noqa: E402
from docrepo.ui import text_pictures  # noqa: E402
from docrepo.ui.capture_window import PLACED_NOTE, CaptureWindow  # noqa: E402
from docrepo.ui.context import AppContext  # noqa: E402
from docrepo.ui.notes_edit import NotesEdit  # noqa: E402
from docrepo.ui.save_link import SAVE  # noqa: E402

NOW = datetime(2026, 10, 8, 14, 10)
PICTURE = "Picture 2026-10-08 1410.png"
RIGGING = "T000012"
CLIPBOARDS = Path(__file__).parent / "fixtures" / "clipboard"
IMAGE = int(QTextDocument.ResourceType.ImageResource.value)


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def ctx(qapp, data_root, fs):
    conn = db.connect(fs, data_root)
    load_sample(conn)
    settings = Settings(me="P001")
    capacity.rebuild_all(conn, NOW.date(), settings)
    prompts.write_defaults(fs, data_root)
    told: list[tuple[str, str]] = []
    context = AppContext(conn, data_root, fs, settings, notify=lambda t, m: told.append((t, m)), now=lambda: NOW)
    context.told = told  # type: ignore[attr-defined]
    yield context
    conn.close()


def make(ctx) -> CaptureWindow:
    w = CaptureWindow(ctx)
    w.resize(900, 700)
    w.show_capture()
    return w


@pytest.fixture
def window(ctx):
    w = make(ctx)
    yield w
    QApplication.processEvents()
    w._items_timer.stop()
    w._draft_timer.stop()
    if w.pin_window is not None:
        w.pin_window.hide()
        w.pin_window.deleteLater()
    w.hide()
    w.deleteLater()


def image(colour: str = "#3b78c4", w: int = 1200, h: int = 300) -> QImage:
    img = QImage(w, h, QImage.Format.Format_RGB32)
    img.fill(QColor(colour))
    return img


def paste_picture(edit, img: QImage) -> None:
    md = QMimeData()
    md.setImageData(img)
    edit.insertFromMimeData(md)


def caret(edit, line: int, end: bool = False) -> None:
    """The caret at the start (or ``end``) of a line, by number."""
    b = edit.document().findBlockByNumber(line)
    c = QTextCursor(b)
    if end:
        c.movePosition(QTextCursor.MoveOperation.EndOfBlock)
    edit.setTextCursor(c)


def lines(w: CaptureWindow) -> list[str]:
    return w.content.value()[0].split("\n")


def drawn(edit, kind: str, key: str) -> QImage:
    found = edit.document().resource(IMAGE, QUrl(markup.placed_url(kind, key)))
    assert isinstance(found, QImage) and not found.isNull()
    return found


# ---- a pasted picture (decision 1108) ----
def test_a_pasted_picture_stays_in_the_text_where_it_was_put(window):
    window.set_task(RIGGING)
    window.content.setPlainText("Rigging plan for P-204A\nThe sling angle, as Mike set it")
    caret(window.content, 1)
    paste_picture(window.content, image())
    assert window.files == [] and list(window.in_text) == [PICTURE]  # no row: it's in the text
    assert lines(window) == ["Rigging plan for P-204A", markup.placed_line("picture", PICTURE), "The sling angle, as Mike set it"]
    shown = drawn(window.content, "picture", PICTURE)
    assert shown.width() / shown.devicePixelRatio() == text_pictures.PICTURE_WIDTH  # every pixel kept, drawn 560 wide
    assert window.content.textCursor().block().text() == "The sling angle, as Mike set it"
    assert [(r.name, r.placed, r.part.pasted) for r in window.draft().files] == [(PICTURE, PICTURE, True)]
    assert "puts the notes and 1 file on" in window.does.text()  # a file: not text alone on the task's page
    # Ctrl+Z takes it out of the text, and out of what Save keeps; Ctrl+Y brings it back.
    window.content.document().undo()
    assert lines(window) == ["Rigging plan for P-204A", "The sling angle, as Mike set it"] and window.draft().files == []
    window.content.document().redo()
    assert [r.name for r in window.draft().files] == [PICTURE]


def test_a_pictures_line_has_the_notes_gap_under_it(window):
    """Release 5.282 (decision 1312): the picture's own line is spaced as a line of text is, 6 px under it, and keeps the
    picture's height, as do the lines round it."""
    from docrepo.ui import notes_look

    window.content.setPlainText("Rigging plan for P-204A\nThe sling angle, as Mike set it")
    for line, end in ((0, True), (1, False)):  # after the words, and in the middle of them
        caret(window.content, line, end=end)
        paste_picture(window.content, image(w=300, h=120))
    want = notes_look.text_format(window.content.font())
    doc = window.content.document()
    pictures = [b for b in (doc.findBlockByNumber(n) for n in range(doc.blockCount())) if text_pictures.placed_in(b)]
    assert len(pictures) == 2
    for b in pictures:
        assert notes_look.same_spacing(b.blockFormat(), want) and b.blockFormat().bottomMargin() == notes_look.gap()
        assert b.layout().boundingRect().height() >= 120 / 2  # the picture's own height, drawn at half its pixels or more
    unspaced = [b.text() for b in (doc.findBlockByNumber(n) for n in range(doc.blockCount()))
                if not notes_look.same_spacing(b.blockFormat(), want)]
    assert unspaced == []


def test_words_typed_beside_a_picture_stay_on_their_own_line(window):
    paste_picture(window.content, image(w=300))
    window.content.textCursor().insertText("The nameplate")
    assert lines(window) == [markup.placed_line("picture", PICTURE), "The nameplate"]
    caret(window.content, 0, end=True)  # typed on the picture's own line: its words first, then the picture
    window.content.textCursor().insertText(" (V-110)")
    assert lines(window)[:2] == [" (V-110)", markup.placed_line("picture", PICTURE)]
    second = image("#2e9483", w=200)
    paste_picture(window.content, second)
    assert list(window.in_text) == [PICTURE, "Picture 2026-10-08 1410 (2).png"]  # a name of its own


def test_save_keeps_the_picture_where_it_was_and_the_page_shows_it_there(window, ctx):
    window.set_task(RIGGING)
    window.content.setPlainText("Rigging plan for P-204A\nTom to sign it off")
    caret(window.content, 1)
    paste_picture(window.content, image())
    window.save()
    assert not window.isVisible() and window.in_text == {}
    m = Model(ctx.conn)
    c = max(m.captures.values(), key=lambda x: x.id)
    (doc,) = c.document_ids
    kept = (captures.capture_folder(ctx.data_root, c.id, c.saved) / "capture.md").read_text(encoding="utf-8")
    assert f"Rigging plan for P-204A\n![{PICTURE}](document:{doc})\nTom to sign it off" in kept
    assert (captures.capture_folder(ctx.data_root, c.id, c.saved) / "attachments" / PICTURE).read_bytes()[:4] == b"\x89PNG"
    page = notes_page.get(ctx.conn, RIGGING).split("\n")
    i = page.index("Rigging plan for P-204A")
    assert page[i:i + 4] == ["Rigging plan for P-204A", notes_page.item_line("picture", PICTURE, doc), "  - ", "Tom to sign it off"]
    assert sum(doc in x for x in page) == 1


def test_a_picture_whose_line_is_taken_out_isnt_saved(window, ctx):
    window.set_task(RIGGING)
    window.content.setPlainText("Sling check done")
    caret(window.content, 0, end=True)
    paste_picture(window.content, image())
    assert text_pictures.remove(window.content, "picture", PICTURE)
    assert lines(window) == ["Sling check done", ""] or lines(window) == ["Sling check done"]
    assert window.draft().files == [] and PICTURE in window.in_text  # kept for Ctrl+Z, but Save leaves it out
    window.save()
    assert not any(d.name == PICTURE for d in Model(ctx.conn).documents.values())


# ---- a file dropped on the text (decision 1108) ----
def test_a_file_dropped_on_the_text_gets_a_line_there_and_keeps_its_row(window, tmp_path):
    notes = tmp_path / "Lift notes.txt"
    notes.write_text("Sling angle 60 degrees", encoding="utf-8")
    window.content.setPlainText("Before the lift\nAfter it")
    caret(window.content, 1)
    window._dropped_on_text("files", [str(notes)])
    (entry,) = window.files
    assert entry.row.placed == "Lift notes.txt" and entry.note.text() == PLACED_NOTE and not entry.row.save_a_copy
    assert lines(window) == ["Before the lift", markup.placed_line("file", "Lift notes.txt"), "After it"]
    assert drawn(window.content, "file", "Lift notes.txt").width() > 0  # its icon and its name
    # Taking its line out leaves its row; Ctrl+Z puts the line back; removing its row takes its line out.
    assert text_pictures.remove(window.content, "file", "Lift notes.txt")
    assert len(window.files) == 1 and lines(window) == ["Before the lift", "After it"]
    window.content.document().undo()
    assert lines(window)[1] == markup.placed_line("file", "Lift notes.txt")
    window._remove_file(entry)
    assert window.files == [] and lines(window) == ["Before the lift", "After it"]


def test_a_drop_on_the_zones_over_the_text_puts_the_line_where_it_landed(window, tmp_path):
    sketch, spec = tmp_path / "Seal sketch.txt", tmp_path / "Pump spec.txt"
    sketch.write_text("made up", encoding="utf-8")
    spec.write_text("made up", encoding="utf-8")
    window.content.setPlainText("First line\nSecond line")
    QApplication.processEvents()
    second = window.content.cursorRect(QTextCursor(window.content.document().findBlockByNumber(1))).center()
    window.zones.dropped_at = window.content.viewport().mapToGlobal(QPoint(2, second.y()))
    window.zone_dropped(SAVE, [str(sketch)])
    window.zones.dropped_at = None
    assert lines(window) == ["First line", markup.placed_line("file", "Seal sketch.txt"), "Second line"]
    assert window.files[0].row.save_a_copy  # dropped on Save in DocRepo
    window.zone_dropped(SAVE, [str(spec)])  # away from the text (or from the pinned window): a row only, as before
    assert window.files[1].row.placed == "" and markup.placed_line("file", "Pump spec.txt") not in lines(window)


def test_save_names_the_dropped_file_s_document_on_its_line(window, ctx, tmp_path):
    notes = tmp_path / "Lift notes.txt"
    notes.write_text("Sling angle 60 degrees", encoding="utf-8")
    window.set_task(RIGGING)
    window.content.setPlainText("Before the lift\nAfter it")
    caret(window.content, 1)
    window._dropped_on_text("files", [str(notes)])
    window.files[0].desc.setText("The lift notes, made up")
    window.save()
    m = Model(ctx.conn)
    c = max(m.captures.values(), key=lambda x: x.id)
    (doc,) = c.document_ids
    kept = (captures.capture_folder(ctx.data_root, c.id, c.saved) / "capture.md").read_text(encoding="utf-8")
    assert f"Before the lift\n[File: Lift notes.txt](document:{doc})\nAfter it" in kept
    page = notes_page.get(ctx.conn, RIGGING).split("\n")
    i = page.index("Before the lift")
    assert page[i:i + 3] == ["Before the lift", notes_page.file_line("File: Lift notes.txt, The lift notes, made up", doc), "After it"]


# ---- drafts, Clear and the pinned window ----
def test_a_draft_keeps_the_text_s_pictures_and_file_lines(window, ctx, tmp_path):
    notes = tmp_path / "Lift notes.txt"
    notes.write_text("Sling angle 60 degrees", encoding="utf-8")
    window.content.setPlainText("Crane pad")
    caret(window.content, 0, end=True)
    paste_picture(window.content, image("#2e9483"))
    window._dropped_on_text("files", [str(notes)])
    before = window.content.value()
    assert window.keep_draft()
    draft_id = window.draft_id
    saved = drafts.read(ctx.data_root, draft_id)
    assert saved["text_pictures"] == [{"name": PICTURE, "stored": f"pictures/1 {PICTURE}"}]
    assert (drafts.folder(ctx.data_root, draft_id) / "pictures" / f"1 {PICTURE}").read_bytes()[:4] == b"\x89PNG"
    assert drafts.Draft(draft_id, saved).file_count() == 2
    window.hide()
    again = make(ctx)
    try:
        again.open_draft(draft_id)
        assert again.content.value() == before and list(again.in_text) == [PICTURE]
        assert drawn(again.content, "picture", PICTURE).pixelColor(5, 5) == QColor("#2e9483")
        assert drawn(again.content, "file", "Lift notes.txt").width() > 0 and again.files[0].row.placed == "Lift notes.txt"
        assert [r.name for r in again.draft().files] == ["Lift notes.txt", PICTURE]
    finally:
        again._draft_timer.stop()
        again.hide()
        again.deleteLater()


def test_clear_and_undo_bring_the_text_s_picture_back(window):
    window.content.setPlainText("Cleared by mistake")
    caret(window.content, 0, end=True)
    paste_picture(window.content, image())
    window.clear()
    assert window.in_text == {} and window.content.value()[0] == ""
    window.undo_clear.click()
    assert list(window.in_text) == [PICTURE] and lines(window)[:2] == ["Cleared by mistake", markup.placed_line("picture", PICTURE)]
    assert drawn(window.content, "picture", PICTURE)


def test_the_pinned_window_shows_the_text_s_picture(window):
    window.set_task(RIGGING)
    paste_picture(window.content, image())
    window.pin()
    assert text_pictures.holds(window.pin_window.text, "picture", PICTURE)


def test_each_capture_window_keeps_its_own_pictures(window, ctx):
    other = make(ctx)
    try:
        paste_picture(window.content, image("#3b78c4"))
        paste_picture(other.content, image("#c43b3b"))
        assert list(window.in_text) == list(other.in_text) == [PICTURE]  # the same minute's name, in two windows
        assert drawn(window.content, "picture", PICTURE).pixelColor(5, 5) == QColor("#3b78c4")
        assert drawn(other.content, "picture", PICTURE).pixelColor(5, 5) == QColor("#c43b3b")
    finally:
        other._draft_timer.stop()
        other.hide()
        other.deleteLater()


# ---- drawings and Paste words (decision 1109) ----
def _drawing() -> QMimeData:
    md = QMimeData()
    md.setImageData(image("#c47a3b", w=400, h=200))
    md.setHtml((CLIPBOARDS / "powerpoint.html").read_text(encoding="utf-8"))
    md.setText("Lift zone P-204A\nCrane pad, exclusion line, V-110")
    return md


class _Clipboard:
    def __init__(self, md: QMimeData) -> None:
        self.md = md

    def mimeData(self):  # noqa: N802 - Qt's name
        return self.md


def test_a_drawing_pastes_as_a_picture_and_ctrl_shift_v_as_its_words(window, monkeypatch):
    md = _drawing()
    window.content.insertFromMimeData(md)
    assert list(window.in_text) == [PICTURE] and lines(window)[0] == markup.placed_line("picture", PICTURE)
    monkeypatch.setattr(QGuiApplication, "clipboard", staticmethod(lambda: _Clipboard(md)))  # no QMimeData of Python's on the clipboard
    QTest.keyClick(window.content, Qt.Key.Key_V, Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.ShiftModifier)
    assert list(window.in_text) == [PICTURE]  # no second picture
    assert "Lift zone P-204A" in window.content.plain() and "Crane pad, exclusion line, V-110" in window.content.plain()
    # Word's copy carries a picture beside its HTML too, and pastes as its words.
    word = QMimeData()
    word.setImageData(image())
    word.setHtml((CLIPBOARDS / "word.html").read_text(encoding="utf-8"))
    word.setText("Pump skid")
    window.content.insertFromMimeData(word)
    assert list(window.in_text) == [PICTURE] and "Pump skid" in window.content.plain()


def test_the_right_click_menu_has_paste_words_after_paste(window, qapp):
    for edit in (window.content, NotesEdit()):
        menu = edit.createStandardContextMenu()
        names = [a.objectName() for a in menu.actions()]
        assert names[names.index("edit-paste") + 1] == "edit-paste-words"
        assert menu.actions()[names.index("edit-paste-words")].text().startswith("Paste words")


def test_a_notes_page_takes_a_drawing_as_its_picture(qapp):
    n = NotesEdit()
    n.resize(700, 400)
    n.set_page("Before")
    c = n.textCursor()
    c.movePosition(QTextCursor.MoveOperation.End)
    n.setTextCursor(c)
    got: list[QImage] = []
    n.image_pasted.connect(got.append)
    n.insertFromMimeData(_drawing())
    assert len(got) == 1 and n.page() == "Before"  # the page's window keeps it as a picture capture, at the caret
    n.insert_words(_drawing())
    assert len(got) == 1 and "Lift zone P-204A" in n.page()


# ---- pictures among pasted words (decision 1114's second half) ----
def _word_with_pictures(tmp_path) -> QMimeData:
    one = tmp_path / "clip_image001.png"
    image("#3b78c4", w=160, h=107).save(str(one))
    html = (CLIPBOARDS / "word-pictures.html").read_text(encoding="utf-8")
    html = html.replace("PICTURE_ONE", QUrl.fromLocalFile(str(one)).toString())
    html = html.replace("PICTURE_TWO", QUrl.fromLocalFile(str(tmp_path / "clip_image002.png")).toString())  # gone already
    md = QMimeData()
    md.setHtml(html)
    md.setText("Rigging plan for P-204A")
    return md


def test_pictures_among_pasted_words_come_in_where_they_sat(window, tmp_path):
    window.content.insertFromMimeData(_word_with_pictures(tmp_path))
    assert list(window.in_text) == [PICTURE] and window.files == []
    got = lines(window)
    assert got[:2] == ["Rigging plan for P-204A", markup.placed_line("picture", PICTURE)]
    # The picture that's gone leaves its paragraph empty, as before release 5.255.
    assert [markup.to_plain(x) for x in got[2:] if x.strip()] == ["- Dana checks the slings", "- Mike books the crane", "The lift is on V-110's side."]
    assert window.error.text() == "The picture among the pasted words wasn't kept: copy it on its own to paste it."  # the one gone
    window.content.document().undo()  # the paste is one step
    assert window.content.value()[0] == ""
    window.content.insert_words(_word_with_pictures(tmp_path))  # Ctrl+Shift+V: the words alone
    assert markup.placed_line("picture", "Picture 2026-10-08 1410 (2).png") not in lines(window)
    assert "Mike books the crane" in window.content.plain()


def test_a_notes_page_takes_the_pictures_among_pasted_words_in_place(qapp, tmp_path):
    n = NotesEdit()
    n.resize(700, 400)
    n.set_page("Before")
    c = n.textCursor()
    c.movePosition(QTextCursor.MoveOperation.End)
    n.setTextCursor(c)
    said: list[str] = []
    n.message.connect(said.append)
    n.image_pasted.connect(lambda img: n.insert_item("picture", "Picture 1.png", "D000091"))  # as the page's window does
    n.insertFromMimeData(_word_with_pictures(tmp_path))
    page = n.page().split("\n")
    i = page.index(notes_page.item_line("picture", "Picture 1.png", "D000091"))
    assert "Rigging plan for P-204A" in page[i - 1] and page[i + 1] == "  - "
    assert notes_page.read_line(page[i + 2]).kind != "picture" and "Dana" in page[i + 2]
    assert said == ["The picture among the pasted words wasn't kept: copy it on its own to paste it."]
