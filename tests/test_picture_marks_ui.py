"""The markup window (release 5.256, the design workspace's ``docs/mods/notes-tasks-plan.md``, release H: decisions 1110 and
1111), offscreen over a made-up picture and the sample data: each tool's mark in the saved PNG's pixels, and a crop's size;
picking, moving, removing, Undo and Redo; Cancel asking when there are marks; and on a notes page, a double-click opening
the window (its ``exec`` never run), Save keeping a marked-up copy in the picture's place with its description, the original
untouched, Start again from the original, a Ctrl+click still opening the file, and the work window's page too."""
from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from datetime import datetime  # noqa: E402

import pytest  # noqa: E402
from PySide6.QtCore import QMimeData, QPoint, QPointF, QRectF, Qt, QUrl  # noqa: E402
from PySide6.QtGui import QColor, QContextMenuEvent, QImage, QTextCursor, QTextDocument  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from docrepo import captures, edits, file_cards, markup, notes_page  # noqa: E402
from docrepo.colours import MARKS  # noqa: E402
from docrepo.config import Settings  # noqa: E402
from docrepo.model import Model  # noqa: E402
from docrepo.ui import picture_marks, work_window  # noqa: E402
from docrepo.ui.browse_window import BrowseWindow  # noqa: E402
from docrepo.ui.capture_window import ORIGINAL_NOTE, CaptureWindow  # noqa: E402
from docrepo.ui.context import AppContext  # noqa: E402
from docrepo.ui.lists import page_commands  # noqa: E402
from docrepo.ui.picture_marks import MarkupWindow  # noqa: E402

AT = datetime(2026, 10, 8, 14, 10)
SETTINGS = Settings(me="P001")
WHITE = "#ffffff"
IMAGE = int(QTextDocument.ResourceType.ImageResource.value)


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


def picture(colour: str = WHITE, w: int = 200, h: int = 100) -> QImage:
    img = QImage(w, h, QImage.Format.Format_RGB32)
    img.fill(QColor(colour))
    return img


def settle() -> None:
    for _ in range(4):
        QApplication.processEvents()


@pytest.fixture
def window(qapp):
    w = MarkupWindow(None, picture(), "Pump skid.png")
    w.ask_discard = lambda: True
    w.show()  # offscreen
    settle()
    yield w
    w.ask_discard = lambda: True
    w.close()
    w.deleteLater()


def at(w: MarkupWindow, x: float, y: float) -> QPoint:
    """Where the picture's pixel (x, y) is in the window's view."""
    return w.view.mapFromScene(QPointF(x, y))


def drag(w: MarkupWindow, a: tuple[float, float], b: tuple[float, float]) -> None:
    v = w.view.viewport()
    pa, pb = at(w, *a), at(w, *b)
    QTest.mousePress(v, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, pa)
    QTest.mouseMove(v, (pa + pb) / 2)
    QTest.mouseMove(v, pb)
    QTest.mouseRelease(v, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, pb)
    settle()


def saved(w: MarkupWindow) -> QImage:
    w.save()
    assert w.png is not None and w.png.startswith(b"\x89PNG")
    return QImage.fromData(w.png, "PNG")


def near(c: QColor, hex_: str, by: int = 40) -> bool:
    want = QColor(hex_)
    return all(abs(a - b) <= by for a, b in ((c.red(), want.red()), (c.green(), want.green()), (c.blue(), want.blue())))


def any_near(img: QImage, box: QRectF, hex_: str, by: int = 40) -> bool:
    r = box.toRect()
    return any(near(img.pixelColor(x, y), hex_, by) for x in range(r.left(), r.right() + 1) for y in range(r.top(), r.bottom() + 1))


