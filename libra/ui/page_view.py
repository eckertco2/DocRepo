"""The browse tool's detail pane: a QTextBrowser that draws the small pictures a task page names (release 5.21, the visual
overhaul's O9), and says when its width crosses one at which the task page lays itself out differently.

The page's HTML comes from ``libra/detail.py``, which has no Qt in it. Qt's rich text has no rounded shapes, so the
page names its pictures and this view draws them:

- ``avatar:TB``, a person's initials in a circle; ``avatar:me``, the owner, as a figure;
- ``mark:ip``, a task's state (``ns``, ``ip``, ``pk`` or ``cl``), from the state icons;
- ``progress:1:4``, a thin bar, 1 of 4 filled;
- ``timing:...``, a lane of a template's chart, or its ruler (release 5.51);
- ``chev:right`` and ``chev:down``, the icons' chevrons for a fold or a menu (release 5.59);
- ``lk:link``, ``lk:folder``, ``lk:note``, ``lk:ref`` and ``lk:pin``, the marks of the Links group's rows (release 5.67), and
  ``lk:decision``, a decision's in the Decisions section (release 5.124);
- ``ft:pdf``, ``ft:sheet`` and the other file types, a file's mark in its type's colour, for the Files group (release 5.114);
  ``ftr:sheet``, a link to a file's: the same mark with the work window's ring round it (release 5.278, decision 1333).

Since release 5.243 (decision 1081) a file's link drags out of the page into another program as a copy, when its owner
says what the link carries (``drag_out``, through ``libra/ui/file_drag.py``).

Since release 5.228 (the design workspace's ``docs/mods/views-standard-plan.md``, 956's rule) the pointer resting on a task
tile's title or a task's link shows the task's card, when its owner gives it the cards (``task_cards``, a
``browse_cards.BrowseCards``): beside the link's line across the page, after Windows' hover time, gone when the pointer
leaves the link. A click still goes to the task's page.
"""
from __future__ import annotations

from urllib.parse import unquote

from collections.abc import Callable

from PySide6.QtCore import QEvent, QMimeData, QPoint, QPointF, QRect, QRectF, QSize, Qt, QUrl, Signal
from PySide6.QtGui import QColor, QFont, QImage, QPainter, QPainterPath, QPen, QTextCursor, QTextDocument
from PySide6.QtWidgets import QApplication, QTextBrowser, QToolTip

from libra.detail import PROGRESS_WIDTH, RING_MARK, SIDE_BY_SIDE, WIDE_PAGE
from libra.file_rows import type_colour, type_icon
from libra.ui import file_drag, tokens
from libra.ui.icons import tinted
from libra.ui.timing_chart import picture as timing_picture

AVATAR = 20
MARK = 14
PROGRESS_HEIGHT = 4
#: The state marks' colours: secondary text, the accent, Parked's, and secondary text again.
#: A state's mark in its colour as well as its shape (release 5.185, the redesign's decision 858): not started in the third grey,
#: in progress the accent, parked violet, closed green. co: a collection's folder (release 5.167).
MARK_COLOURS = {"ns": "text3", "ip": "accent", "pk": "parked", "cl": "success", "co": "text3"}


def layout_of(width: int) -> int:
    """Which way a task page of this width lays itself out: stacked, When and Who side by side, or two columns."""
    return 2 if width >= WIDE_PAGE else 1 if width >= SIDE_BY_SIDE else 0


def _colour(name: str) -> QColor:
    return QColor(tokens.active().get(name, name))


def _canvas(width: int, height: int, scale: float) -> tuple[QImage, QPainter]:
    image = QImage(round(width * scale), round(height * scale), QImage.Format.Format_ARGB32_Premultiplied)
    image.fill(Qt.GlobalColor.transparent)
    image.setDevicePixelRatio(scale)
    painter = QPainter(image)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    return image, painter


def avatar(key: str, scale: float) -> QImage:
    """Initials in a neutral circle, or the owner's figure on the selected tint."""
    image, p = _canvas(AVATAR, AVATAR, scale)
    me = key == "me"
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(_colour("selected" if me else "pressed"))
    p.drawEllipse(QRectF(0, 0, AVATAR, AVATAR))
    if me:
        p.drawPixmap(QPointF(3, 3), tinted("person", tokens.colour("accent"), AVATAR - 6, scale))
    else:
        font = QFont("Segoe UI")
        font.setPixelSize(tokens.MARK_PX)  # as large as two letters fit in the circle; it's a mark, with the name beside it
        font.setWeight(QFont.Weight.DemiBold)
        p.setFont(font)
        p.setPen(_colour("text"))
        p.drawText(QRectF(0, 0, AVATAR, AVATAR), Qt.AlignmentFlag.AlignCenter, key[:2])
    p.end()
    return image


