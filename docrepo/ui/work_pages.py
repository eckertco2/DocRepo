"""The work window's pages (release 5.275, the design workspace's ``docs/mods/file-navigation-plan.md``, release B,
decision 1317): Notes · Files · Emails · Meetings · Decisions, in the middle, one shown at a time.

- **The strip** (``PageTabs``) runs under the bar across the middle: a segmented strip, the page shown raised, each page's
  count after its name (what's gathered for the task picked; Notes has none). Alt+1 to Alt+5 show them; the tabs'
  tooltips say so. The scope line (what's gathered, and Back to this task) sits at the strip's right end.
- **Notes** is the work pane as it was. **Files** is ``work_files.FilesPage``. **Emails** is ``work_emails.EmailsPage``
  since release 5.277 (a ``ListPage`` before it). **Meetings** and **Decisions** are a ``ListPage`` each: a filter box at
  the top, its commands at the top right, then a ``RowTree``, one line a row (two lines with ``two_lines``), a click or
  Enter acting on it.

The rows are ``docrepo.workspace``'s (``Row``); the workspace says what a row's click does.
"""
from __future__ import annotations

from PySide6.QtCore import QEvent, QPoint, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QFontMetrics, QPainter
from PySide6.QtWidgets import QAbstractButton, QFrame, QHBoxLayout, QLabel, QSizePolicy, QToolTip, QTreeWidgetItem, QVBoxLayout, QWidget

from docrepo import workspace as ws
from docrepo.detail import esc, link
from docrepo.file_rows import type_colour, type_icon
from docrepo.ui import tokens
from docrepo.ui.empty_state import FIRST, Empty
from docrepo.ui.page_view import LINK_MARKS, PageView
from docrepo.ui.style import page_css
from docrepo.ui.tree_view import KEY_ROLE, Line, RowTree
from docrepo.ui.work_files import filter_box

#: The pages, in the strip's order: each one's key and name. Alt and its place (1 to 5) shows it.
PAGES = (("notes", "Notes"), ("files", "Files"), ("emails", "Emails"), ("meetings", "Meetings"), ("decisions", "Decisions"))
KEYS = tuple(k for k, _ in PAGES)


def page_name(key: str) -> str:
    """A page's name as its tab shows it."""
    return dict(PAGES).get(key, key)
#: A tab's words' room either side, and the room between its name and its count.
TAB_PAD, COUNT_GAP = 12, 6


def mark_icon(mark: str) -> tuple[str, str]:
    """A ``workspace.Row``'s mark (an ``img`` source, ``lk:meeting`` or ``ft:mail``) as an icon's name and its colour."""
    kind, _, key = mark.partition(":")
    if kind == "lk" and key in LINK_MARKS:
        return LINK_MARKS[key]
    if kind == "ft":
        return type_icon(key), type_colour(key)
    return "", "text2"


def quiet_links(html: str) -> str:
    """A label's links in the link colour without Qt's underline, as a page's links are (``page_css``)."""
    return html.replace("<a href=", '<a style="text-decoration: none" href=')


class ScopeLine(QLabel):
    """The strip's end (decision 1317): what's gathered for the task picked, in words, cut to the room there is with the
    whole in its tooltip, and its link (Back to this task) whole after them."""

    linked = Signal(str)

    def __init__(self) -> None:
        super().__init__(objectName="hint")
        self.setTextFormat(Qt.TextFormat.RichText)
        self.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.linkActivated.connect(self.linked.emit)
        self.words, self.href, self.link_words, self.link_tip = "", "", "", ""

    def say(self, words: str, href: str = "", link_words: str = "", link_tip: str = "") -> None:
        self.words, self.href, self.link_words, self.link_tip = words, href, link_words, link_tip
        self.setToolTip(words)
        self._fit()

    def resizeEvent(self, event) -> None:  # noqa: N802 - Qt's name
        super().resizeEvent(event)
        self._fit()

    def _fit(self) -> None:
        fm = self.fontMetrics()
        link_w = fm.horizontalAdvance(" " + self.link_words) + 4 if self.href else 0
        words = fm.elidedText(self.words, Qt.TextElideMode.ElideRight, max(0, self.width() - link_w - 4))
        out = esc(words)
        if self.href:
            out += " " + quiet_links(link(self.href, self.link_words, self.link_tip))
        if out != self.text():
            self.setText(out)

    def plain(self) -> str:
        """Its words and link's, whole: for the tests."""
        return " ".join(x for x in (self.words, self.link_words if self.href else "") if x)


