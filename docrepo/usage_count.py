"""Counting which features are used, and for how long each kind of window is in front (release 5.322, the design workspace's
``docs/mods/email-notes-2026-12-28-plan.md``, decisions 1586 to 1588 and 1590). No Qt: ``ui/usage_watch.py`` listens to the
windows and calls this.

- **Only fixed names.** A count is kept under a feature, a window and a way that ``usage_names`` lists, checked as it's
  counted and again as it's written; anything else is "other". Nothing else about what was done is taken in.
- **One press, one count.** A press (``begin``) starts a gesture. Each feature is counted once in it, however many of the
  hooks hear it, with the way the gesture was made. What nothing recognised is kept back as "other", and counted only when
  the gesture ends with nothing else counted.
- **In memory, then daily totals.** ``flush`` appends what's new to ``FILE``, a row for each day, window, feature and way. A
  day may have several rows, which ``usage.totals`` adds up and ``tidy`` joins. There's no time of day in it.
- **Never in the way.** With no counter running (``active`` is None: the switch off, a test, a command) every call here does
  nothing, and a failure is swallowed after one line in the log."""
from __future__ import annotations

import logging
import re
import time as time_module
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

from docrepo import usage_names as names
from docrepo.safe_fs import SafeFS

log = logging.getLogger(__name__)

FILE = Path("System") / "logs" / "feature-usage.csv"
HEADER = "day,window,feature,how,count,minutes\n"
#: How long after a press a step still counts as reached by it, in seconds; later, its way is "other".
FRESH = 30
#: A press's window or view is counted only this soon after it, so one that opens by itself isn't.
OPENS = 10


@dataclass
class Gesture:
    """One press: how it was made, the window it was made in, and what's counted in it already."""

    how: str = names.OTHER
    window: str = names.OTHER
    at: float = 0.0
    counted: set[str] = field(default_factory=set)
    #: Something was pressed that the tables don't know, counted as "other" if nothing else is.
    unknown: bool = False


class Counter:
    """The counts since the last ``flush``. ``where`` says the kind of window in front."""

    def __init__(self, today: Callable[[], date], clock: Callable[[], float] = time_module.monotonic,
                 where: Callable[[], str] = lambda: names.OTHER) -> None:
        self.today, self.clock, self.where = today, clock, where
        #: (day, window, feature, how) to times used, and (day, window) to seconds in front.
        self.counts: dict[tuple[str, str, str, str], int] = {}
        self.seconds: dict[tuple[str, str], float] = {}
        self.gesture = Gesture(at=clock() - 2 * FRESH)
        self.view = ""
        self.logged = False

    # ---- a press ----
    def begin(self, how: str, window: str | None = None) -> None:
        self._end()
        self.gesture = Gesture(how, self.where() if window is None else window, self.clock())

    def _end(self) -> None:
        g = self.gesture
        if g.unknown and not g.counted:
            self._add(g.window, names.OTHER, g.how)
        g.unknown = False

    def fresh(self, within: float = FRESH) -> bool:
        return self.clock() - self.gesture.at <= within

    # ---- counting ----
    def count(self, feature: str) -> None:
        """One use of ``feature``, in the gesture under way, or by itself."""
        if not self.fresh():
            self._add(self.where(), feature, names.OTHER)
            return
        g = self.gesture
        if feature == names.OTHER:
            g.unknown = True
        elif feature not in g.counted:
            g.counted.add(feature)
            self._add(g.window, feature, g.how)

    def opened(self, feature: str) -> None:
        """A window or a view that came up: counted when the owner's press brought it, not when it came by itself."""
        if self.fresh(OPENS):
            self.count(feature)

    def skip(self, feature: str) -> None:
        """What the press under way brings up isn't a use of ``feature``: a pinned capture opened out again."""
        self.gesture.counted.add(feature)

    def show_view(self, view: str) -> None:
        """The browse window's view as it's drawn: counted when it's another one."""
        if view != self.view:
            self.view = view
            self.opened(names.VIEWS.get(view, names.OTHER))

    def _add(self, window: str, feature: str, how: str) -> None:
        key = (self.today().isoformat(), _listed(window, names.WINDOWS), _listed(feature, names.FEATURES), _listed(how, names.HOWS))
        self.counts[key] = self.counts.get(key, 0) + 1

    def in_front(self, window: str, seconds: float) -> None:
        key = (self.today().isoformat(), _listed(window, names.WINDOWS))
        self.seconds[key] = self.seconds.get(key, 0.0) + max(0.0, seconds)

    # ---- the file ----
    def rows(self) -> list[tuple[str, tuple]]:
        """What's new as the file's lines, each name checked against the lists again, and each with the count it's from."""
        out: list[tuple[str, tuple]] = [(row_line(day, window, feature, how, n, 0.0), (day, window, feature, how))
                                        for (day, window, feature, how), n in self.counts.items()]
        out += [(row_line(day, window, "", "", 0, s / 60), (day, window)) for (day, window), s in self.seconds.items() if s / 60 >= 0.005]
        return sorted(out)

    def flush(self, fs: SafeFS, data_root: Path) -> bool:
        """What's new added to the file, on a line of its own whatever the last one ends in. One that can't be written is
        said once in the log, and kept for the next try, without the lines that did get there (a disk that filled)."""
        if self.gesture.unknown and not self.fresh():
            self._end()
        rows = self.rows()
        if not rows:
            return True
        path = data_root / FILE
        before = -1
        try:
            before, lead = _end_of(path)
            fs.append_text(path, lead + "".join(line for line, _ in rows))
        except OSError as e:
            self.trouble("the usage counts weren't written", e)
            self._written(rows[:_lines_after(path, before, lead)] if before >= 0 else [])
            return False
        self._written(rows)
        return True

    def _written(self, rows: list[tuple[str, tuple]]) -> None:
        for _, key in rows:
            (self.counts if len(key) == 4 else self.seconds).pop(key, None)

    def trouble(self, words: str, e: Exception) -> None:
        """One line in the log, the first time only."""
        if not self.logged:
            self.logged = True
            log.warning("%s: %s", words, type(e).__name__)