def mark(state: str, scale: float) -> QImage:
    image, p = _canvas(MARK, MARK, scale)
    colour = MARK_COLOURS.get(state, "text2")
    name = {"co": "folder", "pr": "kind-project", "prc": "kind-project"}.get(state, f"state-{state}")  # a project's (release 5.340)
    p.drawPixmap(QPointF(0, 0), tinted(name, tokens.active().get(colour, colour), MARK, scale))
    p.end()
    return image


#: The Links group's marks (release 5.67), and the Decisions section's (release 5.124): the icon each draws, and its colour.
LINK_MARKS = {"link": ("link", "text2"), "folder": ("folder", "text2"), "note": ("note", "text2"), "ref": ("link", "accent"), "pin": ("pin", "accent"),
              "decision": ("decision", "text2"), "meeting": ("calendar", "text2"),  # a meeting's mark (release 5.140)
              # All notes' pencil and a run of files' paperclip (release 5.157, the notes topics plan's decisions 715 and 716).
              "edit": ("edit", "text2"), "attach": ("attach", "text2")}


def link_mark(key: str, scale: float) -> QImage:
    name, colour = LINK_MARKS[key]
    image, p = _canvas(MARK, MARK, scale)
    p.drawPixmap(QPointF(0, 0), tinted(name, tokens.colour(colour), MARK, scale))
    p.end()
    return image


#: A file's type mark (release 5.114, decision 429): drawn at the size the lists draw it, in its type's colour.
FILE_MARK = 16


def file_mark(kind: str, scale: float) -> QImage:
    image, p = _canvas(FILE_MARK, FILE_MARK, scale)
    p.drawPixmap(QPointF(0, 0), tinted(type_icon(kind), tokens.colour(type_colour(kind)), FILE_MARK, scale))
    p.end()
    return image


def ringed_file_mark(kind: str, scale: float) -> QImage:
    """A link to a file's mark on the task page (release 5.278, the design workspace's docs/mods/file-navigation-plan.md,
    decision 1333): the ``ft:`` mark with the ring the work window's Files table draws round it (``tree_view``'s, decision
    1323), a 1 px circle in the third grey, ``RING_GAP`` off the mark; ``RING_MARK`` square, the mark in its middle."""
    from libra.ui.tree_view import RING_GAP

    image, p = _canvas(RING_MARK, RING_MARK, scale)
    off = (RING_MARK - FILE_MARK) / 2
    p.drawPixmap(QPointF(off, off), tinted(type_icon(kind), tokens.colour(type_colour(kind)), FILE_MARK, scale))
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.setPen(QPen(_colour("text3"), 1))
    centre = RING_MARK / 2
    p.drawEllipse(QPointF(centre, centre), FILE_MARK / 2 + RING_GAP, FILE_MARK / 2 + RING_GAP)
    p.end()
    return image


#: A tile's marks on a page (release 5.138, the task tile plan's decisions 566 to 570): the icon each draws, its colour and size.
TILE_MARKS = {"sun": ("sun", "text2", 14), "agenda": ("agenda", "text2", 14), "waiting": ("waiting", "text2", 14),
              "waiting-late": ("waiting", "caution", 14), "urgent": ("urgent", "critical", 13), "parents": ("parents", "text2", 13),
              "blank": ("", "", 14), "kind-parent": ("kind-parent", "text2", 12), "kind-routine": ("kind-routine", "text2", 12),  # 5.168
              "kind-project": ("kind-project", "project", 12)}  # a project's mark (release 5.221, decision 977), teal since 5.340


def tile_mark(key: str, scale: float) -> QImage:
    name, colour, size = TILE_MARKS[key]
    image, p = _canvas(size, size, scale)
    if name:
        p.drawPixmap(QPointF(0, 0), tinted(name, tokens.colour(colour), size, scale))
    p.end()
    return image


def chevron(direction: str, scale: float) -> QImage:
    image, p = _canvas(MARK, MARK, scale)
    p.drawPixmap(QPointF(0, 0), tinted(f"chevron-{direction}", tokens.colour("text2"), MARK, scale))
    p.end()
    return image


