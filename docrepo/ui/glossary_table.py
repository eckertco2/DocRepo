"""A glossary's rows as a table that can be read at any number of columns, and one row as its columns' names and values
(release 5.321, the design workspace's ``docs/mods/email-notes-2026-12-28-plan.md``, decisions 1584 and 1585).

- **``GlossaryTable``** gives each column room for its longest word, its heading's too, up to a cap, and wraps headings and
  values between words, never inside one (but a single word wider than the cap, such as an address, which would otherwise
  run out of its cell). When the columns don't fit, the table scrolls sideways inside itself; when there's room to spare,
  the columns that would wrap take it. Its headings stay as its rows scroll. A hyphen isn't a break: "P-204A" stays whole.
- **``RowDetail``** is one row, a column's name then its value, blanks left out; the page shows it under the table for the row
  picked, the lookup under its results for the current one.
- **``GlossaryPage``** is the page: the facts, how many rows, the table and the row picked. Only the table scrolls sideways.

What a glossary holds is someone's sheet: data, drawn as plain text.
"""
from __future__ import annotations

from collections.abc import Callable, Sequence

from PySide6.QtCore import QAbstractTableModel, QItemSelectionModel, QModelIndex, QRect, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QFontMetricsF, QGuiApplication, QKeySequence, QPainter, QTextOption
from PySide6.QtWidgets import (
    QAbstractItemView, QHeaderView, QLabel, QSizePolicy, QStyle, QStyledItemDelegate, QStyleOptionViewItem, QTableView, QTextBrowser,
    QVBoxLayout, QWidget,
)

from docrepo import glossaries
from docrepo.detail import esc
from docrepo.glossaries import Glossary
from docrepo.ui import tokens
from docrepo.ui.page_view import FitPageView
from docrepo.ui.style import page_css

#: How long after a resize the columns are fitted again, in ms.
FIT_MS = 40
#: The most of the page the facts take before they scroll, and the row picked.
FACTS_SHARE, DETAIL_SHARE = 0.45, 0.4
#: The words whose widths are kept: how many, and how long each may be.
KEPT_WORDS, KEPT_LETTERS = 20_000, 40


# ---- the arithmetic ----
class Words:
    """How wide words are in a font. Short ones are measured once, up to ``KEPT_WORDS`` of them: a sheet says the same ones over
    and over."""

    def __init__(self, font: QFont) -> None:
        self._metrics = QFontMetricsF(font)
        self._seen: dict[str, float] = {}
        self.space = self._metrics.horizontalAdvance(" ")
        self.step = int(self._metrics.height() + 0.999)
        self.ascent = self._metrics.ascent()

    def width(self, word: str) -> float:
        w = self._seen.get(word)
        if w is None:
            w = self._metrics.horizontalAdvance(word)
            if len(word) <= KEPT_LETTERS and len(self._seen) < KEPT_WORDS:
                self._seen[word] = w
        return w

    def cut(self, word: str, width: float) -> int:
        """How many of a too-wide word's letters fit in ``width``, one at least. Found by halving, from about where its first
        letters say, so only a few short pieces are measured, and none is kept."""
        low, high = 1, min(len(word), 16)
        while high < len(word) and self._metrics.horizontalAdvance(word[:high]) <= width:
            low, high = high, min(len(word), 2 * high)
        while high - low > 1:
            mid = (low + high) // 2
            if self._metrics.horizontalAdvance(word[:mid]) <= width:
                low = mid
            else:
                high = mid
        return low

    def line(self, words: Sequence[str]) -> float:
        return sum(map(self.width, words)) + self.space * max(0, len(words) - 1)


def longest(text: str, words: Words) -> tuple[float, float]:
    """A cell's widest word, and its widest line with nothing wrapped."""
    word = line = 0.0
    for part in text.splitlines():
        found = part.split()
        if found:
            word = max(word, max(map(words.width, found)))
            line = max(line, words.line(found))
    return word, line


def wrap(text: str, words: Words, width: float) -> list[str]:
    """``text`` as lines no wider than ``width``, broken between words only; a word wider than all of it is cut where it must
    be. The text's own lines are kept."""
    out: list[str] = []
    for part in text.splitlines() or [""]:
        line: list[str] = []
        used = 0.0
        for word in part.split():
            w = words.width(word)
            if line and used + words.space + w > width:
                out.append(" ".join(line))
                line, used = [], 0.0
            while w > width and len(word) > 1:  # wider than the cap allows a column
                n = words.cut(word, width)
                out.append(word[:n])
                word = word[n:]
                w = words.width(word)
            used += w + (words.space if line else 0)
            line.append(word)
        out.append(" ".join(line))
    while len(out) > 1 and not out[-1]:
        out.pop()
    return out


