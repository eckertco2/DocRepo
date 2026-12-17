"""A file dragged out of DocRepo (release 5.243, the design workspace's ``docs/mods/group-b-2026-12-03-plan.md``, decision
1081), driven offscreen over the sample data: a press on a file's link on a task's page or in a work window's Files or At hand, or on
a file's row in Find files and file search, and a move past the drag distance, start one drag offering the copy action
only, carrying the file (a local URL), the folder or the link's address; a click still shows, a short move doesn't drag,
and the release after a drag opens nothing. What doesn't drag (a task's link, an email row, a file that isn't there), the
window a drag came from not taking it back, and a Today row taking it as a file from File Explorer. ``file_drag.run`` is
replaced by one that keeps the drag, so no drag waits for a drop; ``reveal`` and ``link_starter`` are replaced too, so
nothing opens. The files and addresses are made up."""
from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from datetime import date, datetime  # noqa: E402
from pathlib import Path  # noqa: E402
from types import SimpleNamespace  # noqa: E402

import pytest  # noqa: E402
from PySide6.QtCore import QEvent, QMimeData, QPoint, QPointF, QRectF, Qt, QUrl  # noqa: E402
from PySide6.QtGui import QDragEnterEvent, QDragMoveEvent, QDropEvent, QMouseEvent, QTextCursor  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from docrepo import captures, edits, pins  # noqa: E402
from docrepo.config import Settings  # noqa: E402
from docrepo.model import Model  # noqa: E402
from docrepo.overview import Record  # noqa: E402
from docrepo.save import CaptureDraft, FileRow, save_capture  # noqa: E402
from docrepo.ui import file_drag  # noqa: E402
from docrepo.ui import workspace as workspace_ui  # noqa: E402
from docrepo.ui.browse_window import BrowseWindow  # noqa: E402
from docrepo.ui.capture_window import CaptureWindow  # noqa: E402
from docrepo.ui.context import AppContext  # noqa: E402
from docrepo.ui.file_search import FileSearch  # noqa: E402
from docrepo.ui.result_list import ResultList, Row  # noqa: E402
from docrepo.ui.tree_view import KEY_ROLE  # noqa: E402

BEFORE = datetime(2026, 11, 2, 9, 30)
NOW = datetime(2026, 11, 9, 10, 0)
PROJECT, INSTALLATION, RIGGING = "T000001", "T000008", "T000012"
BOOKING = "https://crane.example.com/booking"
LEFT, NONE = Qt.MouseButton.LeftButton, Qt.MouseButton.NoButton
DROP_ACTIONS = Qt.DropAction.CopyAction | Qt.DropAction.MoveAction  # what File Explorer offers; DocRepo offers less


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def ctx(qapp, sample_root):
    conn, root, fs = sample_root
    return AppContext(conn, root, fs, Settings(me="P001"), notify=lambda *_: None, now=lambda: NOW)


@pytest.fixture
def browse(ctx):
    capture = CaptureWindow(ctx)
    w = BrowseWindow(ctx, capture)
    w.confirm = lambda title, text: True
    w.handed, w.revealed = [], []
    w.link_starter = w.handed.append  # no browser
    w.reveal = lambda path: w.revealed.append(Path(path)) or True  # no File Explorer
    w.show_browse()
    w.resize(1440, 900)
    yield w
    for view in list(w.task_views.values()):
        view.close()
    for win in list(w.work_windows.values()):
        win.close()  # its notes saved
    capture._items_timer.stop()
    capture.hide()
    if capture.pin_window is not None:
        capture.pin_window.hide()
        capture.pin_window.deleteLater()
    capture.deleteLater()
    w.deleteLater()


@pytest.fixture
def dragged(monkeypatch) -> list:
    """Each drag started, kept (with its data) and let go at once: no drag waits for a drop."""
    kept: list = []
    monkeypatch.setattr(file_drag, "run", kept.append)
    return kept


def settle() -> None:
    for _ in range(6):
        QApplication.processEvents()


