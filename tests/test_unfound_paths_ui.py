"""Release 5.214 (the design workspace's docs/mods/paths-glossaries-meetings-plan.md, decisions 923 to 927): a path DocRepo
can't reach when it's added is kept as a linked file, driven offscreen over the sample data. Every path is made up; none
is looked for on a network (a share's path is answered "not there" by a stand-in), and nothing opens on the desktop."""
from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from datetime import datetime  # noqa: E402

import pytest  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from docrepo import capacity, captures, db, prompts  # noqa: E402
from docrepo.config import Settings  # noqa: E402
from docrepo.model import Model  # noqa: E402
from docrepo.sample import load_sample  # noqa: E402
from docrepo.save import UNFOUND_TEXT  # noqa: E402
from docrepo.ui import capture_window  # noqa: E402
from docrepo.ui.browse_window import BrowseWindow  # noqa: E402
from docrepo.ui.capture_window import UNFOUND_NOTE, UNFOUND_TIP, CaptureWindow  # noqa: E402
from docrepo.ui.context import AppContext  # noqa: E402
from docrepo.ui.save_link import UNFOUND_SWITCH_TIP  # noqa: E402

NOW = datetime(2026, 10, 8, 14, 10)
SHARE = "\\\\server\\share\\P-204A\\Seal kit list.xlsx"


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
    messages: list[tuple[str, str]] = []
    context = AppContext(conn, data_root, fs, settings, notify=lambda t, m: messages.append((t, m)), now=lambda: NOW)
    context.messages = messages  # type: ignore[attr-defined]
    yield context
    conn.close()


@pytest.fixture
def window(ctx):
    w = CaptureWindow(ctx)
    w.show_capture()
    yield w
    QApplication.processEvents()
    if w.pin_window is not None:
        w.pin_window.hide()
    w.hide()
    w.deleteLater()


@pytest.fixture
def offline(monkeypatch):
    """No path is reachable, and a mapped drive's network path can't be told: as with the network unplugged."""
    monkeypatch.setattr(capture_window, "existing_file", lambda path: None)
    monkeypatch.setattr(capture_window, "to_unc", lambda path: path)


def leave_the_line(window) -> None:
    cursor = window.content.textCursor()
    cursor.movePosition(cursor.MoveOperation.Start)
    window.content.setTextCursor(cursor)


def on_the_last_line(window) -> None:
    cursor = window.content.textCursor()
    cursor.movePosition(cursor.MoveOperation.End)
    window.content.setTextCursor(cursor)


def kept(entry, name: str, path: str) -> None:
    """A row kept as a linked file, saying so."""
    assert (entry.row.name, entry.row.path, entry.row.found, entry.row.save_a_copy) == (name, path, False, False)
    assert entry.switch.fixed and not entry.switch.saved() and entry.switch.toolTip() == UNFOUND_SWITCH_TIP
    assert entry.extract.isHidden() and entry.note.text() == UNFOUND_NOTE and entry.note.toolTip() == UNFOUND_TIP


@pytest.mark.parametrize("typed", [SHARE, "X:\\Plans\\P-204A\\Seal kit list.xlsx"])
def test_a_typed_path_that_isnt_there_makes_one_row(window, offline, typed):
    window.content.setPlainText(f"The seal kits.\n{typed}")
    on_the_last_line(window)
    window._sync_paths()
    assert window.files == []  # still being typed
    leave_the_line(window)
    [entry] = window.files
    kept(entry, "Seal kit list.xlsx", typed)
    assert entry.line == typed and entry.src == "pasted" and window.error.isHidden()
    window._sync_paths()
    leave_the_line(window)
    assert len(window.files) == 1  # once
    window.content.setPlainText("The seal kits.")  # deleting the line removes it, as any path line's row
    window._sync_paths()
    assert window.files == []


def test_a_path_half_typed_is_never_a_row(window, offline):
    """A line looked for while it was typed, then typed on, is looked for again rather than kept as it was."""
    window.content.setPlainText(f"The seal kits.\n{SHARE[:-3]}")  # "…Seal kit list.x", matched before it's finished
    on_the_last_line(window)
    window._sync_paths()
    window.content.setPlainText(f"The seal kits.\n{SHARE}")  # typed on
    leave_the_line(window)
    assert window.files == []  # the line looked for is gone, so nothing is kept
    on_the_last_line(window)
    window._sync_paths()
    leave_the_line(window)
    assert [e.row.path for e in window.files] == [SHARE]


def test_save_keeps_a_path_with_the_cursor_still_on_it(window, ctx, offline):
    window.set_task("T000008")
    window.content.setPlainText(f"The seal kits.\n{SHARE}")
    on_the_last_line(window)  # Ctrl+Enter straight after typing it: the line was never looked for
    window.save()
    assert not window.isVisible()
    m = Model(ctx.conn)
    d = next(d for d in m.documents.values() if d.original == SHARE)
    assert (d.name, d.text_status, d.text_note) == ("Seal kit list.xlsx", "error", UNFOUND_TEXT)
    assert not any("couldn't" in text for _, text in ctx.messages)  # no problem at Save


