"""The picture beside the files on the work window's Files page (release 5.330, decisions 1622 and 1623), offscreen over the
made-up files of ``files_example`` and pictures drawn here: shown by its button and by V, fitted and never enlarged, its size
under it; Up and Down; other types; its width and state kept; folded in a narrow window; not in Find files. And the reads: a
corrupt, a missing, a mislabelled and a very big one said so, a pick made since dropping the one before, and a drive that never
answers holding up neither the window, its closing nor another drive's picture."""
from __future__ import annotations

import os
import struct
import subprocess
import sys
import threading
import time
import zlib
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest  # noqa: E402
from PySide6.QtCore import QEvent, Qt  # noqa: E402
from PySide6.QtGui import QColor, QImage  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402
from test_work_files_ui import choose, files_page, item_of, key, qapp, settle, setup  # noqa: E402, F401 - fixtures

from docrepo import file_list  # noqa: E402
from docrepo.ui import picture_panel as pp  # noqa: E402
from docrepo.ui import picture_read as pr  # noqa: E402
from files_example import doc, note  # noqa: E402

WIDE = 1700


def picture(path: Path, w: int, h: int, colour: str = "#3366aa") -> Path:
    image = QImage(w, h, QImage.Format.Format_RGB32)
    image.fill(QColor(colour))
    assert image.save(str(path)), path
    return path


@pytest.fixture
def pics(setup, tmp_path):  # noqa: F811
    """Four pictures linked on the crane's task: two that read, one corrupt, one missing."""
    browse, f = setup
    folder = tmp_path / "photos"
    folder.mkdir()
    picture(folder / "lift wide.png", 1600, 800)
    picture(folder / "lift small.jpg", 60, 40)
    (folder / "lift broken.png").write_bytes(b"\x89PNG\r\n\x1a\n" + b"nothing like a picture")
    capture = note(browse.conn, f.work.crane, "2026-10-06 09:00:00", "The lift, photographed")
    for name in ("lift wide.png", "lift small.jpg", "lift broken.png", "lift gone.png"):
        doc(browse.conn, capture, name, str(folder / name))
    browse.conn.commit()
    browse.read_again()
    return browse, f, folder


def until(ok, seconds: float = 5.0) -> None:
    end = time.monotonic() + seconds
    while not ok():
        assert time.monotonic() < end, "it never came"
        settle()
        time.sleep(0.005)


def opened(browse, task_id: str, width: int = WIDE):
    page = files_page(browse, task_id, width)
    if not page.preview.on:
        page.preview.button.click()
    settle()
    return page, page.preview


def shown(panel) -> bool:
    return panel.view.image is not None or panel.view.words not in ("", pp.READING, pp.NOTHING, pp.ONLY_PICTURES)


# ---- the panel (1622) ----
def test_the_button_and_v_show_it_and_its_state_is_kept(pics):
    browse, f, _ = pics
    page = files_page(browse, f.work.crane, WIDE)
    panel = page.preview
    assert panel.isHidden() and not panel.button.isChecked()  # off until it's asked for
    choose(page, "lift wide.png")
    key(page.tree, Qt.Key.Key_V)
    until(lambda: panel.view.image is not None)
    assert panel.button.isChecked() and panel.name.text() == "lift wide.png" and panel.facts.text() == "1,600 × 800 px"
    assert pp.read_state(browse.conn) == (True, pp.WIDTH)
    other = files_page(browse, f.work.rig, WIDE)  # another work window has it too
    assert not other.preview.isHidden() and other.preview.view.words in (pp.NOTHING, pp.ONLY_PICTURES)
    key(page.tree, Qt.Key.Key_V)
    assert panel.isHidden() and pp.read_state(browse.conn)[0] is False


def test_a_picture_is_fitted_and_never_enlarged(pics):
    browse, f, _ = pics
    page, panel = opened(browse, f.work.crane)
    choose(page, "lift wide.png")
    until(lambda: panel.view.image is not None)
    at, scale = panel.view.place(), panel.view.devicePixelRatioF()
    assert abs(at.width() / at.height() - 2) < 0.05 and at.width() <= panel.view.width() and at.height() <= panel.view.height()
    assert panel.view.image.width() <= panel.view.width() * scale + 1  # read no larger than it's shown
    choose(page, "lift small.jpg")
    until(lambda: panel.facts.text() == "60 × 40 px")
    at = panel.view.place()
    assert (round(at.width() * scale), round(at.height() * scale)) == (60, 40)