def _end_of(path: Path) -> tuple[int, str]:
    """The file's size, and what goes before the next line: its first line when it's new, or an end for its last one when a
    hand's edit or a full disk left it without."""
    if not path.exists() or not (size := path.stat().st_size):
        return 0, HEADER
    with path.open("rb") as f:
        f.seek(-1, 2)
        return size, "" if f.read(1) in (b"\n", b"\r") else "\n"


def _lines_after(path: Path, before: int, lead: str) -> int:
    """How many whole rows a failed append left after ``before``. A row cut in its last digits looks whole when the file is
    read, and is written again: one use too many, once, on a full disk."""
    try:
        with path.open("rb") as f:
            f.seek(before)
            return max(0, f.read().count(b"\n") - lead.count("\n"))
    except OSError:
        return 0


def _listed(name: object, allowed) -> str:
    return name if isinstance(name, str) and name in allowed else names.OTHER


def row_line(day: str, window: str, feature: str, how: str, count: int, minutes: float) -> str:
    """One line of the file. ``feature`` and ``how`` are empty on a window's minutes."""
    day = date.fromisoformat(day).isoformat()
    f = _listed(feature, names.FEATURES) if feature else ""
    h = _listed(how, names.HOWS) if feature else ""
    return f"{day},{_listed(window, names.WINDOWS)},{f},{h},{int(count)},{float(minutes):.2f}\n"


@dataclass(frozen=True)
class Row:
    day: date
    window: str
    feature: str  # "" on a window's minutes
    how: str
    count: int
    minutes: float


@dataclass
class Read:
    """The file as read: its rows; the rows of names this release writes, which ``tidy`` joins; the other lines, word for
    word; and how many lines couldn't be read."""

    rows: list[Row] = field(default_factory=list)
    own: list[Row] = field(default_factory=list)
    others: list[str] = field(default_factory=list)
    unread: int = 0


def read_day(text: str) -> date | None:
    """A row's day. Excel writes days its own way when it saves the file, by the computer's region: 12/28/2026 or 28/12/2026
    can only be one day, and is read; 5/6/2026 could be two, and isn't."""
    try:
        return date.fromisoformat(text) if len(text) == 10 and text[4] == "-" else _other_day(text)
    except ValueError:
        return None


