"""Links shown as their words (release 5.257, the design workspace's ``docs/mods/notes-tasks-plan.md``, release I, decision
1112): drawn in the link colour, a path's with its kind's icon; Ctrl+K on selected words or a link, and the command
palette everywhere else; Ctrl+click through the opener; pasted links kept, Safe Links unwrapped. Made-up addresses and
paths only; nothing is opened: stand-ins take what would be handed over."""
from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from datetime import datetime  # noqa: E402
from urllib.parse import quote  # noqa: E402

import pytest  # noqa: E402
from PySide6.QtCore import QEvent, QMimeData, QObject, QPointF, Qt, QUrl  # noqa: E402
from PySide6.QtGui import QKeyEvent, QMouseEvent, QShortcut, QTextCursor  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from docrepo import capacity, db, opener, prompts  # noqa: E402
from docrepo.config import Settings  # noqa: E402
from docrepo.sample import load_sample  # noqa: E402
from docrepo.ui import link_box, text_links  # noqa: E402
from docrepo.ui.capture_window import CaptureWindow  # noqa: E402
from docrepo.ui.context import AppContext  # noqa: E402
from docrepo.ui.notes_edit import NotesEdit  # noqa: E402
from docrepo.ui.rich_edit import RichEdit  # noqa: E402

NOW = datetime(2026, 10, 8, 14, 10)
SPEC = "https://pumps.example.com/p-200/spec-rev-c"
PLAN = "C:\\Docs\\Coating trial plan.xlsx"
LINE = (f'Seal plan on page 4 of the vendor\'s <a href="{SPEC}">Pump spec</a>; trial plan: '
        f'<a href="{PLAN}">Coating trial plan.xlsx</a>')


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def edit(qapp):
    e = RichEdit()
    e.resize(700, 200)
    e.show()
    yield e
    e.deleteLater()


@pytest.fixture
def window(qapp, data_root, fs):
    conn = db.connect(fs, data_root)
    load_sample(conn)
    settings = Settings(me="P001")
    capacity.rebuild_all(conn, NOW.date(), settings)
    prompts.write_defaults(fs, data_root)
    ctx = AppContext(conn, data_root, fs, settings, notify=lambda t, m: None, now=lambda: NOW)
    w = CaptureWindow(ctx)
    w.show_capture()
    yield w
    QApplication.processEvents()
    w._items_timer.stop()
    w.hide()


@pytest.fixture
def answers(monkeypatch):
    """The link box, answered as a list says: an address typed and OK, "remove" for Remove link, None for Cancel."""
    given: list = []
    seen: list[tuple[str, str]] = []

    def run(box: link_box.LinkBox) -> bool:
        seen.append((box.on.text(), box.box.text()))
        answer = given.pop(0)
        if answer is None:
            return False
        if answer == "remove":
            box._remove()
            return True
        box.box.setText(answer)
        box.save()
        return box.result() == box.DialogCode.Accepted

    monkeypatch.setattr(link_box, "run", run)
    return given, seen


@pytest.fixture
def opened(monkeypatch):
    """Stand-ins for the opener: what would go to the browser and to Windows' open, the work done at once."""
    handed: dict[str, list[str]] = {"link": [], "file": []}
    monkeypatch.setattr(opener, "start_link", lambda address, starter=None: handed["link"].append(address))
    monkeypatch.setattr(opener, "start", lambda path, starter=None, exists=None: handed["file"].append(path))
    monkeypatch.setattr(text_links, "run_off_thread", lambda work: work())
    return handed


def _select(e, start: int, end: int) -> None:
    c = e.textCursor()
    c.setPosition(start)
    c.setPosition(end, QTextCursor.MoveMode.KeepAnchor)
    e.setTextCursor(c)


def _key_override(e, key=Qt.Key.Key_K, mods=Qt.KeyboardModifier.ControlModifier) -> bool:
    """Whether the box takes a key before the window's shortcuts do."""
    ev = QKeyEvent(QEvent.Type.ShortcutOverride, key, mods)
    ev.ignore()
    QApplication.sendEvent(e, ev)
    return ev.isAccepted()


def _ctrl_k(e) -> None:
    assert _key_override(e)
    QApplication.sendEvent(e, QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_K, Qt.KeyboardModifier.ControlModifier))


def _ctrl_click(e, pos: int) -> None:
    c = QTextCursor(e.document())
    c.setPosition(pos)
    at = QPointF(e.cursorRect(c).center())
    for kind in (QEvent.Type.MouseButtonPress, QEvent.Type.MouseButtonRelease):
        QApplication.sendEvent(e.viewport(), QMouseEvent(kind, at, QPointF(e.viewport().mapToGlobal(at.toPoint())), Qt.MouseButton.LeftButton,
                                                         Qt.MouseButton.LeftButton, Qt.KeyboardModifier.ControlModifier))