def test_other_types_say_only_pictures_are_previewed_and_are_never_read(pics):
    browse, f, _ = pics
    page, panel = opened(browse, f.work.crane)
    panel.reads.reader = lambda *_a: pytest.fail("a file that isn't a picture was read")
    choose(page, "Weld map.xlsx")
    until(lambda: panel.view.words == pp.ONLY_PICTURES)
    assert panel.name.text() == "" and not panel.reads.waiting()


def test_up_and_down_show_each_file_and_in_the_panel_go_from_picture_to_picture(pics):
    browse, f, _ = pics
    page, panel = opened(browse, f.work.crane)
    order = [r.name for i in page.tree.items() if (r := page.tree.row_of(i)) is not None and r.type == "picture"]
    assert len(order) == 4
    choose(page, order[0])
    page.tree.setFocus()
    QTest.keyClick(page.tree, Qt.Key.Key_Down)
    until(lambda: panel.name.text() == order[1])
    page.set_group("none")
    page.set_sort("name")  # the pictures among other files now
    settle()
    choose(page, "Weld map.xlsx")
    panel.view.setFocus()
    before = page.tree.row_of(page.tree.currentItem()).name
    key(panel.view, Qt.Key.Key_Up)
    until(lambda: panel.name.text() != "")
    names = [r.name for i in page.tree.items() if (r := page.tree.row_of(i)) is not None and r.type == "picture"]
    assert before == "Weld map.xlsx" and page.tree.row_of(page.tree.currentItem()).name == names[-1]
    for name in names[-2::-1]:
        key(panel.view, Qt.Key.Key_Up)
        assert page.tree.row_of(page.tree.currentItem()).name == name
    key(panel.view, Qt.Key.Key_Up)  # the first: it stays
    assert page.tree.row_of(page.tree.currentItem()).name == names[0]


def test_its_width_is_kept_and_the_table_keeps_its_room(pics):
    browse, f, _ = pics
    page, panel = opened(browse, f.work.crane)
    total = panel.split.width()
    panel.split.setSizes([total - 300, 300])
    panel._dragged()
    panel._keep_state()
    assert abs(pp.read_state(browse.conn)[1] - 300) < 10
    panel.split.setSizes([100, total - 100])  # dragged over the table: stopped at its least
    panel._dragged()
    assert panel.split.sizes()[0] >= pp.TABLE_LEAST - 2


def test_it_folds_away_in_a_narrow_window_and_comes_back(pics):
    browse, f, _ = pics
    page, panel = opened(browse, f.work.crane)
    win = browse.work_windows[f.work.crane]
    panel.split.resize(pp.TABLE_LEAST + 60, 500)
    panel.fit()
    assert panel.isHidden() and panel.on and panel.button.isChecked()
    win.resize(WIDE + 40, 900)
    settle()
    panel.fit()
    assert not panel.isHidden()


def test_find_files_has_no_panel(setup):  # noqa: F811
    browse, f = setup
    page = files_page(browse, f.work.crane)
    assert page.preview is not None
    browse.open_task_view(f.work.crane, None)
    found = browse.task_views[f.work.crane]
    settle()
    pages = [p for p in found.findChildren(type(page))]
    assert pages and all(p.preview is None for p in pages)
    key(pages[0].tree, Qt.Key.Key_V)  # nothing happens
    found.close()


# ---- the reads (1623) ----
@pytest.mark.parametrize(("name", "words"), [("lift broken.png", pr.UNREADABLE), ("lift gone.png", pr.MISSING)])
def test_a_picture_that_cant_be_read_says_so(pics, name, words):
    browse, f, _ = pics
    page, panel = opened(browse, f.work.crane)
    choose(page, name)
    until(lambda: panel.view.words == words)
    assert panel.view.image is None and panel.name.text() == name


def test_the_formats_are_told_by_the_files_own_bytes(tmp_path):
    for ext in ("png", "jpg", "bmp", "tif"):
        got = pr.read(picture(tmp_path / f"a.{ext}", 40, 20), (20, 20))
        assert got.size == (40, 20) and (got.image.width(), got.image.height()) == (20, 10), ext
    gif = tmp_path / "a.gif"
    gif.write_bytes(b"GIF89a\x01\x00\x01\x00\x80\x00\x00\x00\x00\x00\xff\xff\xff,\x00\x00\x00\x00\x01\x00\x01\x00\x00\x02\x02D\x01\x00;")
    assert pr.read(gif, (20, 20)).size == (1, 1)
    odd = tmp_path / "jpeg inside.png"
    odd.write_bytes((tmp_path / "a.jpg").read_bytes())
    assert pr.read(odd, (20, 20)).size == (40, 20)
    svg = tmp_path / "drawing.png"
    svg.write_text('<svg xmlns="http://www.w3.org/2000/svg" width="9" height="9"/>', encoding="utf-8")
    assert pr.read(svg, (20, 20)).problem == pr.OTHER_KIND
    empty = tmp_path / "empty.png"
    empty.write_bytes(b"")
    assert pr.read(empty, (20, 20)).problem == pr.UNREADABLE
    assert pr.read(tmp_path, (20, 20)).problem == pr.MISSING  # a folder


