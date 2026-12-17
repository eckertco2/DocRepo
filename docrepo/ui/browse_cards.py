"""A task's card in the browse window (release 5.218, the design workspace's ``docs/mods/card-and-now-plan.md``, decisions
942 to 946): the Today side panel's card (release 5.200, ``ui/task_preview.py``) on every task tile here.

``BrowseCards`` is the browse window's one controller, a ``task_preview.TaskPreview`` whose card the browse window owns.
Its clients (decision 942):

- **the lists' rows**: every row that's a task tile (a ``tree_view.Line`` with ``tile`` and a ("task", id) key), in the
  task tree, label groups, Review, the Today view with its Due rows and Now, Agendas and search's task rows.
  ``RowTree`` tells it the row the pointer has come onto (``row``), away from the spots that say something of their own,
  and None when the pointer leaves the rows, the list scrolls or is drawn again, a drag starts or the list is hidden
  (decision 943). The card goes beside the row across the list: on the right, over the detail page's edge, else on the
  left (``PreviewCard.place``). Under its facts, the row's own words that the card doesn't say (decision 944): its
  ``NOTE_ROLE`` (the Today view's "Added Mon", "Urgent: due Fri"), "Working on it" on Now, and a two-line row's second
  line (a search result's, an agenda item's note).
- **tiles that are widgets of their own**: Priorities' cards and the rows inside them, and the work window's chain cards,
  which call ``widget`` on enter and ``left`` on leave.
- **tasks drawn inside a widget** (release 5.228, the design workspace's ``docs/mods/views-standard-plan.md``, 956's
  rule): the Timeline's rows, whose tooltip's dates, hours and people become the card's note, and a page's task tiles and
  task links (``page_view.PageView``), in the browse window and the quick summary. Each calls ``spot`` with the place it
  rests on, and ``left`` when the pointer leaves it.

Since release 5.227 (the design workspace's ``docs/mods/work-window-plan.md``, decision 1006) each work window has a
controller of its own (``BrowseCards(browse, window=...)``), whose card that window owns: it arms while that window is
the active one, and goes when that window stops being it or hides, as the browse window's does for the browse window.

The card waits Windows' hover time (``task_preview.windows_hover_ms``), and goes on any press, key, wheel or drag in
DocRepo (the controller's own rule), when its window stops being the active one or hides, when another view is
picked, and while a menu or a popup is open it doesn't arm. Unlike the panel's, it isn't kept out of screen captures
(decision 946): the browse window itself isn't. Settings' "Show a card when the pointer rests on a task or a file" (decision
945, ``Settings.task_cards``) off, nothing arms it and every tile keeps its tooltip.
"""
from __future__ import annotations

from collections.abc import Callable
from typing import TYPE_CHECKING

from PySide6.QtCore import QEvent, QObject, QPoint, QRect, QSize
from PySide6.QtWidgets import QApplication, QTreeWidgetItem, QWidget

from docrepo.ui import task_preview

if TYPE_CHECKING:
    from docrepo.ui.browse_window import BrowseWindow
    from docrepo.ui.tree_view import RowTree

#: The Now rows' own words (decision 944): what their tooltip said, "Working on …", without the title the card has.
NOW_NOTE = "Working on it"