# ---- the window (decision 1111) ----
def test_it_opens_on_the_arrow_in_red_at_the_picture_s_size_and_writes_nothing(window, tmp_path):
    w = window
    assert w.windowTitle() == "Mark up Pump skid.png"
    assert w.tool == "arrow" and w.tool_buttons["arrow"].isChecked() and w.colour == MARKS["Red"] == "#d92d20"
    assert [k for k, *_ in picture_marks.TOOLS] == ["pick", "arrow", "box", "text", "highlight", "crop"]
    assert [b.letter for b in w.tool_buttons.values()] == ["V", "A", "B", "T", "H", "C"]
    assert list(w.swatches) == ["Red", "Yellow", "Blue", "Black"]
    assert not w.commit_button.isEnabled() and not w.undo_button.isEnabled()
    assert w.view.transform().m11() == pytest.approx(1.0)  # a small picture at its own size, never blown up
    w.save()  # nothing marked: nothing to keep, and it says so
    assert w.png is None and w.isVisible() and "Nothing's marked" in w.said.text()
    assert list(tmp_path.iterdir()) == []


def test_each_tool_s_mark_is_in_the_saved_picture(window):
    w = window
    drag(w, (20, 80), (80, 30))  # an arrow, in red
    w.pick_tool("box")
    drag(w, (110, 10), (150, 40))
    w.pick_colour("Blue")
    w.pick_tool("highlight")
    drag(w, (150, 60), (190, 90))
    w.pick_colour("Black")
    w.add_text(QPointF(5, 5), "P-204A")
    assert sorted(m.kind for m in w.marks()) == ["arrow", "box", "highlight", "text"]
    img = saved(w)
    assert img.size() == picture().size()
    assert near(img.pixelColor(50, 55), MARKS["Red"])  # on the arrow's line
    assert any_near(img, QRectF(74, 30, 8, 8), MARKS["Red"])  # its head
    assert near(img.pixelColor(110, 25), MARKS["Red"]) and near(img.pixelColor(130, 25), WHITE, 4)  # the box's edge; inside it, untouched
    blue, a = QColor(MARKS["Blue"]), picture_marks.HIGHLIGHT_ALPHA  # blue at under half over white
    over_white = QColor(*(round(255 * (1 - a) + v * a) for v in (blue.red(), blue.green(), blue.blue())))
    assert near(img.pixelColor(170, 75), over_white.name(), 6) and not near(img.pixelColor(170, 75), WHITE, 40)
    text = w.marks()[0] if w.marks()[0].kind == "text" else next(m for m in w.marks() if m.kind == "text")
    box = text.mapRectToScene(text.ground())
    assert any_near(img, box.adjusted(4, 4, -4, -4), MARKS["Black"], 60)  # its words
    assert near(img.pixelColor(int(box.left()) + 4, int(box.bottom()) - 4), WHITE, 4)  # on its white ground
    assert w.result() == MarkupWindow.DialogCode.Accepted


def test_a_crop_keeps_only_its_part_and_undo_puts_the_rest_back(window):
    w = window
    w.pick_tool("box")
    drag(w, (110, 10), (150, 40))
    w.pick_tool("crop")
    drag(w, (100, 0), (200, 60))
    assert w.crop == QRectF(100, 0, 100, 60) and w.image().size().toTuple() == (100, 60)
    assert near(w.image().pixelColor(10, 25), MARKS["Red"])  # the box's left edge, at x 110 of the picture
    w.stack.undo()
    assert w.crop is None and w.image().size().toTuple() == (200, 100)
    w.stack.redo()
    assert saved(w).size().toTuple() == (100, 60)


def test_a_mark_is_picked_moved_recoloured_removed_and_undone(window):
    w = window
    box = w.add_box(QRectF(40, 20, 60, 40))
    w.pick_tool("pick")
    QTest.mouseClick(w.view.viewport(), Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, at(w, 40, 40))
    settle()
    assert w.picked() == [box] and w.said.text().startswith("Box picked")
    drag(w, (40, 40), (60, 50))
    assert box.pos() == QPointF(20, 10)
    w.pick_colour("Yellow")
    assert box.colour == MARKS["Yellow"] and w.colour == MARKS["Yellow"]
    QTest.keyClick(w.view, Qt.Key.Key_Delete)
    assert box.scene() is None and w.marks() == []
    QTest.keyClick(w.view, Qt.Key.Key_Z, Qt.KeyboardModifier.ControlModifier)
    assert box.scene() is w.scene and box.colour == MARKS["Yellow"]
    QTest.keyClick(w.view, Qt.Key.Key_Z, Qt.KeyboardModifier.ControlModifier)
    assert box.colour == MARKS["Red"]
    QTest.keyClick(w.view, Qt.Key.Key_Z, Qt.KeyboardModifier.ControlModifier)
    assert box.pos() == QPointF(0, 0)
    QTest.keyClick(w.view, Qt.Key.Key_Y, Qt.KeyboardModifier.ControlModifier)
    assert box.pos() == QPointF(20, 10)
    QTest.keyClick(w.view, Qt.Key.Key_B)  # a tool's letter picks it
    assert w.tool == "box" and w.tool_buttons["box"].isChecked()


