"""Links as files (mods log round 1, M0001): a web or SharePoint link kept as a document that DocRepo only copies."""
from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from datetime import date, datetime  # noqa: E402

import pytest  # noqa: E402
from PySide6.QtCore import QUrl  # noqa: E402
from PySide6.QtGui import QGuiApplication  # noqa: E402
from PySide6.QtWidgets import QApplication, QPushButton  # noqa: E402

from docrepo import edits  # noqa: E402
from docrepo.captures import read_content  # noqa: E402
from docrepo.config import Settings  # noqa: E402
from docrepo.detail import PageState  # noqa: E402
from docrepo.detail import Pages as DetailPages  # noqa: E402
from docrepo.links import is_link, link_name  # noqa: E402
from docrepo.model import Model  # noqa: E402
from docrepo.parse import parse_capture  # noqa: E402
from docrepo.save import CaptureDraft, FileRow, NewTaskFields, save_capture  # noqa: E402
from docrepo.text import plain_text  # noqa: E402
from docrepo.ui.browse_window import BrowseWindow  # noqa: E402
from docrepo.ui.capture_window import CaptureWindow  # noqa: E402
from docrepo.ui.context import AppContext  # noqa: E402

AT = datetime(2026, 10, 8, 14, 10)
SETTINGS = Settings(me="P001")
SPEC = "https://example.sharepoint.com/sites/Line1/Shared%20Documents/Seal%20kit%20spec%202026-11-30.pdf"
OFFICE = ("https://example.sharepoint.com/:w:/r/sites/Line1/_layouts/15/Doc.aspx?sourcedoc=%7B1234%7D"
          "&file=Pump%20datasheet.docx&action=default")


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


def save(sample_root, draft: CaptureDraft):
    conn, root, fs = sample_root
    return save_capture(conn, root, fs, SETTINGS, draft, AT)


def test_what_counts_as_a_link():
    assert is_link(SPEC) and is_link("  HTTP://example.com/a  ") and is_link(OFFICE)
    for text in ("See https://example.com", "https://example.com/a b", "ftp://example.com/a", "C:\\Docs\\a.pdf", "", None):
        assert not is_link(text)


def test_a_links_name():
    assert link_name(SPEC) == "Seal kit spec 2026-11-30.pdf"
    assert link_name(OFFICE) == "Pump datasheet.docx"  # SharePoint's file= names the file, not Doc.aspx
    assert link_name("https://Example.com/wiki/Pumps/") == "example.com"
    assert link_name("https://example.com/pages/Home.aspx?web=1") == "Home.aspx"
    assert len(link_name("https://example.com/" + "a" * 150 + ".pdf")) == 100


def test_link_lines_are_files_not_text():
    content = f"Order the seal kit by Friday.\n{SPEC}"
    assert plain_text(content) == "Order the seal kit by Friday."
    # Parse and populate skips the link's line, so the date in its address isn't read: the result is the sentence's alone.
    found = parse_capture(content, "new_task", date(2026, 10, 8), [], [], ())
    assert found == parse_capture("Order the seal kit by Friday.", "new_task", date(2026, 10, 8), [], [], ())
    assert (found.title, found.deadline) == ("Order the seal kit", date(2026, 10, 9))


def test_saving_a_link(sample_root):
    conn, root, _ = sample_root
    row = FileRow(link_name(SPEC), SPEC, "Vendor's seal kit spec.", save_a_copy=True, extract=True)
    r = save(sample_root, CaptureDraft(content=SPEC, task="T000008", types={"note"}, files=[row]))
    m = Model(conn)
    d = m.documents["D000005"]
    assert (d.name, d.original, d.description, d.text_status) == ("Seal kit spec 2026-11-30.pdf", SPEC, "Vendor's seal kit spec.", "none")
    c = m.captures[r.capture_id]
    # A capture whose only file is a link is typed, and listed by the link's name; nothing is copied or read.
    assert (c.source, c.title, c.documents[0].save_a_copy, c.documents[0].extract) == ("typed", "Seal kit spec 2026-11-30.pdf", False, False)
    # Since release 5.254 its folder holds its card alone (decision 1187): no text read, nothing saved.
    assert [p.name for p in (root / "Documents" / "D000005").iterdir()] == ["card.md"]
    assert not (root / "Tasks" / "T000008" / "Files" / "2026-10-08 Seal kit spec 2026-11-30.pdf").exists()
    assert r.problems == []
    assert f'"original":"{SPEC}"' in (root / "Captures" / "2026" / "10" / r.capture_id / "capture.md").read_text(encoding="utf-8")
    assert [f.kind for f in m.files_of("T000008") if f.document == "D000005"] == ["Link"]
    assert f"- Link: Seal kit spec 2026-11-30.pdf · `{SPEC}` · D000005" in (root / "Tasks" / "T000008" / "Task.md").read_text(encoding="utf-8")
    assert edits.source_of(root, m, "D000005") is None  # never handed to File Explorer
    # The same link again reuses its document; a link differing in case is another document.
    save(sample_root, CaptureDraft(task="T000008", types={"note"}, files=[FileRow("x", SPEC, "Rev B.")]))
    save(sample_root, CaptureDraft(task="T000008", types={"note"}, files=[FileRow("y", SPEC.replace("Line1", "LINE1"), "Other.")]))
    m = Model(conn)
    assert m.documents["D000005"].description == "Rev B." and m.documents["D000006"].original == SPEC.replace("Line1", "LINE1")