def png_header(w: int, h: int) -> bytes:
    """A PNG that says it's ``w`` by ``h`` and holds almost nothing: what a decompression bomb is."""
    def chunk(kind: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(b"\0" * 100)) + chunk(b"IEND", b""))


def test_one_too_big_isnt_read(tmp_path, monkeypatch):
    for w, h in ((60000, 60000), (16000, 14000)):  # over the pixels, then over Qt's own limit
        bomb = tmp_path / f"{w}.png"
        bomb.write_bytes(png_header(w, h))
        began = time.monotonic()
        got = pr.read(bomb, (300, 300))
        assert got.image is None and got.problem == pr.TOO_BIG and got.size == (w, h) and time.monotonic() - began < 2
    small = picture(tmp_path / "small.png", 40, 20)
    monkeypatch.setattr(pr, "MAX_BYTES", 10)
    assert pr.read(small, (20, 20)).problem == pr.OVER and "60 MB" in pr.OVER
    monkeypatch.setattr(pr, "MAX_BYTES", small.stat().st_size - 1)
    monkeypatch.setattr(type(small), "stat", lambda self, **k: os.stat_result((0,) * 10))  # it grew after it was asked
    assert pr.read(small, (20, 20)).problem == pr.OVER
    assert pr.QImageReader.allocationLimit() == 256  # Qt's own, for the whole program


def test_nothing_is_written_beside_the_pictures(pics):
    browse, f, folder = pics
    before = {p.name: p.stat().st_mtime_ns for p in folder.iterdir()}
    page, panel = opened(browse, f.work.crane)
    choose(page, "lift wide.png")
    until(lambda: panel.view.image is not None)
    assert {p.name: p.stat().st_mtime_ns for p in folder.iterdir()} == before


def test_a_pick_made_since_drops_the_read_before_it(pics):
    browse, f, _ = pics
    page, panel = opened(browse, f.work.crane)
    let_go = threading.Event()

    def reader(path, *a):
        if path.name == "lift wide.png":
            let_go.wait(10)
        return pr.read(path, *a)

    panel.reads.reader = reader
    choose(page, "lift wide.png")
    until(panel.reads.waiting)
    choose(page, "lift small.jpg")
    until(lambda: panel.view.image is not None)
    let_go.set()
    for _ in range(20):
        settle()
        time.sleep(0.01)
    assert panel.name.text() == "lift small.jpg" and panel.view.own == (60, 40)


def test_a_drive_that_never_answers_holds_up_nothing(pics, monkeypatch):
    browse, f, _ = pics
    page, panel = opened(browse, f.work.crane)
    let_go = threading.Event()
    monkeypatch.setattr(pr, "SLOW", 0.1)
    monkeypatch.setattr(pr, "place_of", lambda path: "dead" if path.name != "lift small.jpg" else "alive")
    ran = []

    def reader(path, *a):
        ran.append(path.name)
        if path.name != "lift small.jpg":
            let_go.wait(30)
        return pr.read(path, *a)

    panel.reads.reader = reader
    try:
        for _ in range(3):  # more picks than the share may have reads
            for name in ("lift wide.png", "lift broken.png"):
                choose(page, name)
                until(lambda name=name: panel.name.text() == name)
                began = time.monotonic()
                settle()
                assert time.monotonic() - began < 1
                until(lambda: panel.view.words == pr.NO_ANSWER)
        assert ran.count("lift wide.png") + ran.count("lift broken.png") == pr.PER_PLACE
        choose(page, "lift small.jpg")  # on another drive: read at once
        until(lambda: panel.view.own == (60, 40), 2)
        choose(page, "lift wide.png")
        until(panel.reads.waiting)
        began = time.monotonic()
        browse.work_windows[f.work.crane].close()
        settle()
        assert time.monotonic() - began < 2
        assert all(t.daemon for t in threading.enumerate() if t.name == "picture")
    finally:
        let_go.set()


