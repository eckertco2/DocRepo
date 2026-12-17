"""A file's Remove from this task… and Move to another task… in the windows (release 5.242, the design workspace's
``docs/mods/group-b-2026-12-03-plan.md``, decisions 1076, 1079 and 1080), driven offscreen over the sample data: the lines a
file's right-click has on a task's page, in the work window's Files and At hand and in Find files; the question; the task picker;
Undo, once, and again while a held file stops it; and open notes saved first. ``confirm.run`` and ``file_menu.PICK`` are
replaced, so no window waits. The files are made up."""
from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from datetime import datetime  # noqa: E402
from pathlib import Path  # noqa: E402

import pytest  # noqa: E402
from PySide6.QtCore import QPoint  # noqa: E402
from PySide6.QtGui import QContextMenuEvent, QTextCursor  # noqa: E402
from PySide6.QtWidgets import QApplication, QMenu  # noqa: E402

from docrepo import captures, notes_page, pins  # noqa: E402
from docrepo.config import Settings  # noqa: E402
from docrepo.model import Model  # noqa: E402
from docrepo.save import CaptureDraft, FileRow, NewTaskFields, save_capture  # noqa: E402
from docrepo.ui import confirm, file_menu  # noqa: E402
from docrepo.ui import workspace as workspace_ui  # noqa: E402
from docrepo.ui.browse_window import BrowseWindow  # noqa: E402
from docrepo.ui.capture_window import CaptureWindow  # noqa: E402
from docrepo.ui.context import AppContext  # noqa: E402

BEFORE = datetime(2026, 11, 2, 9, 30)
NOW = datetime(2026, 11, 9, 10, 0)
INSTALLATION, RIGGING = "T000008", "T000012"
REMOVE, MOVE = "Remove from this task…", "Move to another task…"


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def ctx(qapp, sample_root):
    conn, root, fs = sample_root
    return AppContext(conn, root, fs, Settings(me="P001"), now=lambda: NOW)


@pytest.fixture
def browse(ctx, monkeypatch):
    capture = CaptureWindow(ctx)
    w = BrowseWindow(ctx, capture)
    w.confirm = lambda title, text: True
    w.show_browse()
    w.resize(1440, 900)
    w.said = []
    monkeypatch.setattr(w, "say", lambda text, error=False: w.said.append(text))
    yield w
    for view in list(w.task_views.values()):
        view.close()
    for win in list(w.work_windows.values()):
        win.close()  # its notes saved
    capture.deleteLater()
    w.deleteLater()


def settle() -> None:
    for _ in range(5):
        QApplication.processEvents()


