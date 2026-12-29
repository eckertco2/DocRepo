"""A file dragged out as File Explorer drags it (release 5.321, the design workspace's
``docs/mods/email-notes-2026-12-28-plan.md``, decision 1582). The shell's data object is made for made-up files and read
directly, its formats listed from the object itself: never through the clipboard, and no drag is started. Offscreen, so
``shell_drag.available`` is False; the tests of ``file_drag.start`` turn it on with the one call that would start a real
drag (``do_drag``) replaced."""
from __future__ import annotations

import os
import sys
import threading
import time
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from types import SimpleNamespace  # noqa: E402

import pytest  # noqa: E402
from PySide6.QtCore import QEvent, QMimeData, QObject  # noqa: E402
from PySide6.QtWidgets import QApplication, QWidget  # noqa: E402

from docrepo.ui import file_drag, shell_drag  # noqa: E402

windows = pytest.mark.skipif(sys.platform != "win32" or shell_drag.pythoncom is None, reason="Windows' shell, through pywin32")
CF_TEXT, CF_UNICODETEXT, CF_HDROP = 1, 13, 15


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def widget(qapp):
    w = QWidget()
    w.show()
    yield w
    w.deleteLater()


@pytest.fixture
def ran(monkeypatch):
    """Drags the shell would have run, and Qt's, each kept and not started."""
    kept = SimpleNamespace(shell=[], qt=[], ends=True, down=True)

    def do_drag(obj, source):
        kept.shell.append(obj)
        source.QueryContinueDrag(0 if kept.ends else 1, 0)

    monkeypatch.setattr(shell_drag, "available", lambda: True)
    monkeypatch.setattr(shell_drag, "do_drag", do_drag)
    monkeypatch.setattr(shell_drag, "button_down", lambda: kept.down)
    monkeypatch.setattr(file_drag, "run", kept.qt.append)
    return kept


def formats(obj) -> dict[int, str]:
    """Every format the object offers, its number and (a registered one's) name."""
    import win32clipboard

    out = {}
    for fe in obj.EnumFormatEtc(shell_drag.pythoncom.DATADIR_GET):
        try:
            out[fe[0]] = win32clipboard.GetClipboardFormatName(fe[0])
        except Exception:  # noqa: BLE001 - one of Windows' own numbers has no name
            out[fe[0]] = ""
    return out


def read(obj, cf: int) -> bytes:
    p = shell_drag.pythoncom
    return obj.GetData((cf, None, p.DVASPECT_CONTENT, -1, p.TYMED_HGLOBAL)).data


@pytest.fixture
def study(tmp_path):
    path = tmp_path / "Lift study é.txt"
    path.write_text("made up", encoding="utf-8")
    return path


@windows
def test_the_object_offers_the_file_and_no_text(study):
    obj = shell_drag.data_object([str(study)])
    offered = formats(obj)
    assert CF_HDROP in offered and "Shell IDList Array" in offered.values() and "FileNameW" in offered.values()
    assert CF_UNICODETEXT not in offered and CF_TEXT not in offered
    for text in (CF_UNICODETEXT, CF_TEXT):
        with pytest.raises(shell_drag.pythoncom.com_error):
            read(obj, text)
    # CF_HDROP is a 20-byte head, then the paths in UTF-16, each ended by a zero
    assert read(obj, CF_HDROP)[20:].decode("utf-16-le").split("\0")[0].casefold() == os.path.realpath(study).casefold()


@windows
def test_a_folder_and_two_files_of_one_folder(study, tmp_path):
    other = tmp_path / "Photos"
    other.mkdir()
    assert CF_HDROP in formats(shell_drag.data_object([str(other)]))
    both = read(shell_drag.data_object([str(study), str(other)]), CF_HDROP)[20:].decode("utf-16-le")
    assert study.name in both and "Photos" in both
    inner = other / "P-204A.jpg"
    inner.write_bytes(b"made up")
    with pytest.raises(ValueError, match="one folder"):
        shell_drag.data_object([str(study), str(inner)])


@windows
def test_a_folder_that_changes_between_two_looks_is_still_one(study, tmp_path, monkeypatch):
    """The shell's name for a folder holds the time it last changed: seen on this test's neighbour, now and then."""
    other = tmp_path / "Photos"
    other.mkdir()
    real = shell_drag.parse

    def later(path):
        item = real(path)
        if path == str(other):  # the folder both are in, changed since the first look
            home = bytearray(item[-2])
            home[6] ^= 2  # the low byte of its time
            item = [*item[:-2], bytes(home), item[-1]]
        return item

    monkeypatch.setattr(shell_drag, "parse", later)
    both = read(shell_drag.data_object([str(study), str(other)]), CF_HDROP)[20:].decode("utf-16-le")
    assert study.name in both and "Photos" in both