def page_keys(key: str) -> str:
    """The keys that show a page: "Alt+2"."""
    return f"Alt+{KEYS.index(key) + 1}"


class _Tab(QAbstractButton):
    """One page's tab: its name, semibold in ``text`` when it's the page shown, ``text2`` otherwise, then its count in
    ``text3``. The strip draws the ground under the page shown."""

    def __init__(self, key: str, name: str) -> None:
        super().__init__()
        self.key, self.name, self.count = key, name, ""
        self.setObjectName("pageTab")
        self.setCheckable(True)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)
        self.setToolTip(f"{name} · {page_keys(key)}")
        self.setAccessibleName(name)
        self.plain, self.bold = tokens.ui_font(tokens.BODY), tokens.ui_font(tokens.BODY, semibold=True)
        self.small = tokens.ui_font(tokens.CAPTION)

    def set_count(self, n: int | None) -> None:
        self.count = "" if n is None else str(n)
        self.setAccessibleName(f"{self.name} {self.count}".strip())
        self.updateGeometry()
        self.update()

    def sizeHint(self) -> QSize:  # noqa: N802 - Qt's name
        # As wide as its name in semibold, so picking it never moves its neighbours.
        w = QFontMetrics(self.bold).horizontalAdvance(self.name) + 2 * TAB_PAD
        if self.count:
            w += COUNT_GAP + QFontMetrics(self.small).horizontalAdvance(self.count)
        return QSize(w, tokens.SIZE["page_tab"])

    def minimumSizeHint(self) -> QSize:  # noqa: N802 - Qt's name
        return self.sizeHint()

    def paintEvent(self, _event) -> None:  # noqa: N802 - Qt's name
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.TextAntialiasing)
        on = self.isChecked()
        font = self.bold if on else self.plain
        p.setFont(font)
        p.setPen(QColor(tokens.colour("text" if on or self.underMouse() else "text2")))
        r = self.rect().adjusted(TAB_PAD, 0, -TAB_PAD, 0)
        name_w = QFontMetrics(self.bold).horizontalAdvance(self.name)
        p.drawText(r.adjusted(0, 0, -(r.width() - name_w), 0), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, self.name)
        if self.count:
            p.setFont(self.small)
            p.setPen(QColor(tokens.colour("text3")))
            p.drawText(r.adjusted(name_w + COUNT_GAP, 0, 0, 0), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, self.count)


class PageTabs(QWidget):
    """The pages' strip (decision 1317): ``picked`` sends a page's key when its tab is clicked; ``set_current`` and
    ``set_counts`` show the page and the counts."""

    picked = Signal(str)

    def __init__(self) -> None:
        super().__init__(objectName="pageTabs")
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        lay = QHBoxLayout(self)
        pad = tokens.SIZE["switch_pad"]
        lay.setContentsMargins(pad, pad, pad, pad)
        lay.setSpacing(2)
        self.tabs: dict[str, _Tab] = {}
        for key, name in PAGES:
            tab = _Tab(key, name)
            tab.clicked.connect(lambda _on=False, k=key: self._clicked(k))
            self.tabs[key] = tab
            lay.addWidget(tab)
        self.current = "notes"
        self.tabs["notes"].setChecked(True)

    def _clicked(self, key: str) -> None:
        self.set_current(self.current)  # the click's own tick undone: the workspace says what's shown
        self.picked.emit(key)

    def set_current(self, key: str) -> None:
        self.current = key
        for k, tab in self.tabs.items():
            tab.setChecked(k == key)
        self.update()

    def set_counts(self, counts: dict[str, int]) -> None:
        for key, tab in self.tabs.items():
            tab.set_count(counts.get(key) if key != "notes" else None)

    def paintEvent(self, _event) -> None:  # noqa: N802 - Qt's name
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(tokens.colour("sunken")))
        p.drawRoundedRect(QRectF(self.rect()), tokens.RADIUS, tokens.RADIUS)
        g = QRectF(self.tabs[self.current].geometry())
        p.setBrush(QColor(tokens.colour("stroke")))  # the 1 px shadow under the page shown
        p.drawRoundedRect(g.translated(0, 1), tokens.RADIUS_S, tokens.RADIUS_S)
        p.setBrush(QColor(tokens.colour("content")))
        p.drawRoundedRect(g, tokens.RADIUS_S, tokens.RADIUS_S)

    def text(self) -> str:
        return " · ".join(f"{t.name} {t.count}".strip() for t in self.tabs.values())


