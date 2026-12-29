"""Notes linked to files (release 5.324; the design workspace's ``docs/mods/email-notes-2026-12-28-plan.md``, decisions 1598
to 1603), driven offscreen: the list ``[[`` opens in the capture window, its pinned window and on a notes page, the pick
and its naming, Ctrl+K, Ctrl+click, what's pasted, drafts, the margin's mark, and Notes about this file on a file's page.
Made-up sample data; nothing is opened (stand-ins take what would be handed over) and the clipboard isn't touched."""
from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from datetime import datetime  # noqa: E402
from pathlib import Path  # noqa: E402

import pytest  # noqa: E402
from PySide6.QtCore import QEvent, QMimeData, QPoint, QPointF, Qt, QUrl  # noqa: E402
from PySide6.QtGui import QKeyEvent, QMouseEvent, QTextCursor  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from docrepo import drafts, file_notes, markup, opener  # noqa: E402
from docrepo.config import Settings  # noqa: E402
from docrepo.model import Model  # noqa: E402
from docrepo.save import CaptureDraft, FileRow, save_capture  # noqa: E402
from docrepo.ui import link_box, text_links  # noqa: E402
from docrepo.ui.browse_window import BrowseWindow  # noqa: E402
from docrepo.ui.capture_window import CaptureWindow  # noqa: E402
from docrepo.ui.context import AppContext  # noqa: E402

NOW = datetime(2026, 10, 9, 14, 10)
RIGGING, INSTALLATION = "T000012", "T000008"
SETTINGS = Settings(me="P001")


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def ctx(qapp, sample_root):
    conn, root, fs = sample_root
    return AppContext(conn, root, fs, SETTINGS, notify=lambda t, m: None, now=lambda: NOW)


@pytest.fixture
def study(ctx, tmp_path) -> str:
    """A file on Rigging plan, described."""
    src = tmp_path / "Lift study.txt"
    src.write_text(f"Made up: {src.name}", encoding="utf-8")
    r = save_capture(ctx.conn, ctx.data_root, ctx.fs, SETTINGS,
                     CaptureDraft(content="", task=RIGGING, files=[FileRow("Lift study.txt", str(src), "The lift study", save_a_copy=True)]), NOW)
    return Model(ctx.conn).captures[r.capture_id].document_ids[0]


@pytest.fixture
def window(ctx, study):
    w = CaptureWindow(ctx)
    w.show_capture()
    w.activateWindow()
    w.content.setFocus()
    QApplication.processEvents()
    yield w
    QApplication.processEvents()
    w._items_timer.stop()
    w.hide()
    w.deleteLater()


@pytest.fixture
def browse(ctx, study):
    capture = CaptureWindow(ctx)
    w = BrowseWindow(ctx, capture)
    w.confirm = lambda title, text: True
    w.show_browse()
    w.resize(1440, 900)
    w.go_task(RIGGING)
    w.activateWindow()
    w.task_pane.notes.setFocus()
    settle()
    yield w
    w.task_cards.hide()
    capture.deleteLater()
    w.deleteLater()


@pytest.fixture
def opened(monkeypatch):
    handed: list[str] = []
    monkeypatch.setattr(opener, "start_link", lambda address, starter=None: handed.append(address))
    monkeypatch.setattr(opener, "start", lambda path, starter=None, exists=None: handed.append(Path(path).name))
    monkeypatch.setattr(text_links, "run_off_thread", lambda work: work())
    return handed


def settle() -> None:
    for _ in range(5):
        QApplication.processEvents()


def press(e, key, text: str = "", mods=Qt.KeyboardModifier.NoModifier) -> None:
    ev = QKeyEvent(QEvent.Type.ShortcutOverride, key, mods, text)
    ev.ignore()
    QApplication.sendEvent(e, ev)
    QApplication.sendEvent(e, QKeyEvent(QEvent.Type.KeyPress, key, mods, text))


def type_(e, words: str) -> None:
    QTest.keyClicks(e, words)


def ctrl_click(e, pos: int) -> None:
    c = QTextCursor(e.document())
    c.setPosition(pos)
    at = QPointF(e.cursorRect(c).center())
    for kind in (QEvent.Type.MouseButtonPress, QEvent.Type.MouseButtonRelease):
        QApplication.sendEvent(e.viewport(), QMouseEvent(kind, at, QPointF(e.viewport().mapToGlobal(at.toPoint())), Qt.MouseButton.LeftButton,
                                                         Qt.MouseButton.LeftButton, Qt.KeyboardModifier.ControlModifier))