def progress(done: int, total: int, width: int, scale: float) -> QImage:
    """A thin bar on the hover grey, the closed share filled in the gradient (the success green until release 5.346)."""
    image, p = _canvas(width, PROGRESS_HEIGHT, scale)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(_colour("pressed"))
    p.drawRoundedRect(QRectF(0, 0, width, PROGRESS_HEIGHT), tokens.RADIUS_BAR, tokens.RADIUS_BAR)
    if total and done:
        part = QRectF(0, 0, width * min(done, total) / total, PROGRESS_HEIGHT)
        p.setBrush(tokens.mark_fill(part))
        p.drawRoundedRect(part, tokens.RADIUS_BAR, tokens.RADIUS_BAR)
    p.end()
    return image


#: The quick summary's pictures (release 5.131): a priority's colour, the trend's size and the header's face.
BUCKET_COLOURS = {"critical": "pri_critical", "high": "pri_high", "medium": "pri_medium", "parking": "pri_parking", "none": "scroll"}
SPARK_W, SPARK_H, STACK_H, SWATCH, FACE = 120, 26, 12, 10, 40
FACE_ICONS = {"label": "labels", "agenda": "agenda", "tag": "tagged", "many": "people"}


def stack(counts: list[int], width: int, scale: float) -> QImage:
    """A label's bar on Where they stand (decision 532): its segments by priority, Critical first, 2 px apart, the far end
    rounded."""
    image, p = _canvas(width, STACK_H, scale)
    p.setPen(Qt.PenStyle.NoPen)
    total = sum(counts) or 1
    gaps = 2 * max(0, sum(1 for n in counts if n) - 1)
    x = 0.0
    shown = [(b, n) for b, n in zip(BUCKET_COLOURS, counts, strict=False) if n]
    for i, (bucket, n) in enumerate(shown):
        w = (width - gaps) * n / total
        p.setBrush(_colour(BUCKET_COLOURS[bucket]))
        if i == len(shown) - 1:
            p.drawRoundedRect(QRectF(x, 0, w, STACK_H), tokens.RADIUS_S, tokens.RADIUS_S)
            p.drawRect(QRectF(x, 0, min(w, 4), STACK_H))  # only the far end is rounded
        else:
            p.drawRect(QRectF(x, 0, w, STACK_H))
        x += w + 2
    p.end()
    return image


def spark(values: list[int], scale: float) -> QImage:
    """The open count's last weeks (decision 532): a line in the accent over a light fill, the last point marked."""
    image, p = _canvas(SPARK_W, SPARK_H, scale)
    if len(values) >= 2:
        lo, hi = min(values) - 1, max(values) + 1
        pts = [QPointF(2 + i * (SPARK_W - 6) / (len(values) - 1), 2 + (SPARK_H - 4) * (1 - (v - lo) / (hi - lo))) for i, v in enumerate(values)]
        area = QPainterPath(QPointF(pts[0].x(), SPARK_H))
        for pt in pts:
            area.lineTo(pt)
        area.lineTo(QPointF(pts[-1].x(), SPARK_H))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(_colour("info_bg"))
        p.drawPath(area)
        line = QPainterPath(pts[0])
        for pt in pts[1:]:
            line.lineTo(pt)
        p.setPen(QPen(_colour("accent"), 2))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawPath(line)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(_colour("accent"))
        p.drawEllipse(pts[-1], 3, 3)
    p.end()
    return image


def swatch(bucket: str, scale: float) -> QImage:
    image, p = _canvas(SWATCH, SWATCH, scale)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(_colour(BUCKET_COLOURS[bucket]))
    p.drawRoundedRect(QRectF(0, 0, SWATCH, SWATCH), tokens.RADIUS_BAR, tokens.RADIUS_BAR)
    p.end()
    return image


def face(key: str, scale: float) -> QImage:
    """The quick summary's header picture: a person's initials in a circle on the accent's tint, or a label's or an
    agenda's icon on a grey rounded square."""
    image, p = _canvas(FACE, FACE, scale)
    p.setPen(Qt.PenStyle.NoPen)
    if key in FACE_ICONS:  # a label's, an agenda's, a tag's or several's mark (release 5.131)
        p.setBrush(_colour("base"))
        p.drawRoundedRect(QRectF(0, 0, FACE, FACE), tokens.RADIUS_L, tokens.RADIUS_L)
        p.drawPixmap(QPointF(10, 10), tinted(FACE_ICONS[key], tokens.colour("text2"), 20, scale))
    else:
        p.setBrush(_colour("info_bg"))
        p.drawEllipse(QRectF(0, 0, FACE, FACE))
        f = QFont("Segoe UI", tokens.INITIALS)
        f.setWeight(QFont.Weight.DemiBold)
        p.setFont(f)
        p.setPen(_colour("accent"))
        p.drawText(QRectF(0, 0, FACE, FACE), Qt.AlignmentFlag.AlignCenter, key[:3])
    p.end()
    return image