class ListPage(QWidget):
    """Meetings, Decisions or Emails (decision 1317): a filter box over a ``RowTree`` of ``workspace.Row``. ``opened``
    sends a row's href on its click or Enter; ``link`` a command's at the top right. ``two_lines`` draws each row's second
    line under it (Emails); else it's grey after the name, cut first."""

    opened = Signal(str)
    link = Signal(str)

    def __init__(self, key: str, words: str, empty: str, two_lines: bool = False) -> None:
        super().__init__(objectName=f"ws{key.capitalize()}")
        self.key, self.empty, self.two_lines = key, empty, two_lines
        self.rows: list[ws.Row] = []
        self.picked = ""
        self.m = None
        lay = QVBoxLayout(self)
        lay.setContentsMargins(12, 10, 8, 0)
        lay.setSpacing(8)
        top = QHBoxLayout()
        top.setSpacing(8)
        self.filter = filter_box(words)
        self.filter.textChanged.connect(lambda _t: self.draw())
        self.commands = QLabel(objectName="hint")
        self.commands.setTextFormat(Qt.TextFormat.RichText)
        self.commands.linkActivated.connect(self.link.emit)
        top.addWidget(self.filter)
        top.addStretch()
        top.addWidget(self.commands)
        lay.addLayout(top)
        self.tree = RowTree()
        self.tree.set_columns(["Name", "Day"], [0, 64])
        self.tree.setHeaderHidden(True)
        self.tree.set_density(tokens.LIST_ROW, two_lines=two_lines)
        self.tree.setRootIsDecorated(False)
        self.tree.itemClicked.connect(self._clicked)
        self.tree.installEventFilter(self)
        lay.addWidget(self.tree, 1)

    def show_rows(self, rows: list[ws.Row], m, picked: str, commands: str = "") -> None:  # noqa: D401
        """Its rows for the task picked, and its commands at the top right."""
        self.rows, self.m, self.picked = rows, m, picked
        self.commands.setText(quiet_links(commands))
        self.commands.setVisible(bool(commands))
        self.draw()

    def shown_rows(self) -> list[ws.Row]:
        words = ws.words_of(self.filter.text())
        return [r for r in self.rows if ws.matches(r, words)] if words else list(self.rows)

    def draw(self) -> None:
        from docrepo.detail import esc

        t = self.tree
        chosen = t.currentItem().data(0, KEY_ROLE) if t.currentItem() is not None else None
        t.begin()
        shown = self.shown_rows()
        with t.building():
            for i, r in enumerate(shown):
                t.add_row(None, (self.key, i, r.href), [self.line_of(r), f'<span class="faint">{esc(r.day)}</span>'], tip=r.tip)
        if not shown:
            t.show_state(Empty(FIRST, self.empty if not self.rows else "Nothing here has those words. Esc clears the filter."), "")
        t.end(chosen)

    def line_of(self, r: ws.Row) -> Line:
        icon_name, colour = mark_icon(r.mark)
        arrow, tip = "", ""
        if self.m is not None and r.task and r.task != self.picked and r.task in self.m.tasks and self.picked in self.m.tasks:
            up = r.task in ws.above(self.m, self.picked)
            arrow = "↑" if up else "↳"
            tip = f"On {self.m.task(r.task).title}, {'above' if up else 'under'} the task picked"
        after = r.after.replace("&nbsp;", " ")
        count = "".join(ch for ch in after if ch.isdigit())
        title = r.name + (f" · {count}" if count and self.key == "emails" else "")
        if self.two_lines:
            return Line(title, icon=icon_name, icon_colour=colour, hint=arrow, hint_tip=tip, second=r.second or "")
        return Line(title, icon=icon_name, icon_colour=colour, muted=(r.second,) if r.second else (), hint=arrow, hint_tip=tip)

    def row_at(self, item: QTreeWidgetItem | None) -> ws.Row | None:
        key = item.data(0, KEY_ROLE) if item is not None else None
        if not (isinstance(key, tuple) and len(key) == 3):
            return None
        shown = self.shown_rows()
        return shown[key[1]] if 0 <= key[1] < len(shown) and shown[key[1]].href == key[2] else None

    def _clicked(self, item: QTreeWidgetItem, _column: int) -> None:
        r = self.row_at(item)
        if r is not None:
            self.opened.emit(r.href)

    def eventFilter(self, watched, event) -> bool:  # noqa: N802 - Qt's name
        """Enter on a row acts as its click."""
        if (watched is self.tree and event.type() == event.Type.KeyPress and event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter)
                and not (event.modifiers() & ~Qt.KeyboardModifier.KeypadModifier)):
            r = self.row_at(self.tree.currentItem())
            if r is not None:
                self.opened.emit(r.href)
                return True
        return super().eventFilter(watched, event)

    def select_href(self, href: str) -> bool:
        """The row with ``href`` chosen again (Alt+Left back to the page it came from)."""
        for item in self.tree.items():
            key = item.data(0, KEY_ROLE)
            if isinstance(key, tuple) and len(key) == 3 and key[2] == href:
                self.tree.setCurrentItem(item)
                self.tree.scrollToItem(item)
                return True
        return False

    def keyPressEvent(self, event) -> None:  # noqa: N802 - Qt's name
        """Esc in the filter clears it (decision 679); with nothing in it, Esc goes on to the window, which closes."""
        if event.key() == Qt.Key.Key_Escape and self.filter.text():
            event.accept()
            self.filter.clear()
            return
        super().keyPressEvent(event)

    def text(self) -> str:
        return "\n".join(f"{r.name} {r.second} {r.day}".strip() for r in self.shown_rows())