def fit(needs: Sequence[tuple[float, float]], room: float, cap: float, usual: float) -> list[float]:
    """The columns' widths, from each one's widest word and widest line: never under its widest word (to ``cap``), its whole
    line up to ``usual``, and what room is left over shared among those that still wrap. Their sum may be wider than
    ``room``: the table scrolls."""
    out = [max(min(word, cap), min(line, usual)) for word, line in needs]
    left = room - sum(out)
    short = [i for i, (_w, line) in enumerate(needs) if line > out[i]]
    while left > 1 and short:
        share = left / len(short)
        for i in list(short):
            more = min(share, needs[i][1] - out[i])
            out[i] += more
            left -= more
            if out[i] >= needs[i][1] - 0.5:
                short.remove(i)
    return out


# ---- the table ----
class _Rows(QAbstractTableModel):
    def __init__(self) -> None:
        super().__init__()
        self.columns: list[str] = []
        self.rows: list[list[str]] = []
        #: Each column's place in the sheet, in the order shown.
        self.order: list[int] = []

    def rowCount(self, parent: QModelIndex = QModelIndex()) -> int:  # noqa: N802, B008 - Qt's name and default
        return 0 if parent.isValid() else len(self.rows)

    def columnCount(self, parent: QModelIndex = QModelIndex()) -> int:  # noqa: N802, B008
        return 0 if parent.isValid() else len(self.order)

    def cell(self, row: int, column: int) -> str:
        cells, at = self.rows[row], self.order[column]
        return cells[at].strip() if at < len(cells) else ""

    def data(self, index: QModelIndex, role: int = Qt.ItemDataRole.DisplayRole):
        if index.isValid() and role in (Qt.ItemDataRole.DisplayRole, Qt.ItemDataRole.AccessibleTextRole):
            return self.cell(index.row(), index.column())
        return None

    def headerData(self, section: int, orientation: Qt.Orientation, role: int = Qt.ItemDataRole.DisplayRole):  # noqa: N802
        if orientation == Qt.Orientation.Horizontal and role == Qt.ItemDataRole.DisplayRole and section < len(self.order):
            return self.columns[self.order[section]]
        return None

    def fill(self, columns: Sequence[str], rows: Sequence[Sequence[str]], order: Sequence[int]) -> None:
        self.beginResetModel()
        self.columns, self.rows, self.order = list(columns), [list(r) for r in rows], list(order)
        self.endResetModel()


class _Head(QHeaderView):
    """The headings, each wrapped between words, all of them seen."""

    def __init__(self, table: GlossaryTable) -> None:
        super().__init__(Qt.Orientation.Horizontal, table)
        self.table = table
        self.tall = 0
        self.setSectionsClickable(False)
        self.setHighlightSections(False)
        self.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)

    def sizeHint(self) -> QSize:  # noqa: N802 - Qt's name
        return QSize(super().sizeHint().width(), self.tall or super().sizeHint().height())

    def paintSection(self, p: QPainter, rect: QRect, section: int) -> None:  # noqa: N802 - Qt's name
        t = self.table
        p.save()
        p.fillRect(rect, QColor(tokens.colour("content")))
        p.setPen(QColor(tokens.colour("stroke")))
        p.drawLine(rect.bottomLeft(), rect.bottomRight())
        p.setPen(QColor(tokens.colour("text3")))
        p.setFont(t.head_font)
        y = rect.top() + t.air
        for line in t.head_lines(section):
            p.drawText(rect.left() + t.pad, int(y + t.head_words.ascent), line)
            y += t.head_words.step
        p.restore()


class _Cells(QStyledItemDelegate):
    def __init__(self, table: GlossaryTable) -> None:
        super().__init__(table)
        self.table = table

    def paint(self, p: QPainter, option: QStyleOptionViewItem, index: QModelIndex) -> None:
        t, rect = self.table, option.rect
        p.save()
        p.setClipRect(rect)
        picked = bool(option.state & QStyle.StateFlag.State_Selected)
        p.fillRect(rect, QColor(tokens.colour("selected" if picked else "content")))
        p.setPen(QColor(tokens.colour("stroke")))
        p.drawLine(rect.bottomLeft(), rect.bottomRight())
        words, font = t.words_for(index.column())
        p.setFont(font)
        p.setPen(QColor(tokens.colour("text")))
        y = rect.top() + t.air
        for line in t.lines(index.row(), index.column()):
            p.drawText(rect.left() + t.pad, int(y + words.ascent), line)
            y += words.step
        p.restore()