def a_file(tmp_path: Path, name: str, text: str = "made up") -> Path:
    path = tmp_path / "share" / name
    path.parent.mkdir(exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def on_task(ctx, tmp_path: Path, task: str, name: str, saved: bool = True, **draft) -> tuple[str, str]:
    """A file saved (or linked) on a task a week before, with no window: its capture and its document."""
    rows = [FileRow(name, str(a_file(tmp_path, name)), "Lifts for the fan deck.", save_a_copy=saved)]
    r = save_capture(ctx.conn, ctx.data_root, ctx.fs, ctx.settings, CaptureDraft(task=task, files=rows, **draft), BEFORE)
    return r.capture_id, Model(ctx.conn).captures[r.capture_id].documents[0].document


def copy_of(ctx, task: str, doc: str, old: bool = False):
    return next(f for f in Model(ctx.conn).copies if f.task == task and f.document == doc and f.old == old)


def labels_of(action) -> str:
    return action.text().split("\t")[0]  # without its key


def labels(menu: QMenu) -> list[str]:
    return [labels_of(a) for a in menu.actions() if not a.isSeparator()]


def showing(monkeypatch, browse) -> list[list[str]]:
    """Each menu run, by its lines; nothing picked."""
    shown: list[list[str]] = []
    monkeypatch.setattr(browse, "run_menu", lambda menu, at: shown.append(labels(menu)))
    return shown


def clicking(monkeypatch, browse, line: str) -> list[list[str]]:
    """Each menu run, by its lines, with ``line`` picked on it."""
    shown: list[list[str]] = []

    def run(menu: QMenu, at) -> None:
        shown.append(labels(menu))
        next(a for a in menu.actions() if labels_of(a) == line).trigger()

    monkeypatch.setattr(browse, "run_menu", run)
    return shown


def answering(monkeypatch, yes: bool = True) -> list[tuple[str, str, str, str]]:
    """Each question asked (its title, its sentence, its two buttons), answered ``yes`` or not."""
    asked: list[tuple[str, str, str, str]] = []

    def run(box: confirm.Confirm) -> bool:
        asked.append((box.title_label.text(), box.text_label.text(), box.go.text(), box.stay.text()))
        return yes

    monkeypatch.setattr(confirm, "run", run)
    return asked


def files_folder(ctx, task: str) -> Path:
    return ctx.data_root / "Tasks" / task / "Files"


def title(ctx, task: str) -> str:
    return Model(ctx.conn).task(task).title


# ---- the lines (decision 1076) ----
def test_a_saved_files_row_has_remove_and_move(browse, ctx, tmp_path, monkeypatch):
    _c, doc = on_task(ctx, tmp_path, RIGGING, "Pump curve.txt")
    browse.go_task(RIGGING)
    shown = showing(monkeypatch, browse)
    assert browse.page_link_menu(f"show:copy:{copy_of(ctx, RIGGING, doc).id}", QPoint(0, 0))
    assert shown == [[REMOVE, MOVE]]


def test_a_linked_files_row_has_remove_only(browse, ctx, tmp_path, monkeypatch):
    _c, doc = on_task(ctx, tmp_path, RIGGING, "Pump spec.txt", saved=False)
    browse.go_task(RIGGING)
    shown = showing(monkeypatch, browse)
    assert browse.page_link_menu(f"show:doc:{doc}", QPoint(0, 0))
    assert shown == [[REMOVE]]


def test_an_old_versions_row_has_remove_only(browse, ctx, tmp_path, monkeypatch):
    _c, doc = on_task(ctx, tmp_path, RIGGING, "Pump curve.txt")
    old = captures.add_saved_copy(ctx.conn, task=RIGGING, name="Pump curve (replaced 2026-11-05).txt", document=doc, old=True)
    ctx.fs.write_text(files_folder(ctx, RIGGING) / captures.OLD_VERSIONS / "Pump curve (replaced 2026-11-05).txt", "older")
    browse.refresh()
    browse.go_task(RIGGING)
    shown = showing(monkeypatch, browse)
    assert browse.page_link_menu(f"show:copy:{old}", QPoint(0, 0))
    assert shown == [[REMOVE]]


SHEET_LINK = "https://example.sharepoint.com/sites/line2/Shared%20Documents/Tie-in%20list%20rev%20C.xlsx"


def test_a_link_s_menu_has_details_first(browse, ctx, monkeypatch):
    """Release 5.278: a link's row on the task page has only Copy link after its name, so Details (its page) is first on
    its right-click menu, before Rename… and Remove."""
    c = captures.add_capture(ctx.conn, saved="2026-11-02 09:30:00", source="typed", types=["note"], title="The live list", task=RIGGING)
    d = captures.add_document(ctx.conn, name="Tie-in list rev C.xlsx", description=None, original=SHEET_LINK)
    captures.link_document(ctx.conn, c, d, save_a_copy=False, extract=False)
    browse.refresh()
    browse.go_task(RIGGING)
    assert f'href="opendoc:{d}"' in browse.pages().task_parts(RIGGING, browse.state)["files"]  # a link to a file: a Files row
    shown = clicking(monkeypatch, browse, "Details")
    assert browse.page_link_menu(f"opendoc:{d}", QPoint(0, 0))
    assert shown == [["Details", "Rename…", REMOVE]]
    assert browse.sel[0] == "doc" and browse.sel[1] == d


def test_a_task_link_keeps_the_tile_menu(browse, monkeypatch):
    browse.go_task(INSTALLATION)
    shown = showing(monkeypatch, browse)
    assert browse.page_link_menu(f"task:{RIGGING}", QPoint(0, 0))  # release 5.138's tile menu, as before
    assert shown and shown[0][0] == "Open its work window" and REMOVE not in shown[0]  # its first line since release 5.228 (1011)


def test_a_capture_page_has_no_file_lines(browse, ctx, tmp_path, monkeypatch):
    c, doc = on_task(ctx, tmp_path, RIGGING, "Pump spec.txt", saved=False)
    browse.refresh()
    browse.go_capture(c)
    shown = showing(monkeypatch, browse)
    assert not browse.page_link_menu(f"show:doc:{doc}", QPoint(0, 0)) and shown == []


def test_two_tasks_in_scope_give_a_line_each(browse, ctx, tmp_path, monkeypatch):
    """A capture that made a subtask of Installation and updated Installation: its linked file is on both, and the task
    page gathers both (its scope, under it too)."""
    c, doc = on_task(ctx, tmp_path, INSTALLATION, "Valve datasheet.txt", saved=False, types={"new_task", "update"},
                     new_task=NewTaskFields(title="Order the valve"))
    m = Model(ctx.conn)
    sub = next(t for t in m.capture_tasks(m.captures[c]) if t != INSTALLATION)
    browse.refresh()
    browse.go_task(INSTALLATION)
    shown = showing(monkeypatch, browse)
    assert browse.page_link_menu(f"show:doc:{doc}", QPoint(0, 0))
    assert shown == [[f"Remove from {title(ctx, INSTALLATION)}…", "Remove from Order the valve…"]]
    assert m.task(sub).title == "Order the valve"


# ---- the changes, with Undo (decisions 1077, 1078 and 1080) ----
def test_remove_from_the_task_page_then_undo(browse, ctx, tmp_path, monkeypatch):
    _c, doc = on_task(ctx, tmp_path, RIGGING, "Pump curve.txt")
    f = copy_of(ctx, RIGGING, doc)
    browse.refresh()
    browse.go_task(RIGGING)
    asked = answering(monkeypatch)
    clicking(monkeypatch, browse, REMOVE)
    assert browse.page_link_menu(f"show:copy:{f.id}", QPoint(0, 0))
    rigging = title(ctx, RIGGING)
    assert asked == [(f"Remove from {rigging}?", f"Pump curve.txt comes off {rigging}. Its file is kept in the task's "
                      "Files\\_removed folder, never deleted.", "Remove", "Keep it")]
    assert browse.said[-1] == f"Removed Pump curve.txt from {rigging}. Its file is in Files\\_removed."
    assert browse._undo is not None
    assert not any(x.id == f.id for x in Model(ctx.conn).copies)
    assert (files_folder(ctx, RIGGING) / captures.REMOVED / f.name).exists() and not (files_folder(ctx, RIGGING) / f.name).exists()
    browse._status_link("undo")
    assert browse.said[-1] == f"Put back: Pump curve.txt is on {rigging} again."
    assert copy_of(ctx, RIGGING, doc).id == f.id and (files_folder(ctx, RIGGING) / f.name).exists()
    assert not (files_folder(ctx, RIGGING) / captures.REMOVED / f.name).exists()
    browse._status_link("undo")  # once only
    assert browse.said[-1] == f"Put back: Pump curve.txt is on {rigging} again."


def test_move_from_the_task_page_then_undo(browse, ctx, tmp_path, monkeypatch):
    _c, doc = on_task(ctx, tmp_path, RIGGING, "Pump curve.txt")
    f = copy_of(ctx, RIGGING, doc)
    browse.refresh()
    browse.go_task(RIGGING)
    asked = answering(monkeypatch)
    kept: list = []

    def pick(b, parent, at, keep, picked) -> None:
        kept.append((keep(RIGGING), keep(INSTALLATION)))  # the picker leaves out its own task
        picked(INSTALLATION)

    monkeypatch.setattr(file_menu, "PICK", pick)
    clicking(monkeypatch, browse, MOVE)
    assert browse.page_link_menu(f"show:copy:{f.id}", QPoint(0, 0))
    rigging, installation = title(ctx, RIGGING), title(ctx, INSTALLATION)
    assert kept == [(False, True)]
    assert asked == [(f"Move to {installation}?", f"Pump curve.txt moves from {rigging}'s Files folder to {installation}'s.", "Move", "Cancel")]
    assert browse.said[-1] == f"Moved Pump curve.txt to {installation}."
    moved = copy_of(ctx, INSTALLATION, doc)
    assert moved.id == f.id and (files_folder(ctx, INSTALLATION) / moved.name).exists() and not (files_folder(ctx, RIGGING) / f.name).exists()
    assert f"(document:{doc})" in notes_page.get(ctx.conn, INSTALLATION)
    browse._status_link("undo")
    assert browse.said[-1] == f"Moved back: Pump curve.txt is on {rigging} again."
    assert copy_of(ctx, RIGGING, doc).id == f.id and (files_folder(ctx, RIGGING) / f.name).exists()
    assert f"(document:{doc})" not in notes_page.get(ctx.conn, INSTALLATION)


def test_no_at_the_question_changes_nothing(browse, ctx, tmp_path, monkeypatch):
    _c, doc = on_task(ctx, tmp_path, RIGGING, "Pump curve.txt")
    f = copy_of(ctx, RIGGING, doc)
    page = notes_page.get(ctx.conn, RIGGING)
    browse.refresh()
    browse.go_task(RIGGING)
    asked = answering(monkeypatch, yes=False)
    clicking(monkeypatch, browse, REMOVE)
    said = list(browse.said)
    assert browse.page_link_menu(f"show:copy:{f.id}", QPoint(0, 0))
    assert len(asked) == 1 and browse.said == said
    assert copy_of(ctx, RIGGING, doc) == f and (files_folder(ctx, RIGGING) / f.name).exists()
    assert notes_page.get(ctx.conn, RIGGING) == page and not (files_folder(ctx, RIGGING) / captures.REMOVED).exists()


def files_menu(w, copy_id: int) -> None:
    """The right-click menu of the saved file ``copy_id``'s row on the work window's Files (release 5.275), by the menu key."""
    w.show_page("files")
    tree = w.files.tree
    tree.setCurrentItem(next(i for i in tree.items() if (r := tree.row_of(i)) is not None and r.copy == copy_id))
    tree.contextMenuEvent(QContextMenuEvent(QContextMenuEvent.Reason.Keyboard, QPoint(0, 0), QPoint(0, 0)))


def test_the_work_windows_files_and_at_hand_have_the_lines(browse, ctx, tmp_path, monkeypatch):
    _c, doc = on_task(ctx, tmp_path, RIGGING, "Pump curve.txt")
    f = copy_of(ctx, RIGGING, doc)
    pins.set_pinned(ctx.conn, RIGGING, doc, True)
    browse.refresh()
    workspace_ui.open_workspace(browse, RIGGING)
    settle()
    w = workspace_ui.opened(browse)
    shown = showing(monkeypatch, browse)
    files_menu(w, f.id)  # Files' own lines first (release 5.275, decision 1318), then these
    assert shown[-1][-2:] == [REMOVE, MOVE] and shown[-1][:4] == ["Open", "Show in File Explorer", "Copy path", "Unpin"]
    key = next(r.key for r in w.files.rows if r.copy == f.id)
    assert w.at_hand.link_menu(f"wsfile:{key}", QPoint(0, 0)) and shown[-1][-2:] == [REMOVE, MOVE]  # At hand: the same menu
    assert not w.at_hand.link_menu(f"wsmeet:{RIGGING}", QPoint(0, 0))
    answering(monkeypatch)
    clicking(monkeypatch, browse, REMOVE)
    files_menu(w, f.id)
    win = w.window()  # said on the work window's own line, with its Undo (release 5.227, decision 1006)
    assert win.status.text() == f"Removed Pump curve.txt from {title(ctx, RIGGING)}. Its file is in Files\\_removed."
    assert win.toast.offers_undo()
    win.toast.undo.click()
    assert copy_of(ctx, RIGGING, doc).id == f.id


def test_find_files_row_menu_has_the_lines(browse, ctx, tmp_path, monkeypatch):
    _c, doc = on_task(ctx, tmp_path, RIGGING, "Pump curve.txt")
    f = copy_of(ctx, RIGGING, doc)
    browse.refresh()
    browse.open_task_view(RIGGING)
    v = browse.task_views[RIGGING]
    settle()
    i = next(n for n, r in enumerate(v.list.rows) if r.record is not None and r.record.kind == "file" and r.record.id == doc)
    answering(monkeypatch)
    shown = clicking(monkeypatch, browse, REMOVE)
    v._row_menu(i, QPoint(0, 0))
    assert shown and shown[0][-2:] == [REMOVE, MOVE]
    assert v.foot.text() == f"Removed Pump curve.txt from {title(ctx, RIGGING)}. Its file is in Files\\_removed."
    assert v.foot_undo.isVisibleTo(v) and v.foot_undo.toolTip().startswith("Put it back as it was.")
    v.foot_undo.click()
    assert copy_of(ctx, RIGGING, doc).id == f.id and (files_folder(ctx, RIGGING) / f.name).exists()


def test_open_notes_are_saved_first(browse, ctx, tmp_path, monkeypatch):
    _c, doc = on_task(ctx, tmp_path, RIGGING, "Pump curve.txt")
    f = copy_of(ctx, RIGGING, doc)
    browse.refresh()
    browse.go_task(RIGGING)
    settle()
    notes = browse.task_pane.notes
    notes.moveCursor(QTextCursor.MoveOperation.End)
    notes.insertPlainText("\nMike to check the lift plan.")  # typed, not yet saved
    assert "Mike to check the lift plan." not in notes_page.get(ctx.conn, RIGGING)
    answering(monkeypatch)
    clicking(monkeypatch, browse, REMOVE)
    assert browse.page_link_menu(f"show:copy:{f.id}", QPoint(0, 0))
    page = notes_page.get(ctx.conn, RIGGING)
    assert "Mike to check the lift plan." in page and f"(document:{doc})" not in page


def test_a_held_file_offers_undo_again(browse, ctx, tmp_path, monkeypatch):
    _c, doc = on_task(ctx, tmp_path, RIGGING, "Pump curve.txt")
    f = copy_of(ctx, RIGGING, doc)
    browse.refresh()
    browse.go_task(RIGGING)
    answering(monkeypatch)
    clicking(monkeypatch, browse, REMOVE)
    assert browse.page_link_menu(f"show:copy:{f.id}", QPoint(0, 0))
    real = ctx.fs.rename
    held = [True]

    def rename(src, dst):
        if held[0]:  # open in another program
            raise PermissionError(13, "The process cannot access the file because it is being used by another process")
        return real(src, dst)

    monkeypatch.setattr(ctx.fs, "rename", rename)
    browse._status_link("undo")
    assert browse.said[-1] == "Pump curve.txt is open in another program. Close it, then Undo."
    assert browse._undo is not None and not any(x.id == f.id for x in Model(ctx.conn).copies)  # nothing undone, Undo again
    held[0] = False
    browse._status_link("undo")
    assert browse.said[-1] == f"Put back: Pump curve.txt is on {title(ctx, RIGGING)} again."
    assert copy_of(ctx, RIGGING, doc).id == f.id and (files_folder(ctx, RIGGING) / f.name).exists()