class BrowseCards(QObject):
    """A window's task card: armed by a list's tile row or a tile widget, shown after the hover time beside it, taken
    away by the controller's own rules and its window's (decision 943). ``window`` is the window whose tiles it serves
    and which owns the card: the browse window (by default), or a work window (release 5.227)."""

    def __init__(self, browse: BrowseWindow, window: QWidget | None = None) -> None:
        owner = window if window is not None else browse
        super().__init__(owner)
        self.window = owner
        self.browse = browse
        self.preview = task_preview.TaskPreview(browse.model, browse.today, lambda: task_preview.windows_hover_ms(), parent=self.window)
        #: What armed the card last: a list (``RowTree``) or a tile widget. A list's None, or a widget's leave, takes away
        #: only what it armed itself.
        self.source: QObject | None = None
        self.window.installEventFilter(self)

    def on(self) -> bool:
        """Settings' switch (decision 945)."""
        return bool(self.browse.ctx.settings.task_cards)

    def _may_arm(self) -> bool:
        """The card arms only with the switch on, its window the active one (as a tooltip shows only there), and no menu or
        popup open."""
        return self.on() and self.window.isActiveWindow() and QApplication.activePopupWidget() is None

    # ---- the lists' rows ----
    def row(self, tree: RowTree, item: QTreeWidgetItem | None) -> None:
        """The task tile's row the pointer rests on in ``tree`` (None for none): its card is armed, or what the list armed
        is taken away."""
        if item is None or not self._may_arm():
            if self.source is tree:
                self.hide()
            return
        self.arm_row(tree, item)

    def arm_row(self, tree: RowTree, item: QTreeWidgetItem) -> None:
        """Arm the card for a list's row: its task, the row across the list as the anchor, the row's own words as the note."""
        task_id = tree.row_task(item)
        if not task_id:
            return
        self.source = tree
        self.preview.show_for(lambda: row_rect(tree, item), task_id, None, row_note(item))

    # ---- tiles that are widgets ----
    def widget(self, w: QWidget, task_id: str, note: str = "") -> None:
        """The pointer came onto a tile that's a widget of its own (a Priorities card or a row inside one, a chain card):
        its task's card, beside it."""
        if not task_id or not self._may_arm():
            return
        self.source = w
        self.preview.show_for(lambda: widget_rect(w), task_id, None, note)

    # ---- tasks drawn inside a widget (release 5.228) ----
    def spot(self, source: QWidget, anchor: Callable[[], QRect | None], task_id: str, note: str = "") -> None:
        """The pointer rests on a task drawn inside ``source`` (a Timeline row, a page's task tile or link): its card, beside
        ``anchor``, the place on the screen, read again when it shows. Nothing to arm, what ``source`` armed goes."""
        if not task_id or not self._may_arm():
            if self.source is source:
                self.hide()
            return
        self.source = source
        self.preview.show_for(anchor, task_id, None, note)

    def left(self, w: QWidget) -> None:
        """The pointer left a tile widget, or the task it rested on inside one: what it armed goes."""
        if self.source is w:
            self.hide()

    def hide(self) -> None:
        """Nothing armed, and the card gone."""
        self.source = None
        self.preview.hide()

    def showing(self) -> bool:
        return self.preview.showing()

    def eventFilter(self, watched, event) -> bool:  # noqa: N802 - Qt's name: its window's own events
        if watched is self.window and event.type() in (QEvent.Type.WindowDeactivate, QEvent.Type.Hide):
            self.hide()
        return False


def row_rect(tree: RowTree, item: QTreeWidgetItem) -> QRect | None:
    """A row's line across the list, on the screen, where the card goes beside it; None once it's gone, scrolled out of
    sight or the list is hidden."""
    if not tree.isVisible() or not tree.indexFromItem(item).isValid():
        return None
    rect = tree.visualItemRect(item)
    view = tree.viewport()
    if not rect.isValid() or not view.rect().intersects(rect):
        return None
    return QRect(view.mapToGlobal(QPoint(0, rect.top())), QSize(view.width(), rect.height()))


def widget_rect(w: QWidget) -> QRect | None:
    """A tile widget's rectangle on the screen; None once it's hidden."""
    if not w.isVisible():
        return None
    return QRect(w.mapToGlobal(QPoint(0, 0)), w.size())


def row_note(item: QTreeWidgetItem) -> str:
    """A tile row's own words for the card's note (decision 944): its ``NOTE_ROLE``, "Working on it" on Now, and its
    second line in a two-line view; never its path, as Project and Under are on the card."""
    from docrepo.ui.tree_view import LINE_ROLE, NOTE_ROLE, NOW_ROLE

    line = item.data(0, LINE_ROLE)
    parts = [NOW_NOTE if item.data(0, NOW_ROLE) else "", item.data(0, NOTE_ROLE) or "", getattr(line, "second", None) or ""]
    return "\n".join(p for p in parts if p)
