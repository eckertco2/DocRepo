"""A picture read for the panel beside the files (release 5.330, the design workspace's
``docs/mods/email-notes-2026-12-29-plan.md``, decision 1623): bounded, and never on the window's thread.

- **What's read** (``read``): PNG, JPG, GIF (its first frame), BMP and TIFF, told apart by the file's own first bytes, never its
  name, so nothing else (an SVG named .png) reaches Qt's readers. Python reads the file, a block at a time up to ``MAX_BYTES``,
  and ``QImageReader`` is given those bytes, never the path: it holds Python's lock while it asks a file its size, so a share
  that stalled partway through one would have held the whole of DocRepo. It reads the picture no larger than the room it's
  shown in, its orientation applied. One over ``MAX_BYTES`` or ``MAX_PIXELS``, or that needs more memory than Qt's own limit
  allows, isn't read: ``Picture.problem`` says so, as it does for one that's missing or can't be read.
- **Where** (``PictureReads``): each read has a daemon thread of its own, never Qt's shared pool, which waits for its threads
  when DocRepo quits. A thread can't be stopped while Windows waits for a drive that isn't answering, so nothing ever waits for
  one: the panel looks for the answer now and then, a pick made since leaves the read before it to end unheard, and at most
  ``PER_PLACE`` go at once to one drive or share, so a share that's down holds up its own files only.

Nothing is written, not even a thumbnail, and nothing is kept: a picture is read again each time it's picked."""
from __future__ import annotations

import logging
import threading
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path

from PySide6.QtCore import QBuffer, QByteArray, QIODevice, QObject, QSize, QTimer, Signal
from PySide6.QtGui import QImage, QImageIOHandler, QImageReader

log = logging.getLogger(__name__)
#: The largest file read, the block it's read in, and the most pixels. The memory a picture may take is Qt's own limit
#: (``QImageReader.allocationLimit``, 256 MB: about 64 million pixels), the whole program's, which is left alone.
MAX_BYTES, BLOCK, MAX_PIXELS = 60 * 1024 * 1024, 1024 * 1024, 400_000_000
#: A file as it was when it was read, its time and its size; () when it couldn't be asked.
Stamp = tuple[int, ...]
#: A file's first bytes, and the reader they're given to.
SIGNS: tuple[tuple[bytes, bytes], ...] = (
    (b"\x89PNG\r\n\x1a\n", b"png"), (b"\xff\xd8\xff", b"jpeg"), (b"GIF87a", b"gif"), (b"GIF89a", b"gif"), (b"BM", b"bmp"),
    (b"II*\x00", b"tiff"), (b"MM\x00*", b"tiff"))
#: How often the panel looks for the answer, and after how long it says the place isn't answering (ms, seconds).
LOOK_EVERY, SLOW = 30, 5.0
PER_PLACE = 3

MISSING = "It isn't there any more, or its folder can't be reached."
OVER = "It's over 60 MB, too big to preview. Enter opens it."
TOO_BIG = "It has too many pixels to preview. Enter opens it."
UNREADABLE = "It can't be read as a picture: it may be damaged. Enter opens it."
OTHER_KIND = "Only PNG, JPG, GIF, BMP and TIFF pictures are previewed. Enter opens it."
NO_ANSWER = "Its folder isn't answering. The picture comes when it does."


@dataclass(frozen=True)
class Picture:
    """What a read gave: the picture, no larger than the room asked for, and its own size in pixels; or why there's none."""

    image: QImage | None = None
    size: tuple[int, int] = (0, 0)
    problem: str = ""
    stamp: Stamp = ()
    #: The file is as it was: nothing was read.
    same: bool = False


def fitted(size: tuple[int, int], room: tuple[int, int]) -> tuple[int, int]:
    """``size`` fitted in ``room`` with its proportions kept, never past its own size."""
    w, h = size
    if w <= 0 or h <= 0:
        return 0, 0
    scale = min(1.0, max(1, room[0]) / w, max(1, room[1]) / h)
    return max(1, round(w * scale)), max(1, round(h * scale))


def _bytes(path: Path, wanted: Callable[[], bool]) -> bytearray | None:
    """The file's bytes, a block at a time, stopping when the picture is no longer wanted; None once it's over ``MAX_BYTES``.
    Python lets go of its lock for each block, so a share that stalls partway holds this thread only."""
    data = bytearray()
    with path.open("rb", buffering=0) as f:
        while wanted() and (block := f.read(BLOCK)):
            data += block
            if len(data) > MAX_BYTES:
                return None
    return data


def _own_size(reader: QImageReader, data: bytearray, kind: bytes) -> QSize:
    """The picture's size as its header gives it. A GIF's is read here: Qt goes through the whole of one to answer, and holds
    Python's lock as it does."""
    if kind == b"gif":
        return QSize(int.from_bytes(data[6:8], "little"), int.from_bytes(data[8:10], "little"))
    return reader.size()