def test_a_drawing_tool_draws_over_a_highlight_and_pick_picks_it(window):
    w = window
    band = w.add_highlight(QRectF(20, 20, 160, 60))
    drag(w, (40, 50), (150, 50))  # the arrow tool, inside the highlight
    assert sorted(m.kind for m in w.marks()) == ["arrow", "highlight"] and band.pos() == QPointF(0, 0)
    w.pick_tool("pick")
    QTest.mouseClick(w.view.viewport(), Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, at(w, 30, 70))
    settle()
    assert w.picked() == [band]


def test_a_click_alone_draws_nothing_and_a_text_box_takes_typed_words(window):
    w = window
    QTest.mouseClick(w.view.viewport(), Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, at(w, 50, 50))
    settle()
    assert w.marks() == [] and w.stack.count() == 0
    w.pick_tool("text")
    QTest.mouseClick(w.view.viewport(), Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, at(w, 30, 30))
    settle()
    mark = w.typing()
    assert mark is not None and w.stack.count() == 0  # kept only once its words are done
    mark.textCursor().insertText("Check V-110 ")
    w.end_words(mark)
    assert mark.toPlainText() == "Check V-110" and w.stack.count() == 1 and w.typing() is None
    w.edit_words(mark)
    c = mark.textCursor()
    c.select(QTextCursor.SelectionType.Document)
    c.removeSelectedText()
    mark.setTextCursor(c)
    w.end_words(mark)  # its words all taken out: removed, which Undo brings back as it was
    assert mark.scene() is None
    w.stack.undo()
    assert mark.scene() is w.scene and mark.toPlainText() == "Check V-110"
    w.pick_tool("text")
    w.start_text(QPointF(100, 60))
    w.pick_tool("arrow")  # an empty one is left out
    assert len(w.marks()) == 1


def test_cancel_with_marks_asks_first(window):
    w = window
    asked: list[bool] = []
    w.ask_discard = lambda: asked.append(True) or False
    w.reject()
    assert asked == [] and not w.isVisible()  # nothing marked: it closes without asking
    w2 = MarkupWindow(None, picture(), "Pump skid.png")
    w2.ask_discard = lambda: asked.append(True) or False
    w2.show()
    w2.add_arrow(QPointF(10, 10), QPointF(60, 60))
    QTest.keyClick(w2.view, Qt.Key.Key_Escape)
    assert asked == [True] and w2.isVisible() and w2.png is None
    w2.ask_discard = lambda: True
    w2.reject()
    assert not w2.isVisible() and w2.png is None
    w2.deleteLater()


def test_a_big_picture_s_marks_are_drawn_bigger():
    assert picture_marks.unit_of(picture(w=600).size()) == 1.0
    assert picture_marks.unit_of(picture(w=2800, h=1400).size()) == pytest.approx(4.0)


# ---- the copy's name and its capture (decision 1111) ----
def test_a_marked_up_copy_s_name():
    assert edits.marked_up_name("Pump skid.png") == "Pump skid (marked up).png"
    assert edits.marked_up_name("Pump skid.jpg") == "Pump skid (marked up).png"
    assert edits.marked_up_name("Pump skid (marked up).png") == "Pump skid (marked up).png"
    assert edits.marked_up_name("Pump skid (marked up) (2).png") == "Pump skid (marked up).png"