def test_add_link_with_a_path_without_a_type_keeps_a_folder(window, tmp_path):
    folder = tmp_path / "Lifting plans"  # not there
    window.add_link_url(str(folder))
    [entry] = window.files
    kept(entry, "Lifting plans", str(folder) + "\\")
    assert window.error.isHidden()


def test_a_dropped_file_that_isnt_there_is_kept_linked_even_on_save(window, tmp_path):
    from docrepo.ui.save_link import SAVE

    gone = tmp_path / "Rigging plan.docx"
    window.dropped("files", [str(gone)], SAVE)  # dropped on Save in DocRepo: nothing to copy, so linked
    [entry] = window.files
    kept(entry, "Rigging plan.docx", str(gone))
    assert entry.src == "dropped" and window.error.isHidden()


def test_a_draft_keeps_an_unfound_row(window, ctx, offline):
    from docrepo.ui import drafts as drafts_ui

    window.content.setPlainText(SHARE)
    window._sync_paths()
    window._keep_unfound_paths(everywhere=True)
    data, _ = drafts_ui.snapshot(window)
    assert [r.get("found") for r in data["files"]] == [False]
    window.files.clear()
    drafts_ui.restore_files(window, "draft-1", data)
    assert [(e.row.path, e.row.found) for e in window.files] == [(SHARE, False)]


def test_the_pinned_window_says_it_once(window, offline):
    window.set_task("T000008")
    window.pin()
    pin = window.pin_window
    window.content.setPlainText(SHARE)  # the two boxes share one document
    cursor = pin.text.textCursor()
    cursor.movePosition(cursor.MoveOperation.End)
    pin.text.setTextCursor(cursor)
    window._sync_paths()
    assert window.files == [] and pin.message.isHidden()
    pin.text.insertPlainText("\nOrder them.")  # the cursor leaves the path's line in the pinned window's box
    assert [e.row.path for e in window.files] == [SHARE]
    assert pin.message.toolTip() == "Seal kit list.xlsx can't be reached now: kept as a link to where it is."
    assert pin.status.isHidden() and window.pinned


def test_the_workspace_drop_box_keeps_the_path(qapp, sample_root, tmp_path):
    from docrepo.ui import workspace as workspace_ui
    from docrepo.ui import workspace_drop
    from docrepo.ui.save_link import LINK
    from workspace_example import AT, make

    conn, root, fs = sample_root
    work = make(conn, root, fs)
    ctx = AppContext(conn, root, fs, Settings(me="P001"), notify=lambda *_: None, now=lambda: AT)
    capture = CaptureWindow(ctx)
    browse = BrowseWindow(ctx, capture)
    browse.confirm = lambda title, text: True
    browse.show_browse()
    try:
        workspace_ui.open_workspace(browse, work.crane)
        gone = tmp_path / "Crane booking.pdf"
        workspace_drop.hand_over(browse, work.crane, "files", [str(gone)], LINK)  # what the box hands over, after its drop
        assert capture.pinned and capture.task == work.crane
        assert capture.pin_window.message.toolTip() == "Crane booking.pdf can't be reached now: kept as a link to where it is."
        [entry] = capture.files
        kept(entry, "Crane booking.pdf", str(gone))
        for _ in range(6):
            QApplication.processEvents()
    finally:
        if getattr(browse, "workspace", None) is not None:
            browse.workspace.pane.notes.save_now()
        capture._items_timer.stop()
        capture.hide()
        if capture.pin_window is not None:
            capture.pin_window.hide()
            capture.pin_window.deleteLater()
        capture.deleteLater()
        browse.deleteLater()


@pytest.fixture
def browse(qapp, sample_root):
    conn, root, fs = sample_root
    ctx = AppContext(conn, root, fs, Settings(me="P001"), now=lambda: NOW)
    capture = CaptureWindow(ctx)
    w = BrowseWindow(ctx, capture)
    w.revealed = []
    w.reveal = lambda path: w.revealed.append(path) or False  # File Explorer couldn't show it
    w.confirm = lambda title, text: True
    w.show_browse()
    yield w
    capture.deleteLater()
    w.deleteLater()


def test_show_says_the_folder_cant_be_reached(browse, tmp_path):
    """Decision 927: rather than nothing at all, Show says so at the bottom, as Find files does."""
    conn = browse.ctx.conn
    away = tmp_path / "Not mounted" / "Seal kit list.xlsx"
    doc = captures.add_document(conn, name="Seal kit list.xlsx", description="", original=str(away))
    browse.reveal_key(("doc", doc))
    assert browse.revealed == [away] and browse.status.text() == "Seal kit list.xlsx's folder can't be reached now."
    moved = tmp_path / "Lift plan.pdf"  # its folder is there; the file isn't
    doc = captures.add_document(conn, name="Lift plan.pdf", description="", original=str(moved))
    browse.reveal_key(("doc", doc))
    assert browse.status.text() == f"Lift plan.pdf isn't at {tmp_path} any more. File Explorer shows the nearest folder that's there."