def link(target: str, words: str) -> str:
    return f'<a href="{target}">{words}</a>'


def add_file(w, tmp_path, name: str = "Bay layout.txt", words: str = "The bay layout"):
    src = tmp_path / name
    src.write_text(f"Made up: {src.name}", encoding="utf-8")
    w.add_paths([str(src)])
    e = next(e for e in w.files if e.row.name == name)
    e.desc.setText(words)
    return e


# ---- the list and the pick, in the capture window (1598 and 1599) ----
def test_a_pick_words_the_link_and_typing_replaces_them(window, study):
    box = window.content
    window.set_task(RIGGING)
    box.setFocus()
    type_(box, "See [[lift")
    assert box.file_links.showing() and not window.ref_popup.isVisible()
    press(box, Qt.Key.Key_Return, "\r")
    assert not box.file_links.showing() and box.toPlainText() == "See The lift study"
    assert box.textCursor().selectedText() == "The lift study"
    assert box.value()[0] == f"See {link(f'document:{study}', 'The lift study')}"
    type_(box, "the crane loads")
    assert box.value()[0] == f"See {link(f'document:{study}', 'the crane loads')}"
    press(box, Qt.Key.Key_Tab, "\t")
    type_(box, " first")
    assert box.value()[0] == f"See {link(f'document:{study}', 'the crane loads')} first"


def test_esc_leaves_the_brackets_and_nothing_matching_never_blocks(window):
    box = window.content
    type_(box, "a [[lift")
    press(box, Qt.Key.Key_Escape)
    assert not box.file_links.showing() and window.isVisible()
    type_(box, " s")
    assert not box.file_links.showing() and box.toPlainText() == "a [[lift s"
    press(box, Qt.Key.Key_Return, "\r")
    type_(box, "[[zzzz")
    assert not box.file_links.showing()
    press(box, Qt.Key.Key_Return, "\r")
    type_(box, "on")
    assert box.toPlainText() == "a [[lift s\n[[zzzz\non"


def test_a_files_name_is_no_operator_and_undo_takes_the_link_back(window, tmp_path):
    add_file(window, tmp_path, "Draft.txt", "For @Tom Becker **urgent")
    box = window.content
    box.setFocus()
    type_(box, "[[draft")
    press(box, Qt.Key.Key_Return, "\r")
    assert "@" not in box.toPlainText() and "**" not in box.toPlainText()
    box.undo()
    assert box.toPlainText() == "[[draft" and markup.file_links(box.value()[0]) == []


# ---- a file not saved yet: Save, drafts, taken off ----
def test_a_new_files_link_gets_its_document_at_save(window, ctx, tmp_path):
    entry = add_file(window, tmp_path)
    box = window.content
    box.setFocus()
    window.set_task(RIGGING)
    box.setFocus()
    type_(box, "- [[bay")
    press(box, Qt.Key.Key_Return, "\r")
    assert entry.row.link_key and markup.held_link(entry.row.link_key) in box.value()[0]
    window.save()
    m = Model(ctx.conn)
    doc = next(d.id for d in m.documents.values() if d.name == "Bay layout.txt")
    pages = [p for p in m.pages.values() if f"document:{doc}" in p]
    assert pages and "capfile" not in "".join(m.pages.values())


def test_a_draft_keeps_the_link_and_its_file(window, tmp_path):
    add_file(window, tmp_path)
    box = window.content
    box.setFocus()
    type_(box, "[[bay")
    press(box, Qt.Key.Key_Return, "\r")
    kept = box.value()[0]
    window.hide()
    window.show_capture()
    assert window.content.toPlainText() == ""
    (draft,) = drafts.listed(window.ctx.data_root, but=window.draft_id)
    window.open_draft(draft.id)
    assert window.content.value()[0] == kept
    assert window.content.file_facts(markup.file_links(kept)[0]).name == "Bay layout.txt"


def test_a_file_taken_off_leaves_plain_words(window, ctx, tmp_path):
    entry = add_file(window, tmp_path)
    box = window.content
    box.setFocus()
    type_(box, "[[bay")
    press(box, Qt.Key.Key_Return, "\r")
    press(box, Qt.Key.Key_End)
    window._remove_file(entry)
    c = box.textCursor()
    c.setPosition(3)
    assert c.charFormat().foreground().style() == Qt.BrushStyle.NoBrush and box.toPlainText() == "The bay layout"