def test_the_copy_is_a_new_file_of_the_task_and_names_its_original(sample_root, qapp):
    conn, root, fs = sample_root
    _cid, first, name = edits.add_page_picture(conn, root, fs, SETTINGS, "T000012", b"\x89PNG first", AT)
    original = (root / "Tasks" / "T000012" / "Files" / name).read_bytes()
    cid, doc, copy = edits.add_marked_picture(conn, root, fs, SETTINGS, "T000012", b"\x89PNG marked", first, AT)
    m = Model(conn)
    assert copy == "Picture 2026-10-08 1410 (marked up).png" and doc != first and m.captures[cid].page_made
    assert (root / "Tasks" / "T000012" / "Files" / copy).read_bytes() == b"\x89PNG marked"
    assert (root / "Tasks" / "T000012" / "Files" / name).read_bytes() == original and m.documents[first].name == name
    md = captures.capture_md_path(root, m.captures[cid]).read_text(encoding="utf-8")
    # In Save's one write of capture.md: the copy, and the first picture it was made from.
    assert f'marked_from: {{"{doc}":"{first}"}}' in md and md.index("documents:") < md.index("marked_from:")
    assert captures.marked_from(root, m, doc) == first and captures.marked_from(root, m, first) is None
    assert (root.joinpath(*file_cards.card_parts(doc))).is_file()  # its card, as a pasted picture's (release 5.254)
    # Marked again: the marks are part of the new copy, which still names the first picture, and its name is numbered.
    _c2, again, copy2 = edits.add_marked_picture(conn, root, fs, SETTINGS, "T000012", b"\x89PNG again", doc, AT)
    m = Model(conn)
    assert copy2 == "Picture 2026-10-08 1410 (marked up) (2).png" and captures.marked_from(root, m, again) == first
    # A later rewrite of capture.md (a fix, filing) keeps marked_from.
    captures.write_capture_md(fs, root, m, cid, "")
    assert captures.marked_from(root, Model(conn), doc) == first


# ---- on a notes page (decision 1110) ----
@pytest.fixture
def browse(qapp, sample_root):
    conn, root_, fs = sample_root
    ctx = AppContext(conn, root_, fs, SETTINGS, now=lambda: AT)
    capture = CaptureWindow(ctx)
    w = BrowseWindow(ctx, capture)
    w.confirm = lambda title, text: True
    w.show_browse()
    yield w
    for win in list(w.work_windows.values()):
        win.close()
    capture.deleteLater()
    w.deleteLater()


def pasted(browse, pane=None) -> str:
    """A picture pasted on the page, with "The nameplate" typed as its description and the page saved: its document."""
    pane = pane or browse.task_pane
    notes = pane.notes
    c = notes.textCursor()
    c.movePosition(QTextCursor.MoveOperation.End)
    notes.setTextCursor(c)
    browse._picture_pasted(picture("#3b78c4", 300, 120), pane)
    notes.textCursor().insertText("The nameplate")
    notes.save_now()
    m = Model(browse.conn)
    return max((c for c in m.captures.values() if c.page_made), key=lambda c: c.id).document_ids[0]


def picture_point(notes, doc: str) -> QPoint:
    pic = next(b for b in notes.blocks() if notes.kind(b) == "picture" and notes._image_ref(b) == doc)
    p = notes.cursorRect(QTextCursor(pic)).center()
    p.setX(p.x() + 40)
    return p


def marking(seen: list[tuple[str, object]]):
    """In place of ``run_dialog``: the window's exec never runs; an arrow drawn and Save pressed instead. ``seen`` gets each
    window's title and the window it opened over."""
    def run(dialog) -> bool:
        assert isinstance(dialog, MarkupWindow)
        seen.append((dialog.windowTitle(), dialog.parentWidget()))
        dialog.add_arrow(QPointF(10, 10), QPointF(80, 60))
        dialog.save()
        return dialog.result() == MarkupWindow.DialogCode.Accepted
    return run