class GlossaryTable(QTableView):
    """A glossary's rows: see the module's notes. ``row_picked`` gives the row picked, or -1."""

    row_picked = Signal(int)

    def __init__(self) -> None:
        super().__init__()
        self.setObjectName("glossaryTable")
        self.setAccessibleName("The glossary's rows")
        self.pad, self.air = tokens.SIZE["gt_pad"], tokens.SIZE["gt_air"]
        self.body_font, self.tag_font = tokens.ui_font(tokens.BODY), tokens.ui_font(tokens.BODY, semibold=True)
        self.head_font = tokens.ui_font(tokens.CAPTION, semibold=True)
        self.body_words, self.tag_words, self.head_words = Words(self.body_font), Words(self.tag_font), Words(self.head_font)
        self.tag: int | None = None
        self._needs: list[tuple[float, float]] = []
        self.rows = _Rows()
        self.setModel(self.rows)
        self.setItemDelegate(_Cells(self))
        self.setHorizontalHeader(_Head(self))
        self.verticalHeader().hide()
        self.verticalHeader().setMinimumSectionSize(1)
        self.horizontalHeader().setMinimumSectionSize(1)
        self.setShowGrid(False)
        self.setCornerButtonEnabled(False)
        self.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.setHorizontalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.setTabKeyNavigation(False)
        self.setMinimumHeight(tokens.SIZE["gt_least"])
        self._again = QTimer(self)
        self._again.setSingleShot(True)
        self._again.setInterval(FIT_MS)
        self._again.timeout.connect(self.fit)
        self.selectionModel().selectionChanged.connect(lambda *_: self.row_picked.emit(self.picked()))

    def show_rows(self, g: Glossary, rows: Sequence[Sequence[str]]) -> None:
        """The rows, from the first, the first column in view."""
        order = glossaries.table_order(g)
        self.tag = g.tag_column
        self.rows.fill(g.columns, rows, order)
        needs = []
        for column in range(len(order)):
            words, _font = self.words_for(column)
            word, line = longest(self.rows.headerData(column, Qt.Orientation.Horizontal) or "", self.head_words)
            for cell in {self.rows.cell(r, column) for r in range(len(self.rows.rows))}:
                w, whole = longest(cell, words)
                word, line = max(word, w), max(line, whole)
            needs.append((word, line))
        self._needs = needs
        self.fit()
        self.scrollToTop()
        self.horizontalScrollBar().setValue(0)

    def words_for(self, column: int) -> tuple[Words, QFont]:
        """What a column's cells are measured and drawn with: the tag column's are bold."""
        tag = self.tag is not None and self.rows.order[column] == self.tag
        return (self.tag_words, self.tag_font) if tag else (self.body_words, self.body_font)

    def fit(self) -> None:
        """The columns' widths for the room there is, then the headings' height and each row's."""
        if not self._needs:
            return
        pad = 2 * self.pad + 1  # a pixel over, so rounding never wraps a word that fits
        room = self.viewport().width() - pad * len(self._needs)
        widths = fit(self._needs, room, tokens.SIZE["gt_word_max"], tokens.SIZE["gt_column"])
        head = self.horizontalHeader()
        for i, w in enumerate(widths):
            head.resizeSection(i, int(w) + pad)
        head.tall = max(len(self.head_lines(i)) for i in range(len(widths))) * self.head_words.step + 2 * self.air
        rows = self.verticalHeader()
        rows.setDefaultSectionSize(self.body_words.step + 2 * self.air)
        for r in range(len(self.rows.rows)):
            tall = max(len(self.lines(r, c)) for c in range(len(widths))) * self.body_words.step + 2 * self.air
            if rows.sectionSize(r) != tall:
                rows.resizeSection(r, tall)
        head.updateGeometry()
        self.updateGeometries()
        self.viewport().update()

    def _inner(self, column: int) -> float:
        return self.columnWidth(column) - 2 * self.pad

    def lines(self, row: int, column: int) -> list[str]:
        """A cell's lines as it's drawn."""
        return wrap(self.rows.cell(row, column), self.words_for(column)[0], self._inner(column))

    def head_lines(self, column: int) -> list[str]:
        return wrap(self.rows.headerData(column, Qt.Orientation.Horizontal) or "", self.head_words, self._inner(column))

    def picked(self) -> int:
        found = self.selectionModel().selectedRows()
        return found[0].row() if found else -1

    def pick(self, row: int) -> None:
        """Select a row, without moving the table."""
        index = self.rows.index(row, 0)
        flags = QItemSelectionModel.SelectionFlag.ClearAndSelect | QItemSelectionModel.SelectionFlag.Rows
        self.selectionModel().setCurrentIndex(index, QItemSelectionModel.SelectionFlag.NoUpdate)
        self.selectionModel().select(index, flags)

    def resizeEvent(self, event) -> None:  # noqa: N802 - Qt's name
        super().resizeEvent(event)
        if event.oldSize().width() != event.size().width():
            self._again.start()

    def keyPressEvent(self, event) -> None:  # noqa: N802 - Qt's name
        """Ctrl+C copies the row picked, as the lookup's does: its cells in the sheet's order, tab-separated."""
        if event.matches(QKeySequence.StandardKey.Copy) and self.picked() >= 0:
            QGuiApplication.clipboard().setText(glossaries.row_text(self.rows.rows[self.picked()]))
            event.accept()
            return
        super().keyPressEvent(event)