def test_the_pinned_window_has_the_list(window, study):
    window.toggle_pin()
    text = window.pin_window.text
    text.setFocus()
    settle()
    type_(text, "[[lift")
    assert text.file_links.showing() and text.file_links.popup.isWindow()
    press(text, Qt.Key.Key_Return, "\r")
    assert f"document:{study}" in text.value()[0]


# ---- on a notes page ----
def test_a_link_in_a_heading_is_kept_and_covers_its_section(browse, study):
    notes = browse.task_pane.notes
    notes.set_page("# Loads\nCrane is 80 t\n- bay 4\n# Next\nother")
    c = notes.textCursor()
    c.setPosition(len("Loads"))
    notes.setTextCursor(c)
    type_(notes, " in [[lift")
    assert notes.file_links.showing()
    press(notes, Qt.Key.Key_Return, "\r")
    type_(notes, "the study")
    press(notes, Qt.Key.Key_Escape)
    assert notes.page().split("\n")[0] == f'# Loads in {link(f"document:{study}", "the study")}'
    notes.file_marks.refresh()
    (first, last, target, _name), = notes.file_marks.spans
    assert (first.block().text(), last.block().text(), target) == ("Loads in the study", "bay 4", f"document:{study}")
    top, bottom, name = notes.file_marks.bars()[0]
    assert name == "Lift study.txt"
    assert notes.file_marks.tip_at(QPoint(int(notes.file_marks.x), int((top + bottom) / 2))) == "Notes about Lift study.txt"
    assert notes.file_marks.tip_at(QPoint(300, int(top) + 2)) == ""


def test_no_mark_without_a_link(browse):
    notes = browse.task_pane.notes
    notes.set_page("# Loads\n[[lift\n<a href=\"nothing\">x</a>")
    notes.file_marks.refresh()
    assert notes.file_marks.spans == []


def test_ctrl_k_changes_the_words_and_can_take_the_link_off(browse, study, monkeypatch):
    notes = browse.task_pane.notes
    notes.set_page(f"See {link(f'document:{study}', 'Study')} now")
    answers = ["Lift study, rev B", ""]
    monkeypatch.setattr(link_box, "ask_file", lambda parent, words, name: answers.pop(0))
    c = notes.textCursor()
    c.setPosition(6)
    notes.setTextCursor(c)
    notes.edit_link()
    assert notes.page() == f"See {link(f'document:{study}', 'Lift study, rev B')} now"
    c = notes.textCursor()
    c.setPosition(6)
    notes.setTextCursor(c)
    notes.edit_link()
    assert notes.page() == "See Lift study, rev B now"


def test_ctrl_click_opens_the_file_and_a_discarded_one_is_words(browse, study, opened):
    notes = browse.task_pane.notes
    notes.set_page(f"See {link(f'document:{study}', 'Study')} now")
    settle()
    ctrl_click(notes, 6)
    assert len(opened) == 1 and opened[0].endswith("Lift study.txt")
    kept = notes.page()
    browse.ctx.conn.execute("UPDATE captures SET discarded = ? WHERE id = (SELECT from_capture FROM saved_copies WHERE document = ?)",
                            (NOW.isoformat(), study))
    browse.ctx.conn.commit()
    browse.refresh()
    said: list[str] = []
    browse.say = lambda text, **kw: said.append(text)
    notes.set_page(kept)
    assert notes.page() == kept  # the link stays in the notes, drawn as words
    c = notes.textCursor()
    c.setPosition(6)
    assert c.charFormat().foreground().style() == Qt.BrushStyle.NoBrush
    ctrl_click(notes, 6)
    assert len(opened) == 1 and said and "discarded" in said[-1]


def test_pasted_html_cannot_bring_a_file_link(browse, study):
    notes = browse.task_pane.notes
    notes.set_page("start ")
    mime = QMimeData()
    mime.setHtml(f'<p>x <a href="document:{study}">one</a> <a href="openfile:{study}">two</a></p>')
    c = notes.textCursor()
    c.movePosition(QTextCursor.MoveOperation.End)
    notes.setTextCursor(c)
    notes.insertFromMimeData(mime)
    assert markup.file_links(notes.page()) == [] and "one" in notes.toPlainText() and "two" in notes.toPlainText()