def test_a_double_click_marks_the_picture_up_in_its_place(browse, monkeypatch):
    browse.go_task("T000012")
    notes = browse.task_pane.notes
    first = pasted(browse)
    root = browse.ctx.data_root
    file_ = edits.source_of(root, Model(browse.conn), first)
    before = file_.read_bytes()
    seen: list[tuple[str, object]] = []
    browse.run_dialog = marking(seen)
    started: list[str] = []
    monkeypatch.setattr(page_commands, "PICTURE_STARTER", started.append)
    QTest.mouseDClick(notes.viewport(), Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, picture_point(notes, first))
    settle()
    assert len(seen) == 1 and seen[0][0] == "Mark up Picture 2026-10-08 1410.png" and started == []
    m = Model(browse.conn)
    copy = max((c for c in m.captures.values() if c.page_made), key=lambda c: c.id).document_ids[0]
    name = "Picture 2026-10-08 1410 (marked up).png"
    page = notes_page.get(browse.conn, "T000012")
    assert f"- ![{name}](document:{copy})\n  - The nameplate" in page and f"(document:{first})" not in page
    assert m.documents[copy].description == "The nameplate"
    assert first in m.documents and file_.read_bytes() == before  # the original: its document and its file as they were
    assert QImage(str(edits.source_of(root, m, copy))).size().toTuple() == (300, 120)
    assert name in browse.task_pane.bottom.toPlainText()
    # A Ctrl+click on the copy still opens its file.
    QTest.mouseClick(notes.viewport(), Qt.MouseButton.LeftButton, Qt.KeyboardModifier.ControlModifier, picture_point(notes, copy))
    assert len(started) == 1 and started[0].endswith(name)


def test_the_menu_marks_up_and_starts_again_from_the_original(browse):
    browse.go_task("T000012")
    notes = browse.task_pane.notes
    first = pasted(browse)
    seen: list[tuple[str, object]] = []
    browse.run_dialog = marking(seen)

    def menu_on(doc: str) -> dict[str, object]:
        p = picture_point(notes, doc)
        notes.contextMenuEvent(QContextMenuEvent(QContextMenuEvent.Reason.Mouse, p, notes.viewport().mapToGlobal(p)))
        actions = {a.text().partition("\t")[0]: a for a in notes._menu.actions() if a.text()}
        notes._menu.close()
        return actions

    names = list(menu_on(first))
    assert names[:3] == ["Mark up…", "Open picture", "Go to its document"]
    menu_on(first)["Mark up…"].trigger()
    settle()
    copy = notes._image_ref(next(b for b in notes.blocks() if notes.kind(b) == "picture"))
    assert copy != first and len(seen) == 1
    names = list(menu_on(copy))
    assert names[:4] == ["Mark up…", "Start again from the original", "Open picture", "Go to its document"]
    menu_on(copy)["Start again from the original"].trigger()
    settle()
    assert len(seen) == 2 and seen[1][0] == "Mark up Picture 2026-10-08 1410.png"  # the original, not the copy
    m = Model(browse.conn)
    newest = notes._image_ref(next(b for b in notes.blocks() if notes.kind(b) == "picture"))
    assert newest not in (first, copy) and captures.marked_from(browse.ctx.data_root, m, newest) == first
    assert m.documents[newest].name == "Picture 2026-10-08 1410 (marked up) (2).png"
    assert f"(document:{newest})\n  - The nameplate" in notes_page.get(browse.conn, "T000012")


def test_cancel_leaves_the_page_as_it_was(browse):
    browse.go_task("T000012")
    notes = browse.task_pane.notes
    first = pasted(browse)
    page = notes_page.get(browse.conn, "T000012")
    count = len(Model(browse.conn).captures)
    browse.run_dialog = lambda dialog: False
    QTest.mouseDClick(notes.viewport(), Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, picture_point(notes, first))
    settle()
    assert notes_page.get(browse.conn, "T000012") == page and len(Model(browse.conn).captures) == count