def _at(e, words: str, into: int = 2) -> int:
    """A position inside ``words`` in the box's text."""
    return e.toPlainText().index(words) + into


# ---- drawn as their words ----
def test_a_link_and_a_file_link_are_drawn_as_their_words(edit):
    edit.set_value(LINE, True)
    assert edit.value() == (LINE, True) and not edit.document().isUndoAvailable()  # the icon isn't something to undo
    assert edit.toPlainText() == "Seal plan on page 4 of the vendor's Pump spec; trial plan: \ufffcCoating trial plan.xlsx"
    runs = text_links.runs(edit.document().begin())
    assert [(r[2], text_links.words_of(edit.document(), r[0], r[1])) for r in runs] == [(SPEC, "Pump spec"), (PLAN, "Coating trial plan.xlsx")]
    c = QTextCursor(edit.document())
    c.setPosition(_at(edit, "Pump spec"))
    fmt = c.charFormat()
    assert fmt.isAnchor() and fmt.anchorHref() == "openurl:" + quote(SPEC, safe="") and fmt.foreground().color().name() == "#4a54d1"
    c.setPosition(runs[1][0] + 1)  # the path's icon: its kind's, by its extension
    icon = c.charFormat()
    assert text_links.is_icon(icon) and icon.toImageFormat().name() == "linkicon:sheet" and text_links.target_of(icon) == PLAN
    image = edit.loadResource(2, QUrl("linkicon:sheet"))
    assert not image.isNull() and image.pixelColor(int(image.width() * 0.25), int(image.height() / 2)).alpha() > 0


def test_hovering_underlines_the_link_and_gives_its_address(edit):
    edit.set_value(LINE, True)
    c = QTextCursor(edit.document())
    c.setPosition(_at(edit, "Pump spec"))
    at = edit.cursorRect(c).center()
    QApplication.sendEvent(edit.viewport(), QMouseEvent(QEvent.Type.MouseMove, QPointF(at), QPointF(edit.viewport().mapToGlobal(at)),
                                                        Qt.MouseButton.NoButton, Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier))
    assert edit.viewport().toolTip() == f"Ctrl+click opens it in your browser: {SPEC}"
    marks = edit.extraSelections()
    assert [m.cursor.selectedText() for m in marks] == ["Pump spec"] and marks[0].format.fontUnderline()
    QApplication.sendEvent(edit, QEvent(QEvent.Type.Leave))
    assert edit.extraSelections() == [] and text_links.tip(PLAN) == f"Ctrl+click opens it: {PLAN}"


def test_typing_at_a_links_end_isnt_part_of_it(edit):
    edit.set_value(f'See <a href="{SPEC}">the spec</a>', True)
    c = edit.textCursor()
    c.movePosition(QTextCursor.MoveOperation.End)
    edit.setTextCursor(c)
    QApplication.sendEvent(edit, QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Period, Qt.KeyboardModifier.NoModifier, "."))
    c.setPosition(_at(edit, "the spec", 4))
    edit.setTextCursor(c)
    QApplication.sendEvent(edit, QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_X, Qt.KeyboardModifier.NoModifier, "x"))
    assert edit.value() == (f'See <a href="{SPEC}">the xspec</a>.', True)


# ---- Ctrl+K ----
def test_ctrl_k_makes_a_link_on_selected_words(edit, answers):
    given, seen = answers
    edit.set_value("Mike sends the lift plan to the crane firm by Friday.", False)
    _select(edit, _at(edit, "the lift plan", 0), _at(edit, "the lift plan", len("the lift plan ")))  # its space left out
    given.append("cranes.example.com/lift-plan")  # as a browser's address bar takes it (decision 546)
    _ctrl_k(edit)
    assert seen == [("On “the lift plan”", "")]
    assert edit.value() == ('Mike sends <a href="http://cranes.example.com/lift-plan">the lift plan</a> to the crane firm by Friday.', True)
    edit.undo()  # one Ctrl+Z takes it back
    assert edit.value() == ("Mike sends the lift plan to the crane firm by Friday.", False)