def test_a_new_task_with_a_link_keeps_it_out_of_its_description(sample_root):
    r = save(sample_root, CaptureDraft(content=f"Review the pump datasheet.\n{OFFICE}", types={"new_task"},
                                       new_task=NewTaskFields(title="Review the datasheet"), files=[FileRow(link_name(OFFICE), OFFICE, "Datasheet.")]))
    m = Model(sample_root[0])
    assert m.task(r.created_task).description == "Review the pump datasheet."
    assert [(f.kind, f.name) for f in m.files_of(r.created_task)] == [("Link", "Pump datasheet.docx")]


def test_the_pages_open_and_copy_a_link(sample_root):
    """Release 5.67 (round 6's decision 314): a link's name opens it, beside Copy link and Details. It was copy only."""
    conn, root, _ = sample_root
    save(sample_root, CaptureDraft(task="T000008", types={"note"}, files=[FileRow(link_name(SPEC), SPEC, "Vendor's seal kit spec.")]))
    m = Model(conn)
    pages = DetailPages(m, AT.date(), lambda cid: read_content(root, m.captures[cid]) or "", "P001", conn)
    files = pages.task_page("T000008", PageState(tab="files"))
    # Since release 5.278 (decision 1333) a link to a file is one of the Files rows, with the ring round its mark, and no
    # Details: its right-click has the link's menu, Rename… first.
    assert 'href="opendoc:D000005"' in files and 'href="copylink:D000005"' in files and 'src="ftr:pdf"' in files
    assert "show:doc:D000005" not in files
    doc = pages.document_page("D000005")
    assert "Link D000005" in doc and SPEC in doc and "never fetches links" in doc and "Saved copies" not in doc


def test_the_capture_window_takes_links(qapp, sample_root):
    conn, root, fs = sample_root
    ctx = AppContext(conn, root, fs, SETTINGS, notify=lambda t, m: None, now=lambda: AT)
    w = CaptureWindow(ctx)
    w.show_capture(task="T000008")
    try:
        w.content.setPlainText(f"Seal kit spec:\n{SPEC}")
        w._sync_paths()
        [entry] = w.files
        assert (entry.row.name, entry.row.path, entry.src) == ("Seal kit spec 2026-11-30.pdf", SPEC, "pasted")
        # A link is linked and can't change, so nothing here can be saved and there's no line saying where (release 5.145).
        assert entry.switch.fixed and not entry.switch.saved() and entry.extract.isHidden() and w.files_line.isHidden()
        assert w.focusWidget() is not entry.desc  # typing a link by hand isn't interrupted
        w.content.setPlainText("Seal kit spec:")
        w._sync_paths()
        assert w.files == []
        w.add_link_url("example.com/a")
        assert w.error.text().startswith("That isn't a link or a path") and w.files == []  # release 5.66's words
        w.add_link_url(OFFICE)
        w.add_link_url(OFFICE)
        assert len(w.files) == 1 and "is already added" in w.error.text()
        w.files[0].desc.setText("Pump datasheet.")
        w.save()
        d = Model(conn).documents["D000005"]
        assert (d.original, d.description) == (OFFICE, "Pump datasheet.")
    finally:
        w.deleteLater()