def edge(bucket: str, scale: float) -> QImage:
    """A row's priority at its left edge (release 5.81's mark), 3 by 18, on the quick summary's rows."""
    image, p = _canvas(3, 18, scale)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(_colour(BUCKET_COLOURS[bucket]))
    p.drawRoundedRect(QRectF(0, 0, 3, 18), tokens.RADIUS_EDGE, tokens.RADIUS_EDGE)
    p.end()
    return image


def _ints(text: str) -> list[int] | None:
    try:
        return [int(x) for x in text.split(",") if x != ""]
    except ValueError:
        return None


def picture(url: QUrl, scale: float) -> QImage | None:
    """The picture a page names, or None for any other address."""
    kind, key = url.scheme(), unquote(url.path())
    if kind == "stack":  # "stack:0,2,2,0,0:300", the quick summary's bars (release 5.131)
        counts, _, width = key.partition(":")
        values = _ints(counts)
        return stack(values, max(4, min(int(width), 800)), scale) if values and width.isdigit() and len(values) == len(BUCKET_COLOURS) else None
    if kind == "spark":
        values = _ints(key)
        return spark(values, scale) if values else None
    if kind == "swatch" and key in BUCKET_COLOURS:
        return swatch(key, scale)
    if kind == "face" and key:
        return face(key, scale)
    if kind == "edge" and key in BUCKET_COLOURS and key != "none":
        return edge(key, scale)
    if kind == "avatar" and key:
        return avatar(key, scale)
    if kind == "mark" and key in MARK_COLOURS:
        return mark(key, scale)
    if kind == "progress":
        try:
            done, total = (int(x) for x in key.split(":"))
        except ValueError:
            return None
        return progress(done, total, PROGRESS_WIDTH, scale)
    if kind == "timing":
        return timing_picture(key, scale)
    if kind == "tm" and key in TILE_MARKS:
        return tile_mark(key, scale)
    if kind == "chev" and key in ("right", "down"):
        return chevron(key, scale)
    if kind == "lk" and key in LINK_MARKS:
        return link_mark(key, scale)
    if kind == "ft" and key.isalpha():
        return file_mark(key, scale)
    if kind == "ftr" and key.isalpha():
        return ringed_file_mark(key, scale)
    return None


