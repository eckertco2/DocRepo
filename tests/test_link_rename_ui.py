"""Rename… on a link (release 5.270, the design workspace's ``docs/mods/file-navigation-plan.md``, decision 1324), driven
offscreen over the sample data: the line on a link's right-click on the task page and in a work window's Files, the
dialog's box, address and keys, the line "Renamed to …" with Undo, and the names the lists show after. The browse window's
``run_dialog`` is replaced, so no window waits. Every address is made up."""
from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from datetime import datetime  # noqa: E402

import pytest  # noqa: E402
from PySide6.QtCore import QPoint, Qt  # noqa: E402
from PySide6.QtGui import QContextMenuEvent  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication, QDialog, QMenu  # noqa: E402

from docrepo.config import Settings  # noqa: E402
from docrepo.detail import PageState  # noqa: E402
from docrepo.model import Model  # noqa: E402
from docrepo.save import CaptureDraft, FileRow, save_capture  # noqa: E402
from docrepo.ui import rename_link  # noqa: E402
from docrepo.ui import workspace as workspace_ui  # noqa: E402
from docrepo.ui.browse_window import BrowseWindow  # noqa: E402
from docrepo.ui.capture_window import CaptureWindow  # noqa: E402
from docrepo.ui.context import AppContext  # noqa: E402

BEFORE = datetime(2026, 12, 9, 9, 30)
NOW = datetime(2026, 12, 16, 10, 0)
RIGGING = "T000012"
RENAME, REMOVE = "Rename…", "Remove from this task…"
PAGE = ("https://example.sharepoint.com/sites/Pumps/_layouts/15/Doc.aspx?sourcedoc=%7B5a1b%7D&action=edit"
        "&wd=target%28Seal%20flush.one%7C4f2c%2FSeal%20flush%20plan%7C9a1b%2F%29&wdorigin=703")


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
    for win in list(w.work_windows.values()):
        win.close()
    capture.deleteLater()
    w.deleteLater()


def settle() -> None:
    for _ in range(5):
        QApplication.processEvents()


def a_link(ctx, task: str = RIGGING) -> str:
    """The OneNote page's link, kept on ``task`` a week before with the title the browser gave it: its document."""
    rows = [FileRow("OneNote", PAGE, "")]
    r = save_capture(ctx.conn, ctx.data_root, ctx.fs, ctx.settings, CaptureDraft(task=task, files=rows), BEFORE)
    return Model(ctx.conn).captures[r.capture_id].documents[0].document


def labels(menu: QMenu) -> list[str]:
    return [a.text().split("\t")[0] for a in menu.actions() if not a.isSeparator()]


def clicking(monkeypatch, browse, line: str) -> list[list[str]]:
    shown: list[list[str]] = []

    def run(menu: QMenu, at) -> None:
        shown.append(labels(menu))
        next(a for a in menu.actions() if a.text().split("\t")[0] == line).trigger()

    monkeypatch.setattr(browse, "run_menu", run)
    return shown


def typing(browse, words: str | None) -> list[rename_link.RenameLinkDialog]:
    """The dialog answered: ``words`` typed in its box and Rename pressed, or Esc for None."""
    seen: list[rename_link.RenameLinkDialog] = []

    def run(dialog: QDialog) -> bool:
        seen.append(dialog)
        if words is None:
            return False
        dialog.box.setText(words)
        return True

    browse.run_dialog = run
    return seen


def own_name(ctx, doc: str) -> str:
    return Model(ctx.conn).documents[doc].own_name


# ---- the line, on the task page ----
def test_a_links_row_on_the_task_page_has_rename_first(browse, ctx, monkeypatch):
    doc = a_link(ctx)
    browse.refresh()
    browse.go_task(RIGGING)
    seen = typing(browse, "Seal flush notes")
    shown = clicking(monkeypatch, browse, RENAME)
    assert browse.page_link_menu(f"opendoc:{doc}", QPoint(0, 0))
    assert shown == [["Details", RENAME, REMOVE]]  # Details first since release 5.278, its row having only Copy link
    [dialog] = seen
    assert dialog.windowTitle() == "Rename link" and dialog.box.text() == "Seal flush notes"  # what was typed
    assert browse.said[-1] == "Renamed to Seal flush notes." and browse._undo is not None
    assert own_name(ctx, doc) == "Seal flush notes"
    page = browse.pages().task_page(RIGGING, PageState(), 900, "top")
    assert ">Seal flush notes</a>" in page and '<img src="ft:onenote"' in page  # its app's mark (decision 1322)
    browse._status_link("undo")
    assert own_name(ctx, doc) == "" and browse.said[-1] == "Back to Seal flush plan, the name DocRepo reads."
    browse._status_link("undo")  # once only
    assert own_name(ctx, doc) == ""