def test_the_window_stays_quick_while_a_very_large_picture_is_read(pics, tmp_path):
    browse, f, folder = pics
    picture(folder / "lift wide.png", 9000, 6000)
    page, panel = opened(browse, f.work.crane)
    choose(page, "lift wide.png")
    worst, last, end = 0.0, time.monotonic(), time.monotonic() + 20
    until(panel.reads.waiting)
    last = time.monotonic()
    while panel.view.image is None:
        settle()
        now = time.monotonic()
        worst, last = max(worst, now - last), now
        assert now < end
    assert worst < 0.25 and panel.facts.text() == "9,000 × 6,000 px"


def test_a_phones_photo_is_turned_the_right_way_up(tmp_path):
    plain = picture(tmp_path / "a.jpg", 400, 200).read_bytes()
    exif = b"Exif\0\0MM\0*\0\0\0\x08\0\x01\x01\x12\0\x03\0\0\0\x01\0\x06\0\0\0\0\0\0"  # turned a quarter
    turned = tmp_path / "turned.jpg"
    turned.write_bytes(plain[:2] + b"\xff\xe1" + struct.pack(">H", len(exif) + 2) + exif + plain[2:])
    got = pr.read(turned, (100, 100))
    assert got.size == (200, 400) and (got.image.width(), got.image.height()) == (50, 100)


def test_the_rows_kinds_are_the_tables(pics):
    browse, f, _ = pics
    page = files_page(browse, f.work.crane)
    r = page.tree.row_of(item_of(page, "lift wide.png"))
    assert r.type == "picture" and r.chip == file_list.KIND_OF["picture"]


# ---- a read made again, and a file that stalls ----
STALL = r"""
import _winapi, sys, time
pipe = _winapi.CreateNamedPipe(sys.argv[1], 3, 0, 1, 65536, 65536, 0, 0)
print("up", flush=True)
try:
    _winapi.ConnectNamedPipe(pipe, 0)
except OSError:
    pass
_winapi.WriteFile(pipe, b"\x89PNG\r\n\x1a\n" + b"x" * 8)
time.sleep(3)
"""


@pytest.mark.skipif(sys.platform != "win32", reason="a named pipe stands in for a share that stalls")
def test_a_file_that_stalls_partway_holds_its_own_thread_only():
    """The stall is in the file itself: its first bytes come, then nothing for three seconds. The window's thread goes on."""
    name = rf"\\.\pipe\docrepo-test-{os.getpid()}"
    server = subprocess.Popen([sys.executable, "-c", STALL, name], stdout=subprocess.PIPE)  # noqa: S603 - this test's own

    class Stalls(type(Path())):
        def stat(self, **_k):  # a pipe has none
            return os.stat(__file__)

    try:
        server.stdout.readline()
        got: list = []
        thread = threading.Thread(target=lambda: got.append(pr.read(Stalls(name), (800, 600))), daemon=True)
        worst, last = 0.0, time.monotonic()
        began = last
        thread.start()
        while thread.is_alive():
            time.sleep(0.001)
            now = time.monotonic()
            worst, last = max(worst, now - last), now
        assert time.monotonic() - began > 1.5, "it never stalled"
        assert worst < 0.5 and got[0].image is None
    finally:
        server.kill()
        server.wait()
        server.stdout.close()


def test_a_read_no_longer_wanted_stops_between_blocks(tmp_path, monkeypatch):
    monkeypatch.setattr(pr, "BLOCK", 100)
    path = tmp_path / "a.bmp"
    picture(path, 200, 200)
    asked = []

    def wanted() -> bool:
        asked.append(1)
        return len(asked) < 4

    got = pr.read(path, (50, 50), (), wanted)
    assert got == pr.Picture() and len(asked) < 10


def test_dropping_a_read_tells_its_thread(pics):
    browse, f, _ = pics
    page, panel = opened(browse, f.work.crane)
    seen, let_go = [], threading.Event()

    def reader(path, room, known, wanted):
        let_go.wait(10)
        seen.append(wanted())
        return pr.Picture()

    panel.reads.reader = reader
    choose(page, "lift wide.png")
    until(panel.reads.waiting)
    panel.reads.drop()
    let_go.set()
    until(lambda: seen)
    assert seen == [False]


def wider(panel) -> None:
    """The divider dragged so the picture on show is smaller than its room."""
    panel.split.setSizes([400, panel.split.width() - 400])
    panel._dragged()


