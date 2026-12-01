"""A link dragged from a browser keeps its title (release 5.204, decision 908), in the capture window and the pinned
window, driven offscreen over the sample data. The drags are made by hand in the shape Edge and Chrome give one (its
address, its title in text/x-moz-url and the HTML, and the shortcut file a drop on the desktop would make); the
addresses are made up."""
from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from datetime import datetime  # noqa: E402

import pytest  # noqa: E402
from PySide6.QtCore import QMimeData, QUrl  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from docrepo import capacity, db, prompts  # noqa: E402
from docrepo.config import Settings  # noqa: E402
from docrepo.model import Model  # noqa: E402
from docrepo.sample import load_sample  # noqa: E402
from docrepo.ui.capture_window import CaptureWindow, link_labels, read_drop  # noqa: E402
from docrepo.ui.context import AppContext  # noqa: E402

NOW = datetime(2026, 11, 20, 9, 30)
PAGE = ("https://contoso.sharepoint.com/sites/Pumps/_layouts/15/Doc.aspx?sourcedoc=%7B5a1b%7D"
        "&wd=target%28Pumps.one%7C4f2c%2FSeal%20flush%20plan%7C9a1b%2F%29")
BOOKING = "https://crane.example.com/booking"
DESCRIPTOR = 'application/x-qt-windows-mime;value="FileGroupDescriptorW"'


def browser_drag(url: str, title: str, html: bool = True) -> QMimeData:
    """A link as a browser drags it: its address, ``text/x-moz-url`` (UTF-16, the address then its title), the anchor's
    HTML, and a FileGroupDescriptorW for its .url shortcut."""
    mime = QMimeData()
    mime.setUrls([QUrl(url)])
    mime.setData('application/x-qt-windows-mime;value="text/x-moz-url"', f"{url}\n{title}\x00".encode("utf-16-le"))
    mime.setData(DESCRIPTOR, b"\x01\x00\x00\x00")
    if html:
        mime.setHtml(f'<a href="{url}">{title} (HTML)</a>')
    return mime


def test_a_browsers_drag_is_a_link_with_its_title():
    mime = browser_drag(BOOKING, "Crane booking")
    assert read_drop(mime, links=True) == ("links", [BOOKING])  # its shortcut file doesn't make it a virtual file
    assert read_drop(mime) == ("", [])  # the full window's text box types it in, as before
    assert link_labels(mime) == {BOOKING: "Crane booking"}  # the browser's title before the HTML's words
    plain = QMimeData()
    plain.setUrls([QUrl(BOOKING)])
    plain.setHtml(f'<p>See <a href="{BOOKING}">the crane booking form</a></p>')
    assert link_labels(plain) == {BOOKING: "the crane booking form"}
    bare = QMimeData()
    bare.setUrls([QUrl(BOOKING)])
    bare.setHtml(f'<a href="{BOOKING}">{BOOKING}</a>')
    assert link_labels(bare) == {}  # only its address: no title
    zipped = QMimeData()
    zipped.setData(DESCRIPTOR, b"\x01\x00\x00\x00")  # a zip folder's file: still one DocRepo can't read
    assert read_drop(zipped, links=True) == ("virtual", [])


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def window(qapp, data_root, fs):
    conn = db.connect(fs, data_root)
    load_sample(conn)
    settings = Settings(me="P001")
    capacity.rebuild_all(conn, NOW.date(), settings)
    prompts.write_defaults(fs, data_root)
    ctx = AppContext(conn, data_root, fs, settings, notify=lambda t, m: None, now=lambda: NOW)
    w = CaptureWindow(ctx)
    w.show_capture(task="T000008")
    yield w
    QApplication.processEvents()
    w._items_timer.stop()
    w.hide()
    if w.pin_window is not None:
        w.pin_window.hide()
        w.pin_window.deleteLater()
    w.deleteLater()
    conn.close()


def test_dropped_on_the_window_it_keeps_its_title(window):
    mime = browser_drag(PAGE, "Seal flush plan - OneNote")
    window.dropped(*read_drop(mime, links=True), "", link_labels(mime))
    window.dropped("links", ["https://example.com/plain"])  # a drop with no words: listed as before
    assert [(e.row.name, e.row.path) for e in window.files] == [("Seal flush plan - OneNote", PAGE), ("example.com", "https://example.com/plain")]
    window.save()
    m = Model(window.ctx.conn)
    names = {d.original: d.name for d in m.documents.values() if d.original}
    assert names[PAGE] == "Seal flush plan - OneNote"  # a name it was given: kept, not read again from its address


def test_dropped_on_the_pinned_window_it_keeps_its_title(window):
    window.pin()
    mime = browser_drag(BOOKING, "Crane booking", html=False)
    # The pinned window's box hands it over with its words, as the window itself does.
    window.pin_window.text.dropped.emit(*read_drop(mime, links=True), "", link_labels(mime))
    assert [(e.row.name, e.row.path) for e in window.files] == [("Crane booking", BOOKING)]