@windows
def test_docrepos_mark_is_on_it_and_reads_back(study):
    import win32clipboard

    obj = shell_drag.data_object([str(study)], {file_drag.FROM: b"workspace:T000008"})
    assert file_drag.FROM in formats(obj).values()
    raw = read(obj, win32clipboard.RegisterClipboardFormat(file_drag.FROM))
    mime = QMimeData()
    mime.setData(file_drag.FROM, raw)  # as Qt hands a drop's bytes over, the shell's zero after them
    assert file_drag.came_from(mime) == "workspace:T000008"


@windows
def test_a_path_the_shell_doesnt_know_drags_through_qt(widget, ran, tmp_path):
    file_drag.start(widget, file_drag.file_mime(str(tmp_path / "gone.pdf")))
    assert not ran.shell and len(ran.qt) == 1 and ran.qt[0].mimeData().urls()[0].isLocalFile()


@windows
def test_a_file_goes_through_the_shell_with_its_mark(widget, ran, study):
    file_drag.start(widget, file_drag.mark(file_drag.file_mime(str(study)), "findfiles:T000008"))
    assert len(ran.shell) == 1 and not ran.qt
    assert file_drag.FROM in formats(ran.shell[0]).values() and CF_UNICODETEXT not in formats(ran.shell[0])


# ---- a server that doesn't answer ----
SERVER_FILE = r"\\files.example.com\Plant\Lift study é.pdf"


@pytest.fixture
def silent(monkeypatch):
    """A server that holds a parse until the test ends, and a short wait for it."""
    let_go, asked = threading.Event(), []

    def parse(path):
        asked.append((path, threading.current_thread() is threading.main_thread()))
        let_go.wait(20)
        raise OSError("made up")

    monkeypatch.setattr(shell_drag, "parse", parse)
    monkeypatch.setattr(shell_drag, "_asking", None)
    yield asked
    let_go.set()
    if shell_drag._asking is not None:
        shell_drag._asking.join(5)


@windows
def test_a_drag_never_waits_on_a_server_and_is_still_the_file_with_no_text(widget, ran, silent):
    began = time.perf_counter()
    file_drag.start(widget, file_drag.mark(file_drag.file_mime(SERVER_FILE), "workspace:T000008"))
    first = time.perf_counter() - began
    assert first < shell_drag.WAIT_S + 1 and silent == [(SERVER_FILE, False)]  # asked once, and not on the window's thread
    assert len(ran.shell) == 1 and not ran.qt
    offered = formats(ran.shell[0])
    assert CF_HDROP in offered and CF_UNICODETEXT not in offered and CF_TEXT not in offered and file_drag.FROM in offered.values()
    assert read(ran.shell[0], CF_HDROP)[20:].decode("utf-16-le").split("\0")[0] == SERVER_FILE
    began = time.perf_counter()
    file_drag.start(widget, file_drag.file_mime(SERVER_FILE))  # still not answering: not asked again, nor waited for
    assert time.perf_counter() - began < shell_drag.WAIT_S and len(silent) == 1 and len(ran.shell) == 2


@windows
def test_a_folder_or_a_mapped_drive_that_doesnt_answer_drags_through_qt(widget, ran, silent, monkeypatch):
    mime = file_drag._local(Path("C:/made up root"), "\\\\files.example.com\\Plant\\Photos\\", folder=True)
    file_drag.start(widget, mime)
    assert len(ran.qt) == 1 and not ran.shell
    monkeypatch.setattr(shell_drag, "on_network", lambda _p: True)
    file_drag.start(widget, file_drag.file_mime("C:/made up/study.pdf"))
    assert len(ran.qt) == 2 and not ran.shell


@windows
def test_a_server_that_answers_gives_the_real_item(study, monkeypatch):
    monkeypatch.setattr(shell_drag, "on_network", lambda _p: True)
    monkeypatch.setattr(shell_drag, "_asking", None)
    monkeypatch.setattr(shell_drag, "WAIT_S", 10)
    monkeypatch.setattr(shell_drag, "parse_unseen", lambda _p: pytest.fail("it answered"))
    obj = shell_drag.data_object([str(study)])
    assert study.name in read(obj, CF_HDROP)[20:].decode("utf-16-le") and shell_drag._asking is not None