def read(path: Path, room: tuple[int, int], known: Stamp = (), wanted: Callable[[], bool] = lambda: True) -> Picture:
    """The picture at ``path``, fitted in ``room`` (device pixels); ``same`` when the file is still as ``known`` says. Slow on
    a slow drive: only ever called off the window's thread. Qt never opens the file: it's given the bytes read."""
    try:
        st = path.stat()
        stamp = (st.st_mtime_ns, st.st_size)
        if known and stamp == known:
            return Picture(stamp=stamp, same=True)
        if st.st_size > MAX_BYTES:
            return Picture(problem=OVER, stamp=stamp)
        data = _bytes(path, wanted)
    except (OSError, ValueError):
        return Picture(problem=MISSING)
    if data is None:
        return Picture(problem=OVER, stamp=stamp)
    if not wanted():
        return Picture()  # nobody hears it
    kind = next((k for sign, k in SIGNS if data.startswith(sign)), None)
    if kind is None:
        return Picture(problem=OTHER_KIND if data else UNREADABLE, stamp=stamp)
    held = QBuffer()
    held.setData(QByteArray(data))
    del data[16:]  # Qt has its own copy
    held.open(QIODevice.OpenModeFlag.ReadOnly)
    reader = QImageReader(held, kind)
    reader.setAutoDetectImageFormat(False)  # that reader and no other
    reader.setAutoTransform(True)  # a phone's photo the right way up
    size = _own_size(reader, data, kind)
    if not size.isValid() or size.isEmpty():
        return Picture(problem=UNREADABLE, stamp=stamp)
    if size.width() * size.height() > MAX_PIXELS:
        return Picture(size=(size.width(), size.height()), problem=TOO_BIG, stamp=stamp)
    turned = kind != b"gif" and bool(reader.transformation() & QImageIOHandler.Transformation.TransformationRotate90)
    own = (size.height(), size.width()) if turned else (size.width(), size.height())
    w, h = fitted(own, room)
    if (w, h) != own:
        reader.setScaledSize(QSize(h, w) if turned else QSize(w, h))  # the size before it's turned
    image = reader.read()
    if image.isNull():
        limit = QImageReader.allocationLimit() * 1024 * 1024
        too_big = "allocation" in reader.errorString().lower() or 0 < limit < size.width() * size.height() * 4
        return Picture(size=own, problem=TOO_BIG if too_big else UNREADABLE, stamp=stamp)
    return Picture(image, own, stamp=stamp)


# ---- off the window's thread ----
@dataclass
class _Read:
    """One read under way: the drive or share it's on, whether it's still wanted, and its answer once it has one."""

    place: str
    wanted: bool = True
    answer: Picture | None = None


#: What reads a picture: ``read``, or a test's.
Reader = Callable[[Path, tuple[int, int], Stamp, Callable[[], bool]], Picture]
#: The reads under way for every window. Only the window's thread changes the list; a read's own thread only sets its answer
#: and moves its place on.
_under_way: list[_Read] = []


def _run(job: _Read, reader: Reader, paths: Sequence[Path], room: tuple[int, int], known: Stamp) -> None:
    try:
        path = paths[-1]
        for held in paths[:-1]:  # asked here, never on the window's thread
            if held.exists():
                path = held
                break
        job.place = place_of(path)
        job.answer = reader(path, room, known, lambda: job.wanted)
    except Exception as e:  # noqa: BLE001 - a picture that can't be read is said so in the panel
        log.warning("a picture couldn't be read: %s", type(e).__name__)
        job.answer = Picture(problem=UNREADABLE)


def place_of(path: Path) -> str:
    """The drive or share a path is on."""
    return (path.drive or path.anchor).casefold()


class PictureReads(QObject):
    """One panel's reads: ``ask`` for a picture and ``done`` brings it, or ``slow`` says its place isn't answering, and
    ``done`` may still come. Only the last one asked for is ever brought."""

    done = Signal(object)
    slow = Signal()

    def __init__(self, parent: QObject | None = None, reader: Reader | None = None) -> None:
        super().__init__(parent)
        self.reader = reader or read
        self._wanted: tuple[Sequence[Path], tuple[int, int], Stamp] | None = None  # asked for, and no thread free for it yet
        self._job: _Read | None = None
        self._asked = 0.0
        self._said_slow = False
        self._timer = QTimer(self, interval=LOOK_EVERY, timeout=self._look)

    def ask(self, paths: Sequence[Path], room: tuple[int, int], known: Stamp = ()) -> None:
        """Read the picture: at the first of ``paths`` that's there, else at the last. With ``known``, only if it's changed."""
        self._let_go()
        self._wanted = (paths, room, known)
        self._asked, self._said_slow = time.monotonic(), False
        self._start()
        self._timer.start()

    def drop(self) -> None:
        """Nothing is wanted any more: a read under way ends unheard."""
        self._let_go()
        self._wanted = None
        self._timer.stop()

    def _let_go(self) -> None:
        if self._job is not None:
            self._job.wanted = False
        self._job = None

    def waiting(self) -> bool:
        return self._timer.isActive()

    def _start(self) -> None:
        _under_way[:] = [j for j in _under_way if j.answer is None]
        paths, room, known = self._wanted
        place = place_of(paths[0])
        if sum(j.place == place for j in _under_way) >= PER_PLACE:
            return
        self._wanted, self._job = None, _Read(place)
        _under_way.append(self._job)
        threading.Thread(target=_run, args=(self._job, self.reader, paths, room, known), daemon=True, name="picture").start()

    def _look(self) -> None:
        if self._wanted is not None:
            self._start()
        job = self._job
        if job is not None and job.answer is not None:
            self.drop()
            self.done.emit(job.answer)
        elif not self._said_slow and time.monotonic() - self._asked > SLOW:
            self._said_slow = True
            self.slow.emit()
