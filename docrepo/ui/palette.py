"""The command palette (the visual overhaul's O7, decision 6): Ctrl+K lists every action and view, with its key on the right,
and narrows as you type. Enter runs the highlighted one; Esc closes it.

Matching is fuzzy: "edt tsk" finds Edit task. RapidFuzz (MIT) does it when it's installed; otherwise the standard
library's difflib does a simpler job, so the palette never needs it.
"""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from difflib import SequenceMatcher

from PySide6.QtCore import QEvent, Qt
from PySide6.QtWidgets import QDialog, QLabel, QLineEdit, QTreeWidgetItem, QVBoxLayout, QWidget

from docrepo import summary, usage_count
from docrepo.detail import esc
from docrepo.ui import tokens
from docrepo.ui.icons import icon
from docrepo.ui.tree_view import KEY_ROLE, RowTree

try:  # an approved package, used when it's there (requirements.txt pins it)
    from rapidfuzz import fuzz
except ImportError:  # pragma: no cover - the fallback below
    fuzz = None

#: How many commands the palette shows at once.
SHOWN = 12
#: A row's height, a group's head's too (release 5.187, decision 862), and how many rows show before the list scrolls.
ROW = 34
MOST_ROWS = 13
#: Recent captures' row in the browse tool's and the capture window's palettes (release 5.158, decision 723), there
#: whether or not a wheel has its slot.
RECENT_CAPTURES = "Recent captures: open one on its notes page"
#: The glossary lookup's row in the same two palettes (release 5.172, decision 808), there whether or not a wheel has it.
GLOSSARY_LOOKUP = "Glossary lookup: find a row or a person, copy it"


@dataclass(frozen=True)
class Command:
    """One thing the palette can do: "Task: Edit task", run by ``run``; ``key`` is its shortcut, shown on the right."""

    group: str
    name: str
    run: Callable[[], None]
    key: str = ""

    @property
    def label(self) -> str:
        return f"{self.group}: {self.name}" if self.group else self.name


def summary_commands(ctx) -> list[Command]:
    """Each saved set (release 5.149, the summary sets plan's decision 651), as "Summary: Morning meeting", in the pins'
    order: it opens in the quick summary."""
    st = ctx.settings
    return [Command("Summary", name, lambda k=key: ctx.open_summary(k)) for key, name in summary.saved_sets(st.summary_names, st.summary_pins)]


def score(query: str, text: str) -> float:
    """How well ``query`` matches ``text``, 0 to 100: the words as typed count most, then any fuzzy likeness."""
    q, t = query.strip().lower(), text.lower()
    if not q:
        return 100.0
    if q in t:
        return 100.0 - t.index(q) * 0.1  # a match early in the name first
    if fuzz is not None:
        return float(max(fuzz.partial_ratio(q, t), fuzz.token_set_ratio(q, t)))
    if all(w in t for w in q.split()):
        return 90.0
    if all(_in_order(w, t) for w in q.split()):  # "edt tsk": each word's letters in order
        return 75.0
    return SequenceMatcher(None, q, t).ratio() * 80


def _in_order(word: str, text: str) -> bool:
    """Whether ``word``'s letters all appear in ``text`` in the same order."""
    rest = iter(text)
    return all(ch in rest for ch in word)


def rank(query: str, commands: list[Command], least: float = 55.0) -> list[Command]:
    """The commands that match ``query``, best first; all of them, in their own order, when it's empty."""
    if not query.strip():
        return list(commands)
    scored = [(score(query, c.label), i, c) for i, c in enumerate(commands)]
    return [c for s, _i, c in sorted(scored, key=lambda x: (-x[0], x[1])) if s >= least]