def test_ctrl_k_on_a_link_changes_or_removes_it(edit, answers):
    given, seen = answers
    edit.set_value(LINE, True)
    c = edit.textCursor()
    c.setPosition(_at(edit, "Pump spec"))
    edit.setTextCursor(c)
    given.append(PLAN.replace("Coating trial plan.xlsx", "Pump spec.pdf"))
    _ctrl_k(edit)
    assert seen[-1] == ("On “Pump spec”", SPEC)
    assert edit.value()[0].startswith('Seal plan on page 4 of the vendor\'s <a href="C:\\Docs\\Pump spec.pdf">Pump spec</a>;')
    assert edit.toPlainText().count("\ufffc") == 2  # a path's now: its icon too
    c.setPosition(_at(edit, "Coating trial", 3))
    edit.setTextCursor(c)
    given.append("remove")
    _ctrl_k(edit)
    assert edit.value()[0].endswith("; trial plan: Coating trial plan.xlsx") and edit.toPlainText().count("\ufffc") == 1


def test_the_link_box_refuses_what_isnt_a_link_or_a_path(qapp):
    box = link_box.LinkBox(None, "Dana", "")
    assert box.on.text() == "On “Dana”" and not box.remove_button.isVisibleTo(box)
    box.box.setText("mailto:dana@example.com")
    box.save()
    assert box.result() != box.DialogCode.Accepted and box.error.text().startswith("That's a mailto: link. DocRepo keeps web links")
    box.pick = lambda parent, start: "C:\\Docs\\Lift plan.pdf"  # Browse… reads a path only
    box._browse()
    box.save()
    assert box.address == "C:\\Docs\\Lift plan.pdf" and box.result() == box.DialogCode.Accepted
    on = link_box.LinkBox(None, "x" * 80, SPEC)
    assert on.remove_button.isVisibleTo(on) and on.on.text().endswith("…”") and len(on.on.text()) < 60
    box.deleteLater()
    on.deleteLater()


def test_ctrl_k_with_nothing_selected_is_the_palettes(window, answers):
    """In the capture window: no words selected and the caret on no link, the box leaves Ctrl+K to the window's own
    shortcut, the command palette's."""
    given, seen = answers
    window.content.setPlainText("Book the crane for Tuesday.")
    window.content.setFocus()
    assert not _key_override(window.content)
    keys = [s for s in window.findChildren(QShortcut) if s.key().toString() == "Ctrl+K"]
    assert len(keys) == 1  # the palette's, which gets the key the box leaves
    opened_palette: list[bool] = []
    window.open_palette = lambda: opened_palette.append(True)  # what that shortcut runs, recorded
    keys[0].activated.emit()
    assert opened_palette == [True] and seen == []
    _select(window.content, 0, 4)
    assert _key_override(window.content)  # words selected: the link's key
    window.content.setReadOnly(True)
    assert not _key_override(window.content)  # never in a box that can't be typed in
    window.content.setReadOnly(False)


def test_ctrl_k_on_the_browse_tools_notes_page(qapp):
    """A notes page, as in the browse tool and the workspace: the palette's key unless words are selected or the caret
    is on a link."""
    page = NotesEdit()
    page.resize(700, 300)
    page.set_page(f'Seal plan on page 4 of the vendor\'s <a href="{SPEC}">Pump spec</a>\nNo link here.')
    page.show()
    c = page.textCursor()
    c.setPosition(_at(page, "No link", 3))
    page.setTextCursor(c)
    assert not _key_override(page)
    c.setPosition(_at(page, "Pump spec", 3))
    page.setTextCursor(c)
    assert _key_override(page)
    c.setPosition(_at(page, "Pump spec", 0))  # at its start: on no link yet
    page.setTextCursor(c)
    assert not _key_override(page)
    page.deleteLater()


# ---- Ctrl+click ----
def test_ctrl_click_opens_through_the_opener_in_the_capture_window(window, opened):
    said: list[str] = []
    window.content.message.connect(said.append)
    window.content.set_value(LINE, True)
    _ctrl_click(window.content, _at(window.content, "Pump spec"))
    _ctrl_click(window.content, _at(window.content, "Coating trial"))
    assert opened == {"link": [SPEC], "file": [PLAN]} and said == []


def test_ctrl_click_on_a_notes_page_and_the_browse_tool_opens_it(qapp, opened):
    page = NotesEdit()
    page.resize(700, 300)
    page.set_page(LINE)
    page.show()
    assert page.page() == LINE and page.kind(page.document().begin()) == "text"
    got: list[str] = []
    page.open_link.connect(got.append)
    _ctrl_click(page, _at(page, "Pump spec"))
    _ctrl_click(page, _at(page, "Coating trial"))
    assert got == ["openurl:" + quote(SPEC, safe=""), "openpath:" + quote(PLAN, safe="")]
    said: list[tuple[str, bool]] = []
    text_links.open_target(PLAN, lambda text, error: said.append((text, error)), page)
    assert opened["file"] == [PLAN] and said == [("Opened Coating trial plan.xlsx.", False)]
    page.deleteLater()