def test_a_links_row_shows_the_name_it_will_be_listed_by(qapp, sample_root):
    """Release 5.270 (the design workspace's docs/mods/file-navigation-plan.md, decision 1324): a link's row in the capture
    window names it as it will be listed, its app's mark beside it, and its empty description box says what the owner's
    words do for it. Nothing more is asked at a drop."""
    from docrepo.links import link_type
    from docrepo.ui.capture_window import LINK_WORDS

    conn, root, fs = sample_root
    ctx = AppContext(conn, root, fs, SETTINGS, notify=lambda t, m: None, now=lambda: AT)
    report = "https://app.powerbi.com/groups/me/reports/5e6f7a8b/ReportSection"
    folder = "https://example.sharepoint.com/sites/Ops/Shared%20Documents/Forms/AllItems.aspx?id=%2Fsites%2FOps%2FShared%20Documents%2FVendor%20data"
    w = CaptureWindow(ctx)
    w.show_capture(task="T000008")
    try:
        w.add_link_url(report, "Turnaround dashboard - Power BI")  # dropped from a browser, with the page's title
        w.add_link_url(OFFICE)
        w.add_link_url(folder, "AllItems.aspx")
        dash, office, vendor = w.files
        assert [e.name.text() for e in w.files] == ["<b>Turnaround dashboard</b>", "<b>Pump datasheet.docx</b>", "<b>Vendor data</b>"]
        assert [e.desc.placeholderText() for e in w.files] == [LINK_WORDS] * 3
        assert LINK_WORDS == "Your words for it: they name it when its address doesn't"
        assert link_type(report) == "powerbi" and dash.name.accessibleName() == "Link Turnaround dashboard"
        vendor.desc.setText("Datasheets the vendor sends")
        vendor.desc.textEdited.emit("Datasheets the vendor sends")  # the owner's words name it, as they type
        assert vendor.name.text() == "<b>Datasheets the vendor sends</b>"
        office.desc.setText("The pump's datasheet")
        office.desc.textEdited.emit("The pump's datasheet")
        assert office.name.text() == "<b>Pump datasheet.docx</b>"  # its address names it, so the words go under it
        w.same_all.setChecked(True)  # the first file's words for every row: the rows follow them
        dash.desc.setText("Outage numbers")
        dash.desc.textEdited.emit("Outage numbers")
        assert vendor.desc.placeholderText() == "Same as the first file" and vendor.name.text() == "<b>Outage numbers</b>"
        w.same_all.setChecked(False)
        w._apply_same_all()
        assert vendor.name.text() == "<b>Datasheets the vendor sends</b>"
        assert not w.isHidden() and w.error.text() == ""
        w.add_link_url(folder)  # added again: said by the name its row shows (found in checking 5.270), not "AllItems.aspx"
        assert len(w.files) == 3 and w.error.text() == "Datasheets the vendor sends is already added."
    finally:
        w.deleteLater()


def test_the_browse_tool_opens_and_copies_a_link_and_never_shows_it(qapp, sample_root):
    """Release 5.67 (decisions 314 and 315): Open link, and a double-click, hand it to the browser; Copy link copies it."""
    conn, root, fs = sample_root
    save(sample_root, CaptureDraft(task="T000008", types={"note"}, files=[FileRow(link_name(SPEC), SPEC, "Vendor's seal kit spec.")]))
    ctx = AppContext(conn, root, fs, SETTINGS, now=lambda: AT)
    capture = CaptureWindow(ctx)
    w = BrowseWindow(ctx, capture)
    w.revealed, started = [], []
    w.reveal = lambda path: w.revealed.append(path) or True
    w.link_starter = started.append
    w.show_browse()
    try:
        w.on_link(QUrl("doc:D000005"))
        assert w.sel == ("doc", "D000005")
        assert [b.text() for b in w.actions.findChildren(QPushButton) if b.isVisible()] == ["Open link", "Copy link"]
        QGuiApplication.clipboard().clear()
        w.on_link(QUrl("copylink:D000005"))
        assert QGuiApplication.clipboard().text() == SPEC and "Copied the link to Seal kit spec" in w.status.text()
        w.reveal_key(("doc", "D000005"))  # double-clicking its row opens it, in the browser
        assert started == [SPEC] and w.revealed == [] and "Opened Seal kit spec" in w.status.text()
    finally:
        capture.deleteLater()
        w.deleteLater()