@windows
def test_which_paths_are_on_the_network(monkeypatch):
    import win32file

    drives = {"C:": "\\Device\\HarddiskVolume3\0\0", "S:": "\\??\\C:\\Work\0\0", "M:": "\\Device\\LanmanRedirector\\;M:0001\\files\\Plant\0\0",
              "N:": "\\??\\UNC\\files\\Plant\0\0"}

    def query(letter):
        if letter not in drives:
            raise win32file.error(2, "QueryDosDevice", "made up")
        return drives[letter]

    monkeypatch.setattr(win32file, "QueryDosDevice", query)
    for path in ("C:\\a.txt", "S:\\a.txt", "\\\\?\\C:\\a.txt"):
        assert not shell_drag.on_network(path), path
    for path in ("M:\\a.txt", "N:\\a.txt", "Z:\\a.txt", SERVER_FILE, "\\\\?\\UNC\\files\\Plant\\a.txt"):
        assert shell_drag.on_network(path), path


@windows
def test_nothing_starts_once_the_button_is_up(widget, ran, study, tmp_path):
    ran.down = False
    file_drag.start(widget, file_drag.file_mime(str(study)))
    file_drag.start(widget, file_drag.file_mime(str(tmp_path / "gone.pdf")))  # nor Qt's drag in its place
    assert not ran.shell and not ran.qt


def test_a_link_still_drags_as_its_address(widget, ran):
    file_drag.start(widget, file_drag.link_mime("https://crane.example.com/booking"))
    assert not ran.shell and ran.qt[0].mimeData().text() == "https://crane.example.com/booking"


def test_nothing_goes_through_the_shell_offscreen(widget, study, monkeypatch):
    kept = []
    monkeypatch.setattr(file_drag, "run", kept.append)
    monkeypatch.setattr(shell_drag, "do_drag", lambda *a: pytest.fail("a real drag"))
    assert not shell_drag.available()
    file_drag.start(widget, file_drag.file_mime(str(study)))
    assert len(kept) == 1


class Releases(QObject):
    def __init__(self) -> None:
        super().__init__()
        self.seen = 0

    def eventFilter(self, _obj, event) -> bool:  # noqa: N802 - Qt's name
        self.seen += event.type() == QEvent.Type.MouseButtonRelease
        return False


@windows
def test_the_release_windows_kept_is_given_back_but_not_after_esc(widget, ran, study, qapp):
    heard = Releases()
    widget.windowHandle().installEventFilter(heard)
    file_drag.start(widget, file_drag.file_mime(str(study)))
    qapp.processEvents()
    assert heard.seen == 1
    ran.ends = False  # Esc: the button is still down, and its own release comes later
    file_drag.start(widget, file_drag.file_mime(str(study)))
    qapp.processEvents()
    assert heard.seen == 1 and len(ran.shell) == 2


@windows
def test_a_drag_that_fails_isnt_started_twice(widget, ran, study, monkeypatch):
    def fails(obj, source):
        raise OSError("made up")

    monkeypatch.setattr(shell_drag, "do_drag", fails)
    file_drag.start(widget, file_drag.file_mime(str(study)))
    assert not ran.qt


def test_what_ends_a_drag():
    s = shell_drag.DropSource()
    left, right = shell_drag.MK_LBUTTON, shell_drag.MK_RBUTTON
    assert s.QueryContinueDrag(0, left) == shell_drag.S_OK and not s.dropped
    assert s.QueryContinueDrag(1, left) == shell_drag.S_CANCEL and not s.dropped
    assert s.QueryContinueDrag(0, left | right) == shell_drag.S_CANCEL and not s.dropped
    assert s.GiveFeedback(1) == shell_drag.S_DEFAULT_CURSORS
    assert s.QueryContinueDrag(0, 0) == shell_drag.S_DROP and s.dropped


@windows
def test_the_numbers_are_windows_own():
    import winerror
    from win32com.shell import shellcon

    assert (shell_drag.S_DROP, shell_drag.S_CANCEL, shell_drag.S_DEFAULT_CURSORS) == (
        winerror.DRAGDROP_S_DROP, winerror.DRAGDROP_S_CANCEL, winerror.DRAGDROP_S_USEDEFAULTCURSORS)
    assert shell_drag.DROPEFFECT_COPY == shellcon.DROPEFFECT_COPY