# ---- Notes about this file (1601) ----
def test_the_files_page_lists_its_notes_and_opens_their_place(browse, ctx, study):
    save_capture(ctx.conn, ctx.data_root, ctx.fs, SETTINGS,
                 CaptureDraft(content=f"- {link(f'document:{study}', 'Study')}: 80 t\n  - bay 4\n- other", formatted=True, task=INSTALLATION), NOW)
    browse.refresh()
    html = browse.pages().document_page(study)
    about = html[html.index("Notes about this file"):]
    assert f"noteat:{INSTALLATION}:{study}:0" in about and "bay 4" in about and "other" not in about
    browse.on_link(QUrl(f"noteat:{INSTALLATION}:{study}:0"))
    settle()
    assert browse.task_pane.notes.page_task == INSTALLATION
    assert browse.task_pane.notes.textCursor().block().text().startswith("Study: 80 t")
    assert file_notes.notes_about(browse.model(), study)


# ---- the review of 5.324 ----
def at_line(e, line: int, col: int) -> None:
    c = e.textCursor()
    c.setPosition(e.document().findBlockByNumber(line).position() + col)
    e.setTextCursor(c)
    settle()


def pick(e, typed: str = "[[lift") -> None:
    type_(e, typed)
    assert e.file_links.showing()
    press(e, Qt.Key.Key_Return, "\r")


@pytest.mark.parametrize("gone", ["backspace", "delete", "cut", "save", "close", "clear", "set", "undo"])
def test_a_naming_ends_with_its_words(window, study, monkeypatch, gone):
    box = window.content
    window.set_task(RIGGING)
    box.setFocus()
    pick(box)
    if gone == "backspace":
        press(box, Qt.Key.Key_Backspace, "\b")
    elif gone == "delete":
        press(box, Qt.Key.Key_Delete)
    elif gone == "cut":  # as Cut does it, the clipboard not touched
        box.textCursor().removeSelectedText()
    elif gone == "save":
        window.save()
    elif gone == "close":
        window.hide()
    elif gone == "clear":
        window.clear()
    elif gone == "set":
        box.set_value("", True)
    else:
        box.undo()
    window.show_capture()
    box.setFocus()
    settle()
    type_(box, "plain words")
    assert "plain words" in box.toPlainText() and markup.file_links(box.value()[0]) == []


def test_a_naming_ends_when_another_page_is_shown(browse, study):
    notes = browse.task_pane.notes
    notes.set_page("")
    settle()
    pick(notes)
    notes.set_page(link(f"document:{study}", "The lift study"))  # a link at the same place, on another page
    at_line(notes, 0, 0)
    type_(notes, "On ")
    assert notes.page() == f"On {link(f'document:{study}', 'The lift study')}"


def test_only_typing_opens_the_list(browse, study):
    notes = browse.task_pane.notes
    notes.set_page("one [[\ntwo [[\nthree")
    settle()
    at_line(notes, 0, 6)
    assert not notes.file_links.showing()
    press(notes, Qt.Key.Key_Down)
    settle()
    assert notes.textCursor().blockNumber() == 1 and not notes.file_links.showing()
    press(notes, Qt.Key.Key_Return, "\r")
    settle()
    assert markup.file_links(notes.page()) == [] and notes.document().blockCount() == 4
    at_line(notes, 0, 6)
    type_(notes, "l")
    assert notes.file_links.showing()
    press(notes, Qt.Key.Key_Left)  # it narrows with the caret, and goes when the caret leaves the brackets
    assert notes.file_links.showing()
    at_line(notes, 1, 6)
    assert not notes.file_links.showing()
    at_line(notes, 0, 7)
    assert not notes.file_links.showing()
    press(notes, Qt.Key.Key_Backspace, "\b")
    assert notes.file_links.showing()