def test_a_work_window_s_picture_is_marked_up_in_its_own_page(browse):
    win = work_window.open_work_window(browse, "T000012")
    win.workspace.mode = "page"  # its own page to write in, not its All notes
    win.workspace.render()
    settle()
    pane = win.workspace.pane
    assert pane.task_id == "T000012" and pane is not browse.task_pane
    first = pasted(browse, pane)
    seen: list[tuple[str, object]] = []
    browse.run_dialog = marking(seen)
    notes = pane.notes
    QTest.mouseDClick(notes.viewport(), Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, picture_point(notes, first))
    settle()
    assert len(seen) == 1 and seen[0][1] is notes.window()
    copy = notes._image_ref(next(b for b in notes.blocks() if notes.kind(b) == "picture"))
    assert copy != first and f"(document:{copy})\n  - The nameplate" in notes_page.get(browse.conn, "T000012")
    assert notes.picture_asked is None


def test_set_picture_ref_keeps_the_line_s_description_and_is_one_undo(qapp, tmp_path):
    from docrepo.ui.notes_edit import NotesEdit

    one, two = tmp_path / "one.png", tmp_path / "two.png"
    picture(w=300, h=120).save(str(one))
    picture(w=100, h=50).save(str(two))
    n = NotesEdit()
    n.picture_path = lambda d: {"D000031": one, "D000040": two}.get(d)
    n.set_page("\n".join(["Intro", "- ![Picture 1.png](document:D000031)", "  - The nameplate", "After"]))
    assert n.set_picture_ref("D000031", "D000040", "Picture 1 (marked up).png")
    assert "- ![Picture 1 (marked up).png](document:D000040)\n  - The nameplate" in n.page()
    pic = next(b for b in n.blocks() if n.kind(b) == "picture")
    assert pic.begin().fragment().charFormat().toImageFormat().width() == 100  # the copy's own size
    n.undo()
    assert "- ![Picture 1.png](document:D000031)\n  - The nameplate" in n.page()
    assert not n.set_picture_ref("D000099", "D000040")


# ---- in the capture window's text (the plan's step 5) ----
PICTURE = "Picture 2026-10-08 1410.png"
COPY = "Picture 2026-10-08 1410 (marked up).png"
ORIGINAL = "Picture 2026-10-08 1410 (original).png"


def capture_window(ctx) -> CaptureWindow:
    cw = CaptureWindow(ctx)
    cw.resize(900, 700)
    cw.show_capture()
    return cw


def close_capture(cw: CaptureWindow) -> None:
    QApplication.processEvents()
    cw._items_timer.stop()
    cw._draft_timer.stop()
    if cw.pin_window is not None:
        cw.pin_window.hide()
        cw.pin_window.deleteLater()
    cw.hide()
    cw.deleteLater()


@pytest.fixture
def capture(qapp, sample_root):
    conn, root_, fs = sample_root
    cw = capture_window(AppContext(conn, root_, fs, SETTINGS, now=lambda: AT))
    yield cw
    close_capture(cw)


def paste_in(edit, img: QImage) -> None:
    md = QMimeData()
    md.setImageData(img)
    edit.insertFromMimeData(md)


def text_lines(cw: CaptureWindow) -> list[str]:
    return cw.content.value()[0].split("\n")


def on_picture(edit, name: str) -> QPoint:
    """A point on the text's picture ``name``, in its box's viewport."""
    at_ = picture_marks.picture_char(edit, name)
    assert at_ is not None
    c = QTextCursor(edit.document())
    c.setPosition(at_)
    r = edit.cursorRect(c)
    return QPoint(r.left() + 30, r.center().y())


def colour_drawn(edit, name: str) -> QColor:
    found = edit.document().resource(IMAGE, QUrl(markup.placed_url("picture", name)))
    assert isinstance(found, QImage) and not found.isNull()
    return found.pixelColor(150, 5)  # away from the arrow marking() draws


