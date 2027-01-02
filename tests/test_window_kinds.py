"""The kinds of window told apart (release 5.323, the design workspace's ``docs/mods/email-notes-2026-12-28-plan.md``,
decisions 1594 to 1597): the seven kinds, their titles, icons and lines, every window of Libra's own one of them, and the
line taking nothing from what's under it. The colours' contrast is ``test_colours``'s."""
from __future__ import annotations

import ast
import os
import types
from datetime import datetime
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest  # noqa: E402
from PySide6.QtCore import QPoint, QRect, Qt  # noqa: E402
from PySide6.QtGui import QColor  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication, QDialog, QPushButton, QVBoxLayout, QWidget  # noqa: E402

from libra.config import Settings  # noqa: E402
from libra.ui import app_icon, look, tokens, window_kinds, work_window  # noqa: E402
from libra.ui.browse_window import BrowseWindow  # noqa: E402
from libra.ui.capture_window import CaptureWindow  # noqa: E402
from libra.ui.context import AppContext  # noqa: E402
from libra.ui.log_progress import LogProgress  # noqa: E402
from libra.ui.window_kinds import KINDS, LINE, dress, line_of, title  # noqa: E402

UI = Path(window_kinds.__file__).parent
AT = datetime(2026, 10, 8, 14, 10)
RIGGING = "T000006"
SEVEN = ("capture", "browse", "work", "progress", "meeting", "copilot", "lookup")


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def light():
    before = tokens.theme()
    tokens.use("light")
    yield
    tokens.use(before)


@pytest.fixture
def browse(qapp, sample_root):
    conn, root, fs = sample_root
    ctx = AppContext(conn, root, fs, Settings(me="P001"), now=lambda: AT)
    capture = CaptureWindow(ctx)
    w = BrowseWindow(ctx, capture)
    w.show_browse()
    yield w
    for win in list(w.work_windows.values()):
        win.close()
    capture.deleteLater()
    w.deleteLater()


def settle() -> None:
    for _ in range(5):
        QApplication.processEvents()


def tile(k) -> tuple[QColor, QColor]:
    """The two colours a kind's tile runs between (release 5.346, decision 1793): its own and a lighter tint of it, or the
    logo's teal and mint on the main window's and the Today panel's."""
    if k.glyph is None or k.colour == "brand":
        return QColor(tokens.LIGHT["brand"]), QColor(tokens.LIGHT["brand_b"])
    near = QColor(tokens.LIGHT[k.colour])
    return near, app_icon._mixed(near, app_icon.TINT)


def on_tile(c: QColor, near: QColor, far: QColor) -> bool:
    """Whether a pixel is somewhere on the way from ``near`` to ``far``."""
    return c.alpha() == 255 and any(
        all(abs(got - (a + (b - a) * i / 40)) <= 4 for got, a, b in zip(c.getRgb()[:3], near.getRgb()[:3], far.getRgb()[:3], strict=True))
        for i in range(41))


# ---- the kinds, their words and their icons ----
def test_there_are_seven_kinds_and_the_today_panels_icon():
    assert tuple(KINDS) == (*SEVEN, "today")
    assert len({KINDS[k].colour for k in SEVEN}) == len({KINDS[k].glyph for k in KINDS}) - 1 == 7


def test_a_title_starts_with_its_kind():
    assert title("work", "Replace pump seals") == "Work · Replace pump seals"
    assert title("meeting", "Confirm", "Weekly review") == "Meeting · Confirm · Weekly review"
    assert title("browse") == "Libra" and title("capture") == "Capture" and title("progress") == "Log progress"
    assert title("lookup", "Quick summary", "") == "Look up · Quick summary"
    assert title("work", " Replace\nthe  seals ") == "Work · Replace the seals"


def test_each_icon_is_drawn_from_16_to_256_px_with_its_own_glyph(qapp):
    seen = set()
    for kind, k in KINDS.items():
        sizes = {s.width() for s in window_kinds.kind_icon(kind).availableSizes()}
        assert min(sizes) == 16 and max(sizes) == 256 and {20, 24, 32, 48} <= sizes, kind
        image = window_kinds.kind_icon(kind).pixmap(16, 16).toImage()
        pixels = [image.pixelColor(x, y) for x in range(16) for y in range(16)]
        assert sum(c.lightness() > 230 and c.alpha() == 255 for c in pixels) >= 12, kind  # the glyph holds at 16 px
        near, far = tile(k)
        assert sum(on_tile(c, near, far) for c in pixels) >= 60, kind  # on its own colour
        seen.add(tuple(c.lightness() > 200 for c in pixels))
    assert len(seen) == len(KINDS)


def test_the_main_windows_icon_is_libras_own_and_no_icon_changes_with_the_theme(qapp, light):
    was = {k: window_kinds.kind_icon(k).pixmap(32, 32).toImage() for k in KINDS}
    assert was["browse"] == app_icon.draw(32).toImage() != was["capture"]
    window_kinds.kind_icon.cache_clear()
    tokens.use("dark")
    assert all(window_kinds.kind_icon(k).pixmap(32, 32).toImage() == was[k] for k in KINDS)