def held_reads(panel):
    """Every read from now on waits for the event returned."""
    let_go = threading.Event()

    def reader(path, *a):
        let_go.wait(10)
        return pr.read(path, *a)

    panel.reads.reader = reader
    return let_go


def test_a_larger_read_thats_slow_or_fails_leaves_the_picture(pics, monkeypatch):
    browse, f, folder = pics
    page, panel = opened(browse, f.work.crane)
    choose(page, "lift wide.png")
    until(lambda: panel.view.image is not None)
    image, facts = panel.view.image, panel.facts.text()
    monkeypatch.setattr(pr, "SLOW", 0.05)
    let_go = held_reads(panel)
    wider(panel)
    until(lambda: panel.reads.waiting() and panel.reads._said_slow)
    settle()
    assert panel.view.image is image and panel.view.words == ""
    (folder / "lift wide.png").unlink()  # and then it can't be reached
    let_go.set()
    until(lambda: not panel.reads.waiting())
    settle()
    assert panel.view.image is image and panel.facts.text() == facts
    panel._read_larger()  # not asked for again and again
    assert not panel.reads.waiting()


def test_a_larger_read_cut_short_by_another_page_is_asked_for_again(pics):
    browse, f, _ = pics
    page, panel = opened(browse, f.work.crane)
    choose(page, "lift wide.png")
    until(lambda: panel.view.image is not None)
    small = panel.view.image.width()
    let_go = held_reads(panel)
    wider(panel)
    until(panel.reads.waiting)
    ws = browse.work_windows[f.work.crane].workspace
    ws.show_page("emails")
    settle()
    assert not panel.reads.waiting() and panel.view.image.width() == small
    let_go.set()
    ws.show_page("files")
    until(lambda: panel.view.image.width() > small)


def test_a_picture_changed_on_disk_is_read_again_when_the_window_is_in_front(pics, monkeypatch):
    browse, f, folder = pics
    page, panel = opened(browse, f.work.crane)
    choose(page, "lift small.jpg")
    until(lambda: panel.view.image is not None)
    win, first = page.window(), panel.view.image
    asked, real = [], Path.stat

    def stat(self, **k):
        if self.suffix == ".jpg":
            asked.append(threading.current_thread() is threading.main_thread())
        return real(self, **k)

    monkeypatch.setattr(Path, "stat", stat)

    def in_front() -> None:
        n = len(asked)
        QApplication.sendEvent(win, QEvent(QEvent.Type.WindowActivate))
        until(lambda: len(asked) > n and not panel.reads.waiting())
        settle()

    in_front()
    assert panel.view.image is first  # as it was: not read again
    picture(folder / "lift small.jpg", 80, 20, "#ff0000")
    in_front()
    assert panel.facts.text() == "80 × 20 px" and panel.view.image.pixelColor(5, 5).red() > 200
    assert not any(asked), "its time was asked for on the window's thread"


def test_no_path_is_asked_for_on_the_windows_thread(pics, monkeypatch):
    browse, f, _ = pics
    page, panel = opened(browse, f.work.crane)
    main, asked, real = threading.main_thread(), [], Path.stat

    def stat(self, **k):
        if threading.current_thread() is main:
            asked.append(self.name)
        return real(self, **k)

    monkeypatch.setattr(Path, "stat", stat)
    for name in ("lift wide.png", "lift gone.png", "lift small.jpg"):
        choose(page, name)
        until(lambda name=name: panel.name.text() == name and not panel.reads.waiting())
    assert not asked


def test_the_file_an_unfiled_capture_held_is_looked_for_on_the_reads_thread(pics, tmp_path):
    browse, f, _ = pics
    page, panel = opened(browse, f.work.crane)
    held, linked = picture(tmp_path / "held.png", 30, 10), picture(tmp_path / "linked.png", 90, 10)
    for paths, own in (([held, linked], (30, 10)), ([tmp_path / "none.png", linked], (90, 10))):
        got = []
        reads = pr.PictureReads(panel)
        reads.done.connect(got.append)
        reads.ask(paths, (100, 100))
        until(lambda got=got: got)
        assert got[0].size == own


def test_a_gifs_size_is_its_headers(tmp_path):
    gif = bytearray(b"GIF89a\x01\x00\x01\x00\x80\x00\x00\x00\x00\x00\xff\xff\xff,\x00\x00\x00\x00\x01\x00\x01\x00\x00\x02\x02D\x01\x00;")
    gif[6:10] = struct.pack("<HH", 500, 40)
    path = tmp_path / "a.gif"
    path.write_bytes(gif)
    assert pr.read(path, (100, 100)).size == (500, 40)