class CommandPalette(QDialog):
    """The palette over a window: a search box, then the matching commands, each with its key on the right."""

    def __init__(self, parent: QWidget, commands: list[Command]) -> None:
        super().__init__(parent, Qt.WindowType.Popup | Qt.WindowType.FramelessWindowHint)
        self.setObjectName("palette")
        self.commands = commands
        self.setMinimumWidth(520)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(6, 6, 6, 6)
        lay.setSpacing(6)
        self.box = QLineEdit(objectName="paletteBox")
        self.box.setPlaceholderText("Type a command or a view")
        self.box.addAction(icon("search", tokens.colour("text3")), QLineEdit.ActionPosition.LeadingPosition)
        self.box.textChanged.connect(self._fill)
        self.box.installEventFilter(self)
        lay.addWidget(self.box)
        self.list = RowTree()
        self.list.setObjectName("paletteList")
        self.list.set_columns(["Command", "Key"], [0, 130])
        self.list.setHeaderHidden(True)
        self.list.setRootIsDecorated(False)
        self.list.setIndentation(0)
        self.list.set_density(ROW)
        self.list.itemActivated.connect(lambda item, _col: self._run_item(item))
        self.list.itemClicked.connect(lambda item, _col: self._run_item(item))
        lay.addWidget(self.list)
        self.none = QLabel("Nothing matches.", objectName="hint")
        self.none.hide()
        lay.addWidget(self.none)
        self._shown: list[Command] = []
        self._fill("")

    def open_over(self, window: QWidget) -> None:
        """Show it near the top of ``window``, centred, with the cursor in the box."""
        width = max(self.minimumWidth(), min(640, window.width() - 80))
        self.resize(width, self.sizeHint().height())
        top = window.mapToGlobal(window.rect().topLeft())
        self.move(top.x() + (window.width() - width) // 2, top.y() + 56)
        self.show()
        self.box.setFocus()

    def shown(self) -> list[Command]:
        return list(self._shown)

    def _fill(self, text: str) -> None:
        """The commands for ``text``. With nothing typed they're in their own order, each run of one group under a head that
        names it once (release 5.187, decision 862); typed, they're ranked, with no heads, and each row names its group after
        the command, so two of one name can be told apart. A row's key is its command's place in ``_shown``; a head's is None."""
        self._shown = rank(text, self.commands)[:SHOWN]
        heads = not text.strip()
        self.list.begin()
        last: str | None = None
        rows = 0
        for i, c in enumerate(self._shown):
            if heads and c.group != last:
                self.list.add_row(None, None, [f'<span class="pgroup">{esc(c.group or "More")}</span>', ""], selectable=False, span=True)
                last = c.group
                rows += 1
            name = esc(c.name)
            if not heads and c.group:
                name += f' <span class="pgroup">{esc(c.group)}</span>'
            self.list.add_row(None, i, [name, f'<p align="right" class="pkey">{esc(c.key)}</p>' if c.key else ""])
            rows += 1
        self.list.end(0 if self._shown else None)
        self.none.setVisible(not self._shown)
        self.list.setFixedHeight(max(1, min(MOST_ROWS, rows)) * ROW + 12)

    def eventFilter(self, watched, event) -> bool:  # noqa: N802 - Qt's name
        if watched is self.box and event.type() == QEvent.Type.KeyPress:
            key = event.key()
            if key in (Qt.Key.Key_Down, Qt.Key.Key_Up) and self._shown:
                now = self.list.currentItem()
                row = now.data(0, KEY_ROLE) if now is not None else None
                if row is None:  # nothing current, or a group's head (release 5.187)
                    row = -1
                self.list.select_key((row + (1 if key == Qt.Key.Key_Down else -1)) % len(self._shown))
                return True
            if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
                item = self.list.currentItem()
                if item is not None:
                    self._run_item(item)
                return True
            if key == Qt.Key.Key_Escape:
                self.close()
                return True
        return False

    def _run_item(self, item: QTreeWidgetItem) -> None:
        row = item.data(0, KEY_ROLE)
        if row is None or not 0 <= row < len(self._shown):
            return
        command = self._shown[row]
        usage_count.palette(command.group, command.name)  # looked up, never kept: a row can be a saved set's name (5.322)
        self.close()
        command.run()