def test_a_picture_in_the_capture_window_s_text_is_marked_up_in_its_place(capture, sample_root):
    conn, root, _fs = sample_root
    cw = capture
    cw.set_task("T000012")
    cw.content.setPlainText("Rigging plan for P-204A")
    QTest.keyClick(cw.content, Qt.Key.Key_End, Qt.KeyboardModifier.ControlModifier)
    paste_in(cw.content, picture("#3b78c4", 1200, 300))
    cw.content.textCursor().insertText("Tom to sign it off")
    seen: list[tuple[str, object]] = []
    cw.run_dialog = marking(seen)
    QTest.mouseDClick(cw.content.viewport(), Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, on_picture(cw.content, PICTURE))
    settle()
    assert seen == [(f"Mark up {PICTURE}", cw)]
    # The copy in the picture's place; the original a row of the file list, saying what it is.
    assert text_lines(cw) == ["Rigging plan for P-204A", markup.placed_line("picture", COPY), "Tom to sign it off"]
    assert cw.marked == {COPY: PICTURE} and set(cw.in_text) == {PICTURE, COPY}
    assert [e.row.name for e in cw.files] == [ORIGINAL] and cw.files[0].note.text().endswith(ORIGINAL_NOTE)
    assert colour_drawn(cw.content, COPY) == QColor("#3b78c4")
    rows = cw.draft().files
    assert [r.name for r in rows] == [ORIGINAL, COPY] and rows[1].marked_from is rows[0]
    # One step of the text's Undo: the picture back, the original's row gone; Redo brings both back, the same row.
    row = cw.files[0].row
    cw.content.document().undo()
    settle()
    assert text_lines(cw)[1] == markup.placed_line("picture", PICTURE) and cw.files == []
    assert [r.name for r in cw.draft().files] == [PICTURE]
    cw.content.document().redo()
    settle()
    assert text_lines(cw)[1] == markup.placed_line("picture", COPY) and [e.row for e in cw.files] == [row]
    # Save: the copy where the picture was, the original a file of the capture, capture.md naming one from the other.
    cw.save()
    m = Model(conn)
    c = max(m.captures.values(), key=lambda x: x.id)
    names = {m.documents[d].name: d for d in c.document_ids}
    assert set(names) == {COPY, ORIGINAL}
    md = captures.capture_md_path(root, c).read_text(encoding="utf-8")
    assert f"Rigging plan for P-204A\n![{COPY}](document:{names[COPY]})\nTom to sign it off" in md
    assert f'marked_from: {{"{names[COPY]}":"{names[ORIGINAL]}"}}' in md
    assert captures.marked_from(root, m, names[COPY]) == names[ORIGINAL] and captures.marked_from(root, m, names[ORIGINAL]) is None
    folder = captures.capture_folder(root, c.id, c.saved) / "attachments"
    assert (folder / COPY).read_bytes()[:4] == (folder / ORIGINAL).read_bytes()[:4] == b"\x89PNG"
    assert QImage(str(folder / ORIGINAL)).pixelColor(20, 20) == QColor("#3b78c4")  # the original, without the arrow
    # On the task's page: the copy in the picture's place, the original after the words, as a pasted picture's row is.
    page = notes_page.get(conn, "T000012").split("\n")
    i = page.index("Rigging plan for P-204A")
    assert page[i:i + 4] == ["Rigging plan for P-204A", notes_page.item_line("picture", COPY, names[COPY]), "  - ", "Tom to sign it off"]
    assert page.index(notes_page.item_line("picture", ORIGINAL, names[ORIGINAL])) > i + 3