def _other_day(text: str) -> date | None:
    m = re.fullmatch(r"(\d{1,4})([/.-])(\d{1,2})\2(\d{1,4})", text)
    if m is None:
        return None
    a, _, b, c = m.groups()
    if len(a) == 4 and len(c) <= 2:
        return date(int(a), int(b), int(c))
    if len(a) > 2 or len(c) != 4:
        return None
    found = set()
    for month, day in ((a, b), (b, a)):
        try:
            found.add(date(int(c), int(month), int(day)))
        except ValueError:
            continue
    return found.pop() if len(found) == 1 else None


def read(data_root: Path) -> Read:
    """The file, read. A name that isn't on the lists, from a later release or typed in, is "other"; a line that can't be
    read is passed over and counted."""
    out = Read()
    try:
        text = (data_root / FILE).read_bytes().decode("utf-8-sig", "surrogateescape")
    except OSError:
        return out
    for line in re.split(r"\r\n|\n|\r", text):
        if line == HEADER.strip() or not line.strip():
            continue
        cells = line.split(",")
        try:
            typed, window, feature, how, count, minutes = cells
            day = read_day(typed)
            if day is None:
                raise ValueError
            row = Row(day, _listed(window, names.WINDOWS), _listed(feature, names.FEATURES) if feature else "",
                      _listed(how, names.HOWS) if feature else "", int(count), float(minutes))
            if row.count < 0 or not 0 <= row.minutes < 100_000:  # a hand's slip, or "nan"
                raise ValueError
        except ValueError:
            out.unread += 1
            out.others.append(line)
            continue
        out.rows.append(row)
        if (row.window, row.feature, row.how) == (window, feature, how):
            out.own.append(row)
        else:
            out.others.append(line)
    return out


def tidy(fs: SafeFS, data_root: Path) -> None:
    """Joins each day's rows into its totals (at DocRepo's start), when that halves them. A line this release doesn't write,
    or can't read, is kept word for word after them; a file with one that couldn't be written back so is left alone."""
    found = read(data_root)
    totals: dict[tuple, list] = {}
    for r in found.own:
        t = totals.setdefault((r.day.isoformat(), r.window, r.feature, r.how), [0, 0.0])
        t[0] += r.count
        t[1] += r.minutes
    if not found.own or len(totals) * 2 > len(found.own):
        return
    others = "".join(f"{line}\n" for line in found.others)
    if any("\udc80" <= ch <= "\udcff" for ch in others):
        return
    fs.write_text(data_root / FILE, HEADER + "".join(row_line(*key, *t) for key, t in sorted(totals.items())) + others)


# ---- what the rest of DocRepo calls ----
#: The counter while DocRepo runs with the switch on; None otherwise, and then nothing is counted.
active: Counter | None = None


def _safely(act: Callable[[Counter], object]) -> None:
    c = active
    if c is None:
        return
    try:
        act(c)
    except Exception as e:  # noqa: BLE001 - counting never stops what's being counted
        c.trouble("a feature wasn't counted", e)


def begin(how: str, window: str | None = None) -> None:
    """The owner pressed something: what follows is reached this way."""
    _safely(lambda c: c.begin(how, window))


def step(feature: str) -> None:
    """A feature used, or a workflow's step done, by its name in ``usage_names.FEATURES``."""
    _safely(lambda c: c.count(feature))


def skip(feature: str) -> None:
    """The press under way isn't a use of ``feature``, though its window comes up."""
    _safely(lambda c: c.skip(feature))


def view(name: str) -> None:
    _safely(lambda c: c.show_view(name))


def link(kind: str) -> None:
    """A page's link, by its kind."""
    _safely(lambda c: _found(c, names.link_feature(kind)))


def file_act(name: str) -> None:
    """Something done to a file in a list, by the act's name."""
    _safely(lambda c: _found(c, names.FILE_ACTS.get(name)))


def wheel(command: str) -> None:
    """A wheel's slot, or its row in the palette, as its command runs."""
    _safely(lambda c: c.count(names.WHEEL.get(command, names.OTHER)))


def wheel_picked(command: str) -> None:
    begin("wheel", "wheel")
    wheel(command)


def palette(group: str, name: str) -> None:
    """A palette row picked: looked up, never kept."""
    begin("palette", None)
    _safely(lambda c: _found(c, names.palette_feature(group, name)))


def hotkey(setting: str) -> None:
    """A global hotkey, by its setting's name."""
    begin("hotkey")
    _safely(lambda c: _found(c, names.HOTKEYS.get(setting)))


def _found(c: Counter, feature: str | None) -> None:
    if feature is not None:
        c.count(feature)