# ---- the data ----
def a_file(tmp_path: Path, name: str, text: str = "made up") -> Path:
    path = tmp_path / "share" / name
    path.parent.mkdir(exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def on_task(ctx, task: str, row: FileRow) -> str:
    """A file, folder or link put on a task a week before, with no window: its document."""
    r = save_capture(ctx.conn, ctx.data_root, ctx.fs, ctx.settings, CaptureDraft(task=task, files=[row]), BEFORE)
    return Model(ctx.conn).captures[r.capture_id].documents[0].document


def saved_on(ctx, tmp_path: Path, task: str, name: str):
    """A file saved on a task (its copy in the task's Files), and its original."""
    original = a_file(tmp_path, name)
    doc = on_task(ctx, task, FileRow(name, str(original), "Lifts for the fan deck.", save_a_copy=True))
    return next(f for f in Model(ctx.conn).copies if f.task == task and f.document == doc), original


def saved_path(ctx, f) -> Path:
    return ctx.data_root / "Tasks" / f.task / "Files" / (captures.OLD_VERSIONS if f.old else "") / f.name


def listing(root: Path) -> dict[str, tuple[int, int]]:
    """Every file in the data root, with its size and time (not SQLite's own journal files, which a read may touch)."""
    return {str(p.relative_to(root)): (p.stat().st_size, p.stat().st_mtime_ns) for p in root.rglob("*")
            if p.is_file() and not p.name.endswith(("-shm", "-wal"))}


# ---- the mouse ----
def mouse(widget, kind: QEvent.Type, at: QPoint, button: Qt.MouseButton, buttons) -> None:
    event = QMouseEvent(kind, QPointF(at), QPointF(widget.mapToGlobal(at)), button, buttons, Qt.KeyboardModifier.NoModifier)
    QApplication.sendEvent(widget, event)


def press(widget, at: QPoint) -> None:
    mouse(widget, QEvent.Type.MouseButtonPress, at, LEFT, LEFT)


def move(widget, at: QPoint) -> None:
    mouse(widget, QEvent.Type.MouseMove, at, NONE, LEFT)


def release(widget, at: QPoint) -> None:
    mouse(widget, QEvent.Type.MouseButtonRelease, at, LEFT, NONE)


def far(at: QPoint, extra: int = 4) -> QPoint:
    return QPoint(at.x() + QApplication.startDragDistance() + extra, at.y())


def drag(widget, at: QPoint, to: QPoint | None = None) -> QPoint:
    """A press at ``at``, a move past the drag distance and a release: where it was let go."""
    to = to or far(at)
    press(widget, at)
    move(widget, to)
    release(widget, to)
    return to


# ---- a page's links ----
def spot(view, href: str) -> QPoint | None:
    """Where ``href``'s link is on ``view``, in its viewport's coordinates, or None."""
    doc = view.document()
    block = doc.begin()
    while block.isValid():
        it = block.begin()
        while not it.atEnd():
            frag = it.fragment()
            if frag.isValid() and frag.charFormat().anchorHref() == href:
                c = QTextCursor(doc)
                c.setPosition(frag.position() + frag.length() // 2)
                r = view.cursorRect(c)
                at = QPoint(r.center().x() + 1, r.center().y())
                if view.anchorAt(at) == href:
                    return at
            it += 1
        block = block.next()
    return None


def page_link(browse, task: str, href: str):
    """The task's page, every group open, and the view and spot of ``href``'s link on it."""
    browse.refresh()
    browse.go_task(task)
    settle()
    for g in browse.task_pane.header.groups.values():
        g.set_open(True)
    settle()
    for view in [browse.page, *browse.task_pane.views()]:
        if view.isVisible():
            at = spot(view, href)
            if at is not None:
                return view, at
    raise AssertionError(f"{href} isn't on {task}'s page")


def the_file(mime: QMimeData) -> Path:
    assert mime.hasUrls() and len(mime.urls()) == 1 and mime.urls()[0].isLocalFile()
    return Path(mime.urls()[0].toLocalFile())


# ---- a task's page (decision 1081) ----
def test_a_saved_file_link_drags_its_file(browse, ctx, tmp_path, dragged):
    assert file_drag.ACTIONS == Qt.DropAction.CopyAction  # never a move, so Shift can't make one
    f, original = saved_on(ctx, tmp_path, RIGGING, "Pump curve.txt")
    view, at = page_link(browse, RIGGING, f"show:copy:{f.id}")
    clicked: list[str] = []
    view.anchorClicked.connect(lambda url: clicked.append(url.toString()))
    before = listing(ctx.data_root)
    drag(view.viewport(), at)
    assert len(dragged) == 1 and dragged[0].source() is view
    mime = dragged[0].mimeData()
    assert the_file(mime) == saved_path(ctx, f) and not mime.hasFormat("text/plain")  # a file, as File Explorer drags one
    assert file_drag.came_from(mime) == ""  # a page's drag isn't marked: nothing on the page takes it back
    assert clicked == [] and browse.revealed == []
    assert listing(ctx.data_root) == before  # nothing written, moved or deleted
    assert saved_path(ctx, f).exists() and original.exists()


def test_the_copy_action_is_all_a_drag_offers():
    offered: list = []
    file_drag._exec(SimpleNamespace(exec=lambda *a: offered.append(a)))
    assert offered == [(Qt.DropAction.CopyAction, Qt.DropAction.CopyAction)]


def test_a_click_still_shows_it(browse, ctx, tmp_path, dragged):
    f, _original = saved_on(ctx, tmp_path, RIGGING, "Pump curve.txt")
    view, at = page_link(browse, RIGGING, f"show:copy:{f.id}")
    clicked: list[str] = []
    view.anchorClicked.connect(lambda url: clicked.append(url.toString()))
    press(view.viewport(), at)
    release(view.viewport(), at)
    assert dragged == [] and clicked == [f"show:copy:{f.id}"]
    assert browse.revealed == [saved_path(ctx, f)]


def test_a_short_move_doesnt_drag(browse, ctx, tmp_path, dragged):
    f, _original = saved_on(ctx, tmp_path, RIGGING, "Pump curve.txt")
    view, at = page_link(browse, RIGGING, f"show:copy:{f.id}")
    near = QPoint(at.x() + QApplication.startDragDistance() - 1, at.y())
    press(view.viewport(), at)
    move(view.viewport(), near)
    release(view.viewport(), near)
    assert dragged == []


def test_no_click_after_a_drag(browse, ctx, tmp_path, dragged):
    f, _original = saved_on(ctx, tmp_path, RIGGING, "Pump curve.txt")
    view, at = page_link(browse, RIGGING, f"show:copy:{f.id}")
    clicked: list[str] = []
    view.anchorClicked.connect(lambda url: clicked.append(url.toString()))
    press(view.viewport(), at)
    move(view.viewport(), far(at))
    release(view.viewport(), at)  # let go back over the link: its release opens nothing
    assert len(dragged) == 1 and clicked == [] and browse.revealed == []
    press(view.viewport(), at)  # the next click shows it, as ever
    release(view.viewport(), at)
    assert clicked == [f"show:copy:{f.id}"] and len(dragged) == 1


def test_a_link_drags_its_address(browse, ctx, dragged):
    doc = on_task(ctx, RIGGING, FileRow("Crane booking form", BOOKING, "Books the crane."))
    view, at = page_link(browse, RIGGING, f"opendoc:{doc}")
    drag(view.viewport(), at)
    assert len(dragged) == 1
    mime = dragged[0].mimeData()
    assert mime.urls() == [QUrl(BOOKING)] and mime.text() == BOOKING
    assert browse.handed == []  # not opened in the browser


def test_a_folder_drags_itself(browse, ctx, tmp_path, dragged):
    folder = tmp_path / "Drawings"
    folder.mkdir()
    doc = on_task(ctx, RIGGING, FileRow("Drawings", str(folder) + "\\", "The drawings."))
    view, at = page_link(browse, RIGGING, f"opendoc:{doc}")
    drag(view.viewport(), at)
    assert len(dragged) == 1
    mime = dragged[0].mimeData()
    assert the_file(mime) == folder and not mime.urls()[0].toLocalFile().endswith(("/", "\\")) and not mime.hasFormat("text/plain")
    assert browse.revealed == []


def test_a_missing_saved_file_doesnt_drag(browse, ctx, tmp_path, dragged):
    f, _original = saved_on(ctx, tmp_path, RIGGING, "Pump curve.txt")
    old = captures.add_saved_copy(ctx.conn, task=RIGGING, name="Pump curve (replaced 2026-11-05).txt", document=f.document, old=True)
    gone = ctx.data_root / "Tasks" / RIGGING / "Files" / captures.OLD_VERSIONS / "Pump curve (replaced 2026-11-05).txt"
    assert not gone.exists()  # its record, and no file
    # Since release 5.278 an old version folds under its file (decision 1321), on the task page with no row of its own: its
    # row is the work window's Files', unfolded under its file.
    w = workspace_of(browse, RIGGING)
    file_spot(w, f.id)
    tree = w.files.tree
    head = next(i for i in tree.items() if (r := tree.row_of(i)) is not None and r.copy == f.id)
    head.setExpanded(True)
    settle()
    item = next(i for i in tree.items() if (r := tree.row_of(i)) is not None and r.copy == old)
    assert item.parent() is head
    tree.scrollToItem(item)
    settle()
    before = listing(ctx.data_root)
    drag(tree.viewport(), tree.visualItemRect(item).center())
    assert dragged == [] and listing(ctx.data_root) == before and saved_path(ctx, f).exists()
    drag(tree.viewport(), tree.visualItemRect(head).center())  # its file, there, drags
    assert len(dragged) == 1 and the_file(dragged[0].mimeData()) == saved_path(ctx, f)


def test_a_task_link_doesnt_drag(browse, dragged):
    view, at = page_link(browse, INSTALLATION, f"task:{RIGGING}")
    view.textCursor().clearSelection()
    to = drag(view.viewport(), at, QPoint(at.x() + QApplication.startDragDistance() + 30, at.y()))
    assert dragged == []
    assert view.textCursor().hasSelection()  # the press selects text, as before
    assert to.x() > at.x()


# ---- Find files and file search ----
def find_files(browse, task: str):
    browse.refresh()
    browse.open_task_view(task)
    settle()
    return browse.task_views[task]


def row_spot(lst: ResultList, i: int) -> QPoint:
    """A spot on row ``i`` that's neither its state nor a quick action."""
    rect = lst.visualRect(lst.model_.index(i))
    at = QPoint(rect.left() + rect.width() // 3, rect.center().y())
    assert lst.delegate.action_at(lst.rows[i], rect, at) is None and lst.state_at(at) is None
    return at


def row_of(lst: ResultList, keep) -> int:
    return next(i for i, r in enumerate(lst.rows) if r.kind == "item" and r.record is not None and keep(r.record))


def test_find_files_drags_a_file_row(browse, ctx, tmp_path, dragged):
    f, _original = saved_on(ctx, tmp_path, RIGGING, "Pump curve.txt")
    v = find_files(browse, RIGGING)
    i = row_of(v.list, lambda r: r.kind == "file" and r.id == f.document)
    before = listing(ctx.data_root)
    drag(v.list.viewport(), row_spot(v.list, i))
    assert len(dragged) == 1 and dragged[0].source() is v.list
    mime = dragged[0].mimeData()
    assert the_file(mime) == saved_path(ctx, f) and file_drag.came_from(mime) == f"findfiles:{RIGGING}"
    assert listing(ctx.data_root) == before and saved_path(ctx, f).exists()
    assert not v.list._swallow_release  # its release was taken: the next click is a click


def test_an_email_row_doesnt_drag(browse, dragged):
    v = find_files(browse, PROJECT)
    for kind in ("email", "note", "task"):  # an email, a note and a subtask: none is a file
        v.set_kind(kind)
        settle()
        i = row_of(v.list, lambda r, k=kind: r.kind == k)
        drag(v.list.viewport(), row_spot(v.list, i))
    assert dragged == []


def test_a_missing_row_doesnt_drag(browse, ctx, tmp_path, dragged):
    f, _original = saved_on(ctx, tmp_path, RIGGING, "Pump curve.txt")
    v = find_files(browse, RIGGING)
    v.missing.add(f.document)  # as Open or Show found it gone
    v.refresh(keep=True)
    i = row_of(v.list, lambda r: r.kind == "file" and r.id == f.document)
    assert v.list.rows[i].missing
    drag(v.list.viewport(), row_spot(v.list, i))
    assert dragged == []


def test_a_state_circle_press_doesnt_drag(qapp, tmp_path, dragged):
    path = a_file(tmp_path, "Impeller datasheet rev B.pdf")
    task = Record("task", "T000008", "T000001", "2026-09-01 08:00:00", "Installation", state="In progress")
    pdf = Record("file", "D000001", "T000001", "2026-10-07 09:15:00", "Impeller datasheet rev B.pdf", type="pdf", source="Linked file",
                 path=str(path))
    lst = ResultList(date(2026, 10, 8))
    lst.resize(700, 600)
    lst.set_rows([Row("head", label="Files", count=1, fold="files"), Row("item", pdf), Row("item", task, subtask="Installation")], choose=1)
    lst.drag_out = lambda i: file_drag.file_mime(str(path))  # every row would drag: what a press is on decides
    lst.show()
    states: list[int] = []
    lst.state_clicked.connect(lambda i, _at: states.append(i))
    try:
        rect = lst.visualRect(lst.model_.index(2))
        circle = QRectF(lst.delegate.state_rect(lst.rows[2], rect)).center().toPoint()
        drag(lst.viewport(), circle)
        assert states == [2] and dragged == []
        r1 = lst.visualRect(lst.model_.index(1))
        quick = QPoint(r1.right() - 12 - 28 * 3 + 14, r1.center().y())  # the chosen row's Open
        assert lst.delegate.action_at(lst.rows[1], r1, quick) == "open"
        drag(lst.viewport(), quick)
        assert dragged == []
        drag(lst.viewport(), row_spot(lst, 2))  # the same task row, off its state: it drags
        assert len(dragged) == 1 and the_file(dragged[0].mimeData()) == path
    finally:
        lst.hide()
        lst.deleteLater()
        QApplication.processEvents()


def test_file_search_drags_a_file_row(browse, ctx, tmp_path, dragged):
    f, _original = saved_on(ctx, tmp_path, RIGGING, "Pump curve.txt")
    search = FileSearch(SimpleNamespace(ctx=ctx, browse=browse, show_browse=lambda: None))
    try:
        search.open_it(None)
        settle()
        i = row_of(search.list, lambda r: r.kind == "file" and r.id == f.document)
        drag(search.list.viewport(), row_spot(search.list, i))
        assert len(dragged) == 1
        mime = dragged[0].mimeData()
        assert the_file(mime) == saved_path(ctx, f) and file_drag.came_from(mime) == "filesearch"
    finally:
        search.hide()
        search.deleteLater()


# ---- the workspace ----
def workspace_of(browse, task: str):
    browse.refresh()
    workspace_ui.open_workspace(browse, task)
    settle()
    return workspace_ui.opened(browse)


def file_spot(w, copy_id: int) -> QPoint:
    """Where the saved file ``copy_id``'s row is on the work window's Files (release 5.275), in its table's viewport."""
    w.show_page("files")
    settle()
    tree = w.files.tree
    item = next(i for i in tree.items() if (r := tree.row_of(i)) is not None and r.copy == copy_id)
    tree.scrollToItem(item)
    settle()
    return tree.visualItemRect(item).center()


def test_the_work_windows_files_drag(browse, ctx, tmp_path, dragged):
    f, _original = saved_on(ctx, tmp_path, RIGGING, "Pump curve.txt")
    w = workspace_of(browse, RIGGING)
    tree = w.files.tree
    drag(tree.viewport(), file_spot(w, f.id))
    assert len(dragged) == 1 and dragged[0].source() is tree
    mime = dragged[0].mimeData()
    assert the_file(mime) == saved_path(ctx, f) and file_drag.came_from(mime) == f"workspace:{RIGGING}"
    assert browse.revealed == []


def test_at_hand_drags_a_pinned_file(browse, ctx, tmp_path, dragged):
    f, _original = saved_on(ctx, tmp_path, RIGGING, "Pump curve.txt")
    pins.set_pinned(browse.conn, RIGGING, f.document, True)
    w = workspace_of(browse, RIGGING)
    row = next(r for r in w.files.rows if r.copy == f.id)
    at = spot(w.at_hand, f"wsfile:{row.key}")
    assert at is not None
    drag(w.at_hand.viewport(), at)
    assert len(dragged) == 1 and dragged[0].source() is w.at_hand
    mime = dragged[0].mimeData()
    assert the_file(mime) == saved_path(ctx, f) and file_drag.came_from(mime) == f"workspace:{RIGGING}"


# ---- DocRepo's own targets ----
def send_drag(widget, mime: QMimeData, at: QPoint, drop: bool = True) -> tuple[QDragEnterEvent, QDropEvent | None]:
    """A drag coming onto ``widget`` at ``at``, moved there, and dropped when ``drop``."""
    keys = Qt.KeyboardModifier.NoModifier
    enter = QDragEnterEvent(at, DROP_ACTIONS, mime, LEFT, keys)
    QApplication.sendEvent(widget, enter)
    QApplication.sendEvent(widget, QDragMoveEvent(at, DROP_ACTIONS, mime, LEFT, keys))
    if not drop:
        return enter, None
    event = QDropEvent(QPointF(at), DROP_ACTIONS, mime, LEFT, keys)
    QApplication.sendEvent(widget, event)
    settle()
    return enter, event


def elsewhere(mime: QMimeData, key: str) -> QMimeData:
    """The same file, dragged out of another DocRepo window."""
    return file_drag.mark(file_drag.file_mime(str(the_file(mime))), key)


def test_find_files_ignores_its_own_drag(browse, ctx, tmp_path, dragged):
    f, _original = saved_on(ctx, tmp_path, RIGGING, "Pump curve.txt")
    v = find_files(browse, RIGGING)
    drag(v.list.viewport(), row_spot(v.list, row_of(v.list, lambda r: r.kind == "file" and r.id == f.document)))
    own = dragged[0].mimeData()
    at = QPoint(v.width() // 4, v.height() // 2)
    enter, drop = send_drag(v, own, at)
    assert not enter.isAccepted() and not drop.isAccepted() and not v.zones.isVisible()
    assert not browse.capture.isVisible()
    enter, drop = send_drag(v, elsewhere(own, f"findfiles:{INSTALLATION}"), at)  # another task's Find files: taken
    assert enter.isAccepted() and drop.isAccepted()
    capture = browse.capture
    assert capture.isVisible() and capture.task == RIGGING and capture.types == {"note"}
    assert [Path(e.row.path) for e in capture.files] == [saved_path(ctx, f)]


def test_the_drop_box_ignores_its_own_files(browse, ctx, tmp_path, dragged):
    f, _original = saved_on(ctx, tmp_path, RIGGING, "Pump curve.txt")
    w = workspace_of(browse, RIGGING)
    drag(w.files.tree.viewport(), file_spot(w, f.id))
    own = dragged[0].mimeData()
    box = w.drop_box
    enter, drop = send_drag(box, own, box.rect().center())
    assert not enter.isAccepted() and not drop.isAccepted()
    assert not box.zones.isVisible() and box.property("over") in (None, False)
    capture = browse.capture
    assert not (capture.pin_window is not None and capture.pin_window.isVisible())
    other = elsewhere(own, f"workspace:{INSTALLATION}")  # another work window's Files: taken, onto its zones
    enter, _none = send_drag(box, other, box.rect().center(), drop=False)
    assert enter.isAccepted() and box.zones.isVisible()
    zones = box.zones
    send_drag(zones, other, QPoint(zones.width() // 4, zones.height() // 2))  # the left half: Save in DocRepo
    settle()
    assert capture.pinned and capture.pin_window is not None and capture.pin_window.isVisible()
    assert capture.task == RIGGING and capture.types == {"note"}
    assert [(Path(e.row.path), e.switch.saved()) for e in capture.files] == [(saved_path(ctx, f), True)]


def test_a_drag_dropped_on_today_opens_an_update(browse, ctx, tmp_path, dragged):
    f, _original = saved_on(ctx, tmp_path, RIGGING, "Pump curve.txt")
    v = find_files(browse, RIGGING)
    drag(v.list.viewport(), row_spot(v.list, row_of(v.list, lambda r: r.kind == "file" and r.id == f.document)))
    mime = dragged[0].mimeData()
    assert file_drag.came_from(mime) == f"findfiles:{RIGGING}"  # its window stays open: the drag's data is its list's
    edits.add_to_today(ctx.conn, ctx.data_root, ctx.fs, INSTALLATION, "", NOW)
    browse.set_view("today")
    browse.refresh()
    settle()
    tree = browse.tree
    item = next(i for i in tree.items() if i.data(0, KEY_ROLE) == ("task", INSTALLATION))
    enter, drop = send_drag(tree.viewport(), mime, tree.visualItemRect(item).center())
    assert enter.isAccepted() and drop.isAccepted()
    capture = browse.capture
    assert capture.isVisible() and capture.task == INSTALLATION and capture.types == {"update"}
    assert [Path(e.row.path) for e in capture.files] == [saved_path(ctx, f)]


# ---- what each address carries ----
def test_what_each_address_carries(ctx, tmp_path):
    m = Model(ctx.conn)
    root = ctx.data_root
    link = file_drag.href_mime(m, root, "openurl:https%3A%2F%2Fcrane.example.com%2Fbooking", key="workspace:T000012")
    assert link.urls() == [QUrl(BOOKING)] and link.text() == BOOKING and file_drag.came_from(link) == "workspace:T000012"
    for href in ("openurl:https%3A%2F%2Fdana%3Asecret%40crane.example.com%2F", "openurl:mailto%3Adana%40example.com",
                 "openurl:file%3A%2F%2F%2FC%3A%2Fx.txt", f"task:{RIGGING}", "person:P001", "show:copy:99999", "doc:D999999",
                 "opendoc:D999999", "copyaddr:x", ""):
        assert file_drag.href_mime(m, root, href) is None, href
    assert file_drag.came_from(QMimeData()) == "" and file_drag.came_from(None) == ""
    email = Record("email", "C000003", PROJECT, "2026-10-07 09:15:00", "Crane booking", type="mail")
    assert file_drag.record_mime(email, root) is None
    there = a_file(tmp_path, "Lift plan.txt")
    linked = Record("file", "D000009", RIGGING, "2026-10-07 09:15:00", "Lift plan.txt", type="other", path=str(there))
    assert the_file(file_drag.record_mime(linked, root)) == there
    assert file_drag.record_mime(linked, root, missing=True) is None
    elsewhere_gone = Record("file", "D000010", RIGGING, "2026-10-07 09:15:00", "Gone.txt", type="other", path=str(tmp_path / "Gone.txt"))
    assert the_file(file_drag.record_mime(elsewhere_gone, root)) == tmp_path / "Gone.txt"  # not looked for: the target says
    in_root_gone = Record("file", "D000011", RIGGING, "2026-10-07 09:15:00", "Gone.txt", type="other",
                          path=str(root / "Tasks" / RIGGING / "Files" / "Gone.txt"))
    assert file_drag.record_mime(in_root_gone, root) is None  # one look in the data root
    web = Record("file", "D000012", RIGGING, "2026-10-07 09:15:00", "Crane booking form", type="link", path=BOOKING)
    assert file_drag.record_mime(web, root).text() == BOOKING
    assert file_drag._folder("C:\\") == "C:\\" and file_drag._folder("C:\\Drawings\\") == "C:\\Drawings"