def test_marked_again_started_again_cancelled_and_the_original_taken_off(capture):
    cw = capture
    cw.set_task("T000012")
    paste_in(cw.content, picture("#2e9483", 600, 200))
    seen: list[tuple[str, object]] = []
    cw.run_dialog = marking(seen)
    cw.mark_up_picture(cw.content, PICTURE)
    # Cancel changes nothing.
    cw.run_dialog = lambda dialog: False
    QTest.mouseDClick(cw.content.viewport(), Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, on_picture(cw.content, COPY))
    assert text_lines(cw)[0] == markup.placed_line("picture", COPY) and set(cw.in_text) == {PICTURE, COPY}
    # Marked again: from the copy, a copy numbered, still from the first picture, with one original's row.
    cw.run_dialog = marking(seen)
    QTest.mouseDClick(cw.content.viewport(), Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, on_picture(cw.content, COPY))
    again = "Picture 2026-10-08 1410 (marked up) (2).png"
    assert seen[-1][0] == f"Mark up {COPY}" and text_lines(cw)[0] == markup.placed_line("picture", again)
    assert cw.marked[again] == PICTURE and [e.row.name for e in cw.files] == [ORIGINAL]
    # The picture's menu: Mark up… first, then Start again from the original, which opens the first picture.
    menu = cw.content.createStandardContextMenu(on_picture(cw.content, again))
    names = [a.text().partition("\t")[0] for a in menu.actions()]
    assert names[:2] == ["Mark up…", "Start again from the original"]
    menu.actions()[1].trigger()
    assert seen[-1][0] == f"Mark up {PICTURE}" and text_lines(cw)[0] == markup.placed_line("picture", "Picture 2026-10-08 1410 (marked up) (3).png")
    # A picture that isn't a copy has no Start again; the original's row taken off by hand stays off.
    paste_in(cw.content, picture("#c43b3b", 300, 100))
    menu = cw.content.createStandardContextMenu(on_picture(cw.content, "Picture 2026-10-08 1410 (2).png"))
    assert [a.text().partition("\t")[0] for a in menu.actions()][:2] != ["Mark up…", "Start again from the original"]
    cw._remove_file(cw.files[0])
    cw.content.textCursor().insertText("More words")
    assert cw.files == [] and cw.marked == {}


def test_the_pinned_window_s_double_click_marks_up_the_text_s_picture(capture):
    cw = capture
    cw.set_task("T000012")
    paste_in(cw.content, picture("#3b78c4", 800, 200))
    cw.pin()
    settle()
    seen: list[tuple[str, object]] = []
    cw.run_dialog = marking(seen)
    box = cw.pin_window.text
    QTest.mouseDClick(box.viewport(), Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, on_picture(box, PICTURE))
    settle()
    assert seen == [(f"Mark up {PICTURE}", cw.pin_window)]
    assert text_lines(cw)[0] == markup.placed_line("picture", COPY) and [e.row.name for e in cw.files] == [ORIGINAL]


def test_four_capture_windows_each_mark_up_their_own_picture(capture):
    ctx = capture.ctx
    others = [capture_window(ctx) for _ in range(3)]
    windows = [capture, *others]
    colours = ["#3b78c4", "#c43b3b", "#2e9483", "#7a5cc4"]
    try:
        for cw, colour in zip(windows, colours):
            paste_in(cw.content, picture(colour, 400, 100))
        assert all(list(cw.in_text) == [PICTURE] for cw in windows)  # the same minute's name, in each window
        seen: list[tuple[str, object]] = []
        windows[1].run_dialog = marking(seen)
        QTest.mouseDClick(windows[1].content.viewport(), Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier,
                          on_picture(windows[1].content, PICTURE))
        assert seen == [(f"Mark up {PICTURE}", windows[1])]
        assert colour_drawn(windows[1].content, COPY) == QColor("#c43b3b")
        for cw, colour in zip(windows, colours):
            if cw is windows[1]:
                continue
            assert list(cw.in_text) == [PICTURE] and cw.marked == {} and cw.files == []
            assert text_lines(cw)[0] == markup.placed_line("picture", PICTURE) and colour_drawn(cw.content, PICTURE) == QColor(colour)
    finally:
        for cw in others:
            close_capture(cw)


def test_a_draft_keeps_the_copy_in_the_text_and_the_original_s_row(capture, sample_root):
    _conn, root, _fs = sample_root
    cw = capture
    cw.set_task("T000012")
    paste_in(cw.content, picture("#3b78c4", 400, 100))
    cw.run_dialog = marking([])
    cw.mark_up_picture(cw.content, PICTURE)
    assert cw.keep_draft()
    draft_id = cw.draft_id
    cw.hide()
    again = capture_window(cw.ctx)
    try:
        again.open_draft(draft_id)
        assert text_lines(again)[0] == markup.placed_line("picture", COPY) and [e.row.name for e in again.files] == [ORIGINAL]
        assert sorted(r.name for r in again.draft().files) == sorted([ORIGINAL, COPY])
    finally:
        close_capture(again)