# ---- one row ----
def pairs_html(pairs: Sequence[tuple[str, str]], width: Callable[[str], float]) -> str:
    """Names and values as two columns, the names' as wide as the widest of them, up to ``gr_names``."""
    names = int(min(max((width(n) for n, _v in pairs), default=0), tokens.SIZE["gr_names"])) + 2
    rows = "".join(f'<tr><td class="gk" width="{names + 14}" valign="top" style="padding: 3px 14px 3px 0px">{esc(n)}</td>'
                   f'<td valign="top" style="padding: 3px 0px">{esc(v).replace(chr(10), "<br>")}</td></tr>' for n, v in pairs)
    return f'<table cellspacing="0" cellpadding="0">{rows}</table>'


class RowDetail(QTextBrowser):
    """One row's columns and values. As tall as they are, up to ``most``, then it scrolls."""

    def __init__(self, most: int, selectable: bool = True) -> None:
        super().__init__()
        self.setObjectName("glossaryRow")
        self.setAccessibleName("The row's columns and values")
        self.setFrameShape(QTextBrowser.Shape.NoFrame)
        self.setOpenLinks(False)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setWordWrapMode(QTextOption.WrapMode.WrapAtWordBoundaryOrAnywhere)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.document().setDefaultStyleSheet(page_css())
        self.document().setDocumentMargin(tokens.SPACE["m"])
        if not selectable:  # under the lookup's box, which keeps the keyboard and the copying
            self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            self.setTextInteractionFlags(Qt.TextInteractionFlag.NoTextInteraction)
            self.setContextMenuPolicy(Qt.ContextMenuPolicy.NoContextMenu)
        self.most = most
        self.pairs: list[tuple[str, str]] = []
        self._names = Words(tokens.ui_font(tokens.CAPTION))
        self.hide()

    def show_pairs(self, pairs: Sequence[tuple[str, str]]) -> None:
        """These names and values, from the top; none hides it."""
        self.pairs = list(pairs)
        self.setHtml(pairs_html(self.pairs, self._names.width) if self.pairs else "")
        self.verticalScrollBar().setValue(0)
        self.setVisible(bool(self.pairs))

    def natural_height(self, width: int) -> int:
        """How tall it would be at this width with nothing scrolled."""
        doc = self.document().clone()  # measured on a copy: the one shown keeps to its viewport, clear of the scroll bar
        doc.setTextWidth(max(width, 1))
        return int(doc.size().height() + 0.999) + 2  # the line over it

    def fit(self, width: int, least: int = 0) -> int:
        tall = max(min(self.natural_height(width), self.most), min(least, self.most))
        if tall != self.height() or self.minimumHeight() != tall:
            self.setFixedHeight(tall)
        return tall


# ---- the page ----
class _Facts(FitPageView):
    """The facts, as tall as they are, up to ``cap``: past it they scroll by themselves (a sheet of fifty columns names them
    all), so the table always has its room."""

    def __init__(self) -> None:
        self.cap = 10_000
        super().__init__()
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)

    def _fit(self) -> None:
        tall = min(int(self.document().size().height()) + (self.height() - self.viewport().height()), self.cap)
        if tall != self.height():
            self.setFixedHeight(max(tall, 8))

    def cap_at(self, cap: int) -> None:
        self.cap = max(cap, 8)
        self._fit()