class PageView(QTextBrowser):
    """The detail pane. ``layout_changed`` fires when a resize takes the page across SIDE_BY_SIDE or WIDE_PAGE, so the
    browse window can draw a task page again in its other layout."""

    layout_changed = Signal()

    def __init__(self) -> None:
        super().__init__()
        self._images: dict[tuple[str, float], QImage] = {}
        self._layout = -1
        #: A right-click on a link (release 5.138, the task tile plan's decision 577): given its address and where, it shows a
        #: menu and says True, as the browse window does for a task's ``task:`` or ``state:`` link; else the page's own menu.
        self.link_menu: Callable[[str, QPoint], bool] | None = None
        #: A file's link dragged out (release 5.243, decision 1081): given a link's address, the data its drag carries
        #: (``file_drag``), or None when it doesn't drag, so the press selects text as before. None: no link drags.
        self.drag_out: Callable[[str], QMimeData | None] | None = None
        self._press: tuple[QPoint, str] | None = None  # a left press on a link: where, and its address
        self._dragged = False  # a drag started: its release opens nothing
        #: The task card (release 5.228, 956's rule): the window's ``browse_cards.BrowseCards``, armed by a ``task:`` link the
        #: pointer rests on. None keeps the links' own tooltips only.
        self.task_cards = None
        self._carded = ""  # the task link the card was last armed for

    def page_width(self) -> int:
        """The width the page's HTML has: the viewport's, less the document's margins."""
        return self.viewport().width() - 2 * round(self.document().documentMargin())

    def loadResource(self, kind: int, url: QUrl):  # noqa: N802 - Qt's name
        if getattr(kind, "value", kind) == QTextDocument.ResourceType.ImageResource.value:
            scale = max(1.0, self.devicePixelRatioF())
            key = (url.toString(), scale)
            if key not in self._images:
                image = picture(url, scale)
                if image is None:
                    return super().loadResource(kind, url)
                self._images[key] = image
            return self._images[key]
        return super().loadResource(kind, url)

    def contextMenuEvent(self, event) -> None:  # noqa: N802 - Qt's name
        href = self.anchorAt(event.pos())
        if href and self.link_menu is not None and self.link_menu(href, event.globalPos()):
            event.accept()
            return
        super().contextMenuEvent(event)

    # ---- a file's link dragged out (release 5.243, decision 1081) ----
    def mousePressEvent(self, event) -> None:  # noqa: N802 - Qt's name
        self._press, self._dragged = None, False  # a release a drag left behind is never waited for past the next press
        if event.button() == Qt.MouseButton.LeftButton and self.drag_out is not None:
            pos = event.position().toPoint()
            href = self.anchorAt(pos)
            if href:
                self._press = (pos, href)
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:  # noqa: N802 - Qt's name
        """Past the drag distance from a press on a link that drags, a drag starts; a click still opens or shows. With no
        button held, a task's link under the pointer arms its card (release 5.228)."""
        if event.buttons() == Qt.MouseButton.NoButton:
            self._card_at(event.position().toPoint())
        if self._press is not None and event.buttons() & Qt.MouseButton.LeftButton:
            at, href = self._press
            if (event.position().toPoint() - at).manhattanLength() >= QApplication.startDragDistance():
                self._press = None
                mime = self.drag_out(href) if self.drag_out is not None else None
                if mime is not None:
                    self._dragged = True
                    event.accept()
                    file_drag.start(self, mime)
                    return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802 - Qt's name
        self._press = None
        if self._dragged:  # the drag's own release: no click on the link
            self._dragged = False
            event.accept()
            return
        super().mouseReleaseEvent(event)

    # ---- the task card on a task's link (release 5.228, 956's rule) ----
    def _card_at(self, pos: QPoint) -> None:
        """The pointer is at ``pos`` in the viewport: on a ``task:`` link, its task's card is armed; off it, what the page
        armed goes."""
        cards = self.task_cards
        if cards is None:
            return
        href = self.anchorAt(pos)
        task_id = href.removeprefix("task:") if href.startswith("task:") else ""
        if not task_id or not cards.on():
            self._card_left()
            return
        if href == self._carded and cards.source is self:
            return
        self._carded = href
        where = self.cursorForPosition(pos).position()
        cards.spot(self, lambda: self._link_line(where), task_id)

    def _link_line(self, where: int) -> QRect | None:
        """The line a link is on, across the page, on the screen: where the card goes beside it. None once the page is
        hidden, or the line is scrolled out of sight."""
        view, last = self.viewport(), self.document().characterCount() - 1
        if not self.isVisible() or where > last:
            return None
        cur = QTextCursor(self.document())
        cur.setPosition(max(0, where))
        line = self.cursorRect(cur)
        if not view.rect().intersects(line):
            return None
        return QRect(view.mapToGlobal(QPoint(0, line.top())), QSize(view.width(), line.height()))

    def _card_left(self) -> None:
        if self._carded and self.task_cards is not None:
            self.task_cards.left(self)
        self._carded = ""

    def leaveEvent(self, event) -> None:  # noqa: N802 - Qt's name
        self._card_left()
        super().leaveEvent(event)

    def viewportEvent(self, event) -> bool:  # noqa: N802 - Qt's name
        """A task link's tooltip is the card's, while the cards are on, as a list's tile row's is."""
        if (event.type() == QEvent.Type.ToolTip and self.task_cards is not None and self.task_cards.on()
                and self.anchorAt(event.pos()).startswith("task:")):
            QToolTip.hideText()
            return True
        return super().viewportEvent(event)

    def resizeEvent(self, event) -> None:  # noqa: N802 - Qt's name
        super().resizeEvent(event)
        now = layout_of(self.page_width())
        if self._layout not in (-1, now):
            self._layout = now
            self.layout_changed.emit()
        self._layout = now


class FitPageView(PageView):
    """A part of the task page as tall as its HTML, with no scroll bar of its own (release 5.25; here since 5.84, for
    the header's parts too)."""

    def __init__(self) -> None:
        super().__init__()
        self.setObjectName("fitView")
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setOpenLinks(False)
        self.setOpenExternalLinks(False)
        self.document().documentLayout().documentSizeChanged.connect(lambda _: self._fit())

    def set_margins(self, left: int, top: int, right: int, bottom: int, inner: int = 4) -> None:
        """Margins round the HTML on each side, rather than the document's one margin for all four (release 5.84): the
        header's parts keep the page's left edge without the document margin's height above and below each."""
        self.document().setDocumentMargin(inner)
        self.setViewportMargins(max(0, left - inner), max(0, top - inner), max(0, right - inner), max(0, bottom - inner))
        self._fit()

    def page_width(self) -> int:
        return self.viewport().width() - 2 * round(self.document().documentMargin())

    def _fit(self) -> None:
        h = int(self.document().size().height()) + (self.height() - self.viewport().height())
        if h != self.height():
            self.setFixedHeight(max(h, 8))