class AtHandView(PageView):
    """At hand's rows (decision 1325), drawn as HTML (``workspace.at_hand_html``): a file's row arms its card when the
    pointer rests on it (``file_cards``, a ``file_card.FileCards``), as a task's link arms a task's card on a page."""

    def __init__(self) -> None:
        super().__init__()
        self.setObjectName("wsAtHandPage")
        self.setOpenLinks(False)
        self.setOpenExternalLinks(False)
        self.document().setDefaultStyleSheet(page_css())
        self.document().setDocumentMargin(2)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.file_cards = None
        self._filed = ""

    def _card_at(self, pos: QPoint) -> None:
        cards = self.file_cards
        href = self.anchorAt(pos)
        if cards is None or not href.startswith("wsfile:") or not cards.on():
            if self._filed and cards is not None:
                cards.left(self)
            self._filed = ""
            return
        if href == self._filed and cards.source is self:
            return
        self._filed = href
        where = self.cursorForPosition(pos).position()
        cards.spot(self, lambda: self._link_line(where), href.removeprefix("wsfile:"))

    def leaveEvent(self, event) -> None:  # noqa: N802 - Qt's name
        if self._filed and self.file_cards is not None:
            self.file_cards.left(self)
        self._filed = ""
        super().leaveEvent(event)

    def viewportEvent(self, event) -> bool:  # noqa: N802 - Qt's name
        """A file's row's tooltip is its card's, while the cards are on."""
        if (event.type() == QEvent.Type.ToolTip and self.file_cards is not None and self.file_cards.on()
                and self.anchorAt(event.pos()).startswith("wsfile:")):
            QToolTip.hideText()
            return True
        return super().viewportEvent(event)


__all__ = ["AtHandView", "KEYS", "ListPage", "PAGES", "PageTabs", "ScopeLine", "mark_icon", "page_keys", "quiet_links"]