def test_brackets_refused_with_esc_stay_refused_while_they_stand(window, study):
    box = window.content
    window.set_task(RIGGING)
    box.setFocus()
    type_(box, "x [[")
    assert box.file_links.showing()
    press(box, Qt.Key.Key_Escape)
    press(box, Qt.Key.Key_Return, "\r")
    press(box, Qt.Key.Key_Backspace, "\b")
    settle()
    assert not box.file_links.showing()
    at_line(box, 0, 0)
    type_(box, "so ")  # words before them move them
    at_line(box, 0, 7)
    type_(box, "lift")
    assert not box.file_links.showing()
    press(box, Qt.Key.Key_Return, "\r")
    assert box.toPlainText() == "so x [[lift\n"
    type_(box, "[[lift")  # others are asked about
    assert box.file_links.showing()
    press(box, Qt.Key.Key_Escape)
    for _ in range(6):
        press(box, Qt.Key.Key_Backspace, "\b")
    type_(box, "[[lift")  # and those typed again
    assert box.file_links.showing()


def test_a_link_to_a_file_not_saved_yet_isnt_opened(window, tmp_path, opened):
    add_file(window, tmp_path)
    box = window.content
    box.setFocus()
    pick(box, "[[bay")
    press(box, Qt.Key.Key_End)
    said: list[str] = []
    window._say_paste = said.append
    ctrl_click(box, 3)
    assert opened == [] and said == ["Bay layout.txt opens once the capture is saved."]


def test_clears_undo_draws_the_link_again(window, tmp_path):
    add_file(window, tmp_path)
    box = window.content
    box.setFocus()
    pick(box, "see [[bay")
    press(box, Qt.Key.Key_End)
    kept = box.value()[0]
    window.clear()
    window._undo_clear()
    c = box.textCursor()
    c.setPosition(7)
    assert box.value()[0] == kept and c.charFormat().foreground().style() != Qt.BrushStyle.NoBrush


def test_a_pick_is_the_row_shown_though_the_files_changed(window, ctx, tmp_path):
    first = add_file(window, tmp_path, "Bay one.txt", "Bay one")
    second = add_file(window, tmp_path, "Bay two.txt", "Bay two")
    box = window.content
    box.setFocus()
    type_(box, "[[bay")
    linker = box.file_links
    row = next(x for x in linker._rows.values() if x.name == "Bay two.txt")
    window.files.remove(first)  # as removing its row does, the list not drawn again yet
    from docrepo.items import Option

    linker.pick(Option(row.target, row.name, ""))
    assert second.row.link_key and markup.file_links(box.value()[0]) == [markup.held_link(second.row.link_key)]
    assert box.toPlainText() == "Bay two"


def test_a_heading_picked_from_the_list_isnt_all_a_link(browse, study):
    from docrepo.items import Option

    notes = browse.task_pane.notes
    notes.set_page(f"# {link(f'document:{study}', 'the study')} Lo\nx")
    settle()
    at_line(notes, 0, 3)
    notes._heading_block = 0
    notes.place_stock = lambda block, option: False
    notes._pick_heading(Option("Loads", "Loads", ""))
    assert notes.page() == "# Loads\nx"


def test_a_note_in_a_table_opens_on_its_own_line(browse, ctx, study):
    from docrepo import edits

    x = link(f"document:{study}", "Study")
    edits.save_page(ctx.conn, ctx.data_root, ctx.fs, INSTALLATION, f"| a | b |\n| --- | --- |\n| {x} one | {x} two |\n| c | {x} three |\n{x} after", NOW)
    browse.refresh()
    places = []
    for note in file_notes.by_document(browse.model())[study]:
        browse.on_link(QUrl(f"noteat:{INSTALLATION}:{study}:{note.nth}"))
        settle()
        places.append(browse.task_pane.notes.textCursor().block().text())
    assert places == ["Study one", "Study three", "Study after"]


def test_a_linked_bullet_made_a_task_with_ctrl_t(browse, ctx, study):
    notes = browse.task_pane.notes
    x = link(f"document:{study}", "the study")
    notes.set_page(f"- Check {x} now\n- other")
    settle()
    at_line(notes, 0, 3)
    press(notes, Qt.Key.Key_T, "\x14", Qt.KeyboardModifier.ControlModifier)
    notes.file_marks.refresh()
    assert len(notes.file_marks.spans) == 1  # still about the file while it waits
    before = set(browse.model().tasks)
    at_line(notes, 1, 2)
    notes.save_now()
    settle()
    m = Model(ctx.conn)
    (made,) = set(m.tasks) - before
    assert m.tasks[made].title == "Check the study now" and f"Check {x} now" in m.pages[made]
    assert notes.page().split("\n")[0] == f"[Check the study now](task:{made})" and not text_links.file_runs(notes.document().begin())