class GlossaryPage(QWidget):
    """A glossary's page in the browse window."""

    def __init__(self) -> None:
        super().__init__()
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        self.facts = _Facts()
        self.facts.document().setDefaultStyleSheet(page_css())
        self.facts.set_margins(32, 32, 32, tokens.SPACE["m"])  # the browse window's page starts at 32
        lay.addWidget(self.facts)
        inner = QVBoxLayout()
        inner.setContentsMargins(32, 0, 32, tokens.SPACE["xl"])
        inner.setSpacing(tokens.SPACE["m"])
        lay.addLayout(inner, 1)
        self.said = QLabel("", objectName="heading")
        self.said.setTextFormat(Qt.TextFormat.PlainText)
        self.said.setWordWrap(True)
        inner.addWidget(self.said)
        self.table = GlossaryTable()
        inner.addWidget(self.table, 1)
        self.none = QLabel("", objectName="hint")
        self.none.setTextFormat(Qt.TextFormat.PlainText)
        inner.addWidget(self.none)
        self.hint = QLabel("Pick a row to read it column by column.", objectName="hint")
        inner.addWidget(self.hint)
        self.detail = RowDetail(tokens.SIZE["gr_page"])
        inner.addWidget(self.detail)
        self._spare = QWidget()  # keeps the words at the top when there's no table
        inner.addWidget(self._spare, 1)
        self.glossary: Glossary | None = None
        self.table.row_picked.connect(self._row)

    def show_glossary(self, g: Glossary, facts: str, said: str, rows: Sequence[Sequence[str]], none: str) -> None:
        """A glossary's facts (HTML), what's ``said`` of how many rows, and its rows, or ``none`` in their place. The same glossary drawn again keeps its row picked
        while that's listed, and where it was scrolled to while its rows are the same."""
        self.facts.setHtml(facts)
        self.said.setText(said)
        was, t = self.glossary, self.table
        self.glossary = g
        rows = [list(r) for r in rows]
        same = was is not None and (was.id, was.columns, was.tag_column) == (g.id, g.columns, g.tag_column)
        if not same or rows != t.rows.rows:
            kept = t.rows.rows[t.picked()] if same and t.picked() >= 0 else None
            t.show_rows(g, rows)
            if kept is not None and kept in rows:
                t.pick(rows.index(kept))
                t.scrollTo(t.rows.index(rows.index(kept), 0))
            else:
                self._row(-1)
        t.setVisible(bool(rows))
        self.none.setText(none)
        self.none.setVisible(not rows)
        self._spare.setVisible(not rows)
        self.hint.setVisible(bool(rows) and not self.detail.pairs)

    def _row(self, row: int) -> None:
        g = self.glossary
        self.detail.show_pairs(glossaries.row_pairs(g, self.table.rows.rows[row]) if g is not None and row >= 0 else [])
        self.hint.setVisible(bool(self.table.rows.rows) and not self.detail.pairs)
        self._fit()
        if row >= 0:  # the row stays in view as what it says opens under it
            QTimer.singleShot(0, self.table, self._see)

    def _see(self) -> None:
        row = self.table.picked()
        if row >= 0:
            at = self.table.horizontalScrollBar().value()
            self.table.scrollTo(self.table.rows.index(row, 0))
            self.table.horizontalScrollBar().setValue(at)

    def _fit(self) -> None:
        self.facts.cap_at(int(self.height() * FACTS_SHARE))
        if self.detail.pairs:
            self.detail.most = min(tokens.SIZE["gr_page"], max(int(self.height() * DETAIL_SHARE), tokens.SIZE["row_head"]))
            self.detail.fit(self.width() - 64)

    def resizeEvent(self, event) -> None:  # noqa: N802 - Qt's name
        super().resizeEvent(event)
        self._fit()

    def text(self) -> str:
        """Everything on it, as words: the facts, the table's headings and rows, and the row picked."""
        t = self.table.rows
        rows = [[t.cell(r, c) for c in range(len(t.order))] for r in range(len(t.rows))]
        head = [t.columns[i] for i in t.order] if rows else []
        return "\n".join([self.facts.toPlainText(), self.said.text(), "\t".join(head), *("\t".join(r) for r in rows), "" if rows else self.none.text(),
                          *(f"{n}: {v}" for n, v in self.detail.pairs)])