# ---- every window is one of them ----
def test_every_window_with_a_title_bar_is_dressed():
    """A new window of Libra's own has to be given a kind: each class made with ``Qt.WindowType.Window`` and no parent
    calls ``dress`` as it's made, and none names itself without its kind."""
    made, undressed = [], []
    for path in sorted(UI.rglob("*.py")):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if not isinstance(node, ast.ClassDef):
                continue
            words = ast.unparse(node)
            if "super().__init__(None, Qt.WindowType.Window)" in words or "super().__init__(None, Qt.WindowType.Window |" in words:
                made.append(node.name)
                if "dress(self, " not in words or "self.setWindowTitle('" in words:
                    undressed.append(node.name)
    assert undressed == [] and len(made) >= 15, made


def test_the_windows_say_their_kind(browse):
    assert browse.windowTitle() == "Libra" and line_of(browse).kind == "browse"
    assert browse.capture.windowTitle() == "Capture" and line_of(browse.capture).kind == "capture"
    win = work_window.open_work_window(browse, RIGGING)
    settle()
    assert win.windowTitle() == f"Work · {browse.model().task(RIGGING).title}" and line_of(win).kind == "work"
    lp = LogProgress(types.SimpleNamespace(ctx=browse.ctx))
    assert lp.windowTitle() == "Log progress" and line_of(lp).kind == "progress"
    icons = {w.windowIcon().cacheKey() for w in (browse, browse.capture, win, lp)}
    assert len(icons) == 4
    lp.deleteLater()


# ---- the line ----
def test_the_line_lies_over_the_windows_top_and_moves_nothing(browse, light):
    """3 px in the kind's colour over the full width, after the window's parts are drawn again and it's resized; the
    window's least size and its parts' places are what they are without it."""
    win = work_window.open_work_window(browse, RIGGING)
    settle()
    line = line_of(win)
    win.redraw()
    win.resize(win.width() + 40, win.height())
    settle()
    assert line.geometry() == QRect(0, 0, win.width(), LINE) and LINE == 3
    widgets = [c for c in win.children() if isinstance(c, QWidget)]
    assert widgets[-1] is line
    image = win.grab().toImage()
    k = image.devicePixelRatio()
    for x in (0, win.width() // 2, win.width() - 1):
        assert image.pixelColor(int(x * k), int(k)).name() == tokens.LIGHT["kind_work"]
        assert image.pixelColor(int(x * k), int((LINE + 1) * k)).name() != tokens.LIGHT["kind_work"]
    least, place = win.minimumSizeHint(), win.workspace.geometry()
    line.setParent(None)
    settle()
    assert win.minimumSizeHint() == least and win.workspace.geometry() == place
    tokens.use("dark")
    assert tokens.colour("kind_work") != tokens.LIGHT["kind_work"]


def test_the_line_takes_no_click_and_no_focus(qapp):
    w = QWidget(None, Qt.WindowType.Window)
    lay = QVBoxLayout(w)
    lay.setContentsMargins(0, 0, 0, 0)
    dress(w, "meeting", "Confirm")
    pressed: list[int] = []
    button = QPushButton("Under it")
    button.setFixedHeight(60)
    button.clicked.connect(lambda _=False: pressed.append(1))
    lay.addWidget(button)
    w.resize(200, 60)
    w.show()
    settle()
    assert w.childAt(QPoint(50, 1)) is button and line_of(w).focusPolicy() == Qt.FocusPolicy.NoFocus
    QTest.mouseClick(w.windowHandle(), Qt.MouseButton.LeftButton, pos=QPoint(50, 1))
    assert pressed == [1]
    w.deleteLater()


def test_a_frameless_windows_line_sits_inside_its_edge(qapp):
    w = QWidget(None, Qt.WindowType.Tool | Qt.WindowType.FramelessWindowHint)
    dress(w, "capture", "Pinned")
    w.resize(300, 90)
    w.show()
    settle()
    assert w.windowTitle() == "Capture · Pinned" and line_of(w).geometry() == QRect(1, 1, 298, LINE)
    w.deleteLater()


# ---- dialogs (decision 1594) ----
def test_a_dialog_takes_the_icon_and_line_of_the_window_its_over_and_keeps_its_title(qapp):
    over = QWidget(None, Qt.WindowType.Window)
    dress(over, "work", "Rigging plan")
    inside = QWidget(over)
    dialog, alone = QDialog(inside), QDialog()
    dialog.setWindowTitle("Edit task T000006")
    for _ in range(2):  # shown again, it isn't dressed twice
        look.dress_window(dialog)
    look.dress_window(alone)
    lines = dialog.findChildren(window_kinds.KindLine)
    assert [x.kind for x in lines] == ["work"] and dialog.windowTitle() == "Edit task T000006"
    assert dialog.windowIcon().cacheKey() == over.windowIcon().cacheKey()
    assert line_of(alone) is None
    asked = QDialog(over)
    look.floating(asked)  # a confirmation, with no title bar: nothing added
    look.dress_window(asked)
    assert line_of(asked) is None
    over.deleteLater()
    alone.deleteLater()


def test_a_kinds_colour_is_read_when_the_line_is_drawn(qapp, light):
    w = QWidget(None, Qt.WindowType.Window)
    dress(w, "lookup", "File search")
    w.resize(100, 40)
    seen = []
    for theme in ("light", "dark"):
        tokens.use(theme)
        seen.append(QColor(w.grab().toImage().pixelColor(10, 1)).name())
    assert seen == [tokens.LIGHT["kind_lookup"], tokens.DARK["kind_lookup"]]
    w.deleteLater()