def test_the_browse_tools_openpath_link(qapp, opened):
    """``page_commands.on_link``'s branch for a path in a note's words: opened through the opener, said at the bottom."""
    from docrepo.ui.lists.page_commands import PageCommands

    said: list[tuple[str, bool]] = []

    class Host(QObject, PageCommands):
        def __init__(self):
            super().__init__(qapp)  # Qt's to delete, as a real window is: held only by its answer's connection, both were deleted twice
            self.state = None

        def say(self, text, error=False):
            said.append((text, error))

    host = Host()
    host.on_link(QUrl("openpath:" + quote(PLAN, safe="")))
    host.on_link(QUrl("openpath:" + quote("javascript:alert(1)", safe="")))  # never a path: nothing
    assert opened == {"link": [], "file": [PLAN]} and said == [("Opened Coating trial plan.xlsx.", False)]
    host.deleteLater()


@pytest.fixture
def browse(qapp, sample_root):
    from docrepo.ui.browse_window import BrowseWindow

    conn, root, fs = sample_root
    ctx = AppContext(conn, root, fs, Settings(me="P001"), notify=lambda t, m: None, now=lambda: NOW)
    capture = CaptureWindow(ctx)
    w = BrowseWindow(ctx, capture)
    w.show_browse()
    yield w
    for view in list(w.task_views.values()):
        view.close()
    capture.deleteLater()
    w.deleteLater()


def test_the_browse_windows_notes_page(browse, opened):
    """In the browse window: Ctrl+K is the palette's with nothing selected, the link's with words selected; Ctrl+click
    on a link goes through the window's ``on_link`` to the opener, a web address and a path both."""
    browse.go_task("T000008")
    notes = browse.task_pane.notes
    notes.set_page(LINE + "\nNo link here.")
    notes.setFocus()
    c = notes.textCursor()
    c.setPosition(_at(notes, "No link", 3))
    notes.setTextCursor(c)
    assert not _key_override(notes)
    assert [s for s in browse.findChildren(QShortcut) if s.key().toString() == "Ctrl+K"]  # the palette's, which gets it
    _select(notes, _at(notes, "No link", 0), _at(notes, "No link", len("No link")))
    assert _key_override(notes)
    _ctrl_click(notes, _at(notes, "Pump spec"))
    _ctrl_click(notes, _at(notes, "Coating trial"))
    assert opened == {"link": [SPEC], "file": [PLAN]}


# ---- pasting ----
def test_a_safe_link_inside_pasted_words_is_a_link_to_its_address(window):
    wrapped = "https://nam01.safelinks.protection.outlook.com/?url=https%3A%2F%2Fexample.com%2Fspec.pdf&data=x"
    mime = QMimeData()
    mime.setHtml(f'<p>The <a href="{wrapped}">pump spec</a>, from <a href="mailto:dana@example.com">Dana</a>, and '
                 f'<a href="file:///C:/Docs/Lift%20plan.pdf">the lift plan</a>.</p>')
    mime.setText("The pump spec, from Dana, and the lift plan.")
    window.content.setFocus()
    window.content.insertFromMimeData(mime)
    assert window.content.value() == ('The <a href="https://example.com/spec.pdf">pump spec</a>, from Dana, and '
                                      '<a href="C:\\Docs\\Lift plan.pdf">the lift plan</a>.', True)
    assert window.content.toPlainText() == "The pump spec, from Dana, and \ufffcthe lift plan."
    assert window.files == []  # links in words aren't rows; a link alone on a line still is (test_link_input)


def test_a_notes_page_keeps_a_copied_link(qapp):
    page = NotesEdit()
    page.resize(700, 300)
    page.set_page(f'See <a href="{SPEC}">the spec</a> today\nThen')
    page.show()
    _select(page, 0, len("See the spec"))
    page.copy()
    c = page.textCursor()
    c.movePosition(QTextCursor.MoveOperation.End)
    page.setTextCursor(c)
    page.paste()
    assert page.page() == f'See <a href="{SPEC}">the spec</a> today\nThenSee <a href="{SPEC}">the spec</a>'
    page.deleteLater()


def test_labels_in_reads_both_forms():
    from docrepo.task_links import labels_in

    assert labels_in(f'Read <a href="{SPEC}">the pump spec</a> and the drawings \\<https://example.com/b>') == {
        SPEC: "the pump spec", "https://example.com/b": "and the drawings"}