def test_a_files_row_has_no_rename(browse, ctx, monkeypatch, tmp_path):
    path = tmp_path / "Pump curve.txt"
    path.write_text("made up", encoding="utf-8")
    r = save_capture(ctx.conn, ctx.data_root, ctx.fs, ctx.settings,
                     CaptureDraft(task=RIGGING, files=[FileRow("Pump curve.txt", str(path), "", save_a_copy=False)]), BEFORE)
    doc = Model(ctx.conn).captures[r.capture_id].documents[0].document
    browse.refresh()
    browse.go_task(RIGGING)
    shown: list[list[str]] = []
    monkeypatch.setattr(browse, "run_menu", lambda menu, at: shown.append(labels(menu)))
    assert browse.page_link_menu(f"show:doc:{doc}", QPoint(0, 0)) and RENAME not in shown[0]


def test_cancelled_or_the_same_name_changes_nothing(browse, ctx, monkeypatch):
    doc = a_link(ctx)
    browse.refresh()
    browse.go_task(RIGGING)
    said = list(browse.said)
    for words in (None, "Seal flush plan", ""):  # Esc; the name it's listed by already; empty with no name of its own
        seen = typing(browse, words)
        clicking(monkeypatch, browse, RENAME)
        assert browse.page_link_menu(f"opendoc:{doc}", QPoint(0, 0)) and len(seen) == 1
        assert seen[0].box.text() in ("Seal flush plan", "")
    assert own_name(ctx, doc) == "" and browse.said == said


# ---- the line, in a work window's Files (release 5.275) ----
def test_the_work_windows_files_rename_a_link(browse, ctx, monkeypatch):
    doc = a_link(ctx)
    browse.refresh()
    workspace_ui.open_workspace(browse, RIGGING)
    settle()
    w = workspace_ui.opened(browse)
    assert "Seal flush plan" in w.files.text()
    seen = typing(browse, "Flush plan for P-204A")
    shown = clicking(monkeypatch, browse, RENAME)
    w.show_page("files")
    tree = w.files.tree
    tree.setCurrentItem(next(i for i in tree.items() if (r := tree.row_of(i)) is not None and r.document == doc))
    tree.contextMenuEvent(QContextMenuEvent(QContextMenuEvent.Reason.Keyboard, QPoint(0, 0), QPoint(0, 0)))
    assert shown[0][-2:] == [RENAME, REMOVE] and seen[0].box.text() == "Flush plan for P-204A"
    win = w.window()  # said on the work window's own line, with its Undo
    assert win.status.text() == "Renamed to Flush plan for P-204A." and win.toast.offers_undo()
    assert own_name(ctx, doc) == "Flush plan for P-204A"
    settle()
    assert "Flush plan for P-204A" in w.files.text()
    win.toast.undo.click()
    assert own_name(ctx, doc) == ""


def test_find_files_renames_a_link(browse, ctx, monkeypatch):
    doc = a_link(ctx)
    browse.refresh()
    browse.open_task_view(RIGGING)
    v = browse.task_views[RIGGING]
    settle()
    i = next(n for n, r in enumerate(v.list.rows) if r.record is not None and r.record.id == doc)
    assert v.list.rows[i].record.type == "link"  # the record's type stays a link's; only its mark is OneNote's
    typing(browse, "Flush plan")
    shown = clicking(monkeypatch, browse, RENAME)
    v._row_menu(i, QPoint(0, 0))
    assert shown and shown[0][-2:] == [RENAME, REMOVE]
    assert v.foot.text() == "Renamed to Flush plan." and v.foot_undo.isVisibleTo(v)
    assert own_name(ctx, doc) == "Flush plan"
    v.foot_undo.click()
    assert own_name(ctx, doc) == ""
    v.close()


# ---- the dialog ----
def test_the_dialog_its_box_address_and_keys(qapp):
    d = rename_link.RenameLinkDialog(None, "Seal flush plan", PAGE)
    d.show()
    settle()
    try:
        assert d.windowTitle() == "Rename link" and d.property("floating") is True  # decision 862's floating surface
        assert d.box.text() == d.box.selectedText() == "Seal flush plan"  # selected, so typing replaces it
        assert d.box.hasFocus() and d.rename_button.isDefault()
        address = d.address.text()
        assert len(address) == rename_link.ADDRESS_CHARS and "…" in address
        head, tail = address.split("…")  # cut in the middle: its start and its end both show
        assert PAGE.startswith(head) and PAGE.endswith(tail) and head.startswith("https://example.") and tail.endswith("wdorigin=703")
        assert d.address.toolTip() == PAGE and d.leave.text() == "Leave it empty to go back to the name DocRepo reads."
        QTest.keyClick(d, Qt.Key.Key_Escape)  # Esc leaves
        assert d.result() == QDialog.DialogCode.Rejected and not d.isVisible()
        d.show()
        settle()
        d.box.setFocus()
        QTest.keyClicks(d.box, "Flush  plan ")
        QTest.keyClick(d.box, Qt.Key.Key_Return)  # Enter keeps it
        assert d.result() == QDialog.DialogCode.Accepted and d.typed() == "Flush plan"
    finally:
        d.deleteLater()


def test_an_address_short_enough_isnt_cut():
    assert rename_link.middle("https://example.com/a") == "https://example.com/a"
    assert rename_link.middle("abcdefghij", 5) == "ab…ij"
