"""Links named for what they are (release 5.204, the design workspace's ``docs/mods/workspace-files-plan.md``, decisions
906 to 909): a link's name read from its address, the owner's description first or second, a label kept from a notes
line, and links once in the workspace. Since release 5.270 (``docs/mods/file-navigation-plan.md``, decision 1322) the
address leads the title it came with, and the second line says the app (``tests/test_link_rename.py`` has its rules). Every address here is made up (contoso.sharepoint.com and example.com, with
made-up sites), and nothing is fetched: each name comes from the address itself."""
from __future__ import annotations

import re
from datetime import datetime

import pytest

from docrepo import edits, overview, search
from docrepo import workspace as ws
from docrepo.config import Settings
from docrepo.detail import PageState, Pages
from docrepo.links import display_name, link_lines, link_name, own_words
from docrepo.model import Model
from docrepo.save import CaptureDraft, FileRow, save_capture
from docrepo.task_links import labels_in, links_of

AT = datetime(2026, 11, 20, 9, 30)
TODAY = AT.date()
SETTINGS = Settings(me="P001")
INSTALLATION = "T000008"
SP = "https://contoso.sharepoint.com"
#: OneNote's Copy link to a page, opened in the browser: the page's title is in wd=target(Section.one|…/Page title|…/).
ONENOTE = (SP + "/sites/Pumps/_layouts/15/Doc.aspx?sourcedoc=%7B5a1b%7D&action=edit"
           "&wd=target%28Pumps.one%7C4f2c%2FSeal%20flush%20plan%7C9a1b%2F%29&wdorigin=703")
#: A library's folder as SharePoint shows it: Forms/AllItems.aspx, with the folder's server-relative path in id=.
FOLDER_VIEW = SP + "/sites/Ops/Shared%20Documents/Forms/AllItems.aspx?id=%2Fsites%2FOps%2FShared%20Documents%2FRigging&viewid=%7B1%7D"
WORD = SP + "/:w:/r/sites/Ops/_layouts/15/Doc.aspx?sourcedoc=%7B2c3d%7D&file=Rigging%20plan.docx&action=default"
SHARE = SP + "/:x:/g/personal/dana_example_com/EaBcDeFgHiJ"  # an opaque share link: it says nothing but its host
SECTION_PAGE = SP + "/sites/Pumps/SiteAssets/Pumps%20Notebook/Seals.one#Seal%20flush%20plan&section-id={1a}&page-id={2b}&end"
NOTEBOOK = SP + "/sites/Ops/_layouts/15/OneNote.aspx?id=%2Fsites%2FOps%2FSiteAssets%2FOps%20Notebook"


# ---- 906: a link's name read from its address ----
@pytest.mark.parametrize("address, name", [
    (ONENOTE, "Seal flush plan"),  # was "Doc.aspx"
    (SP + "/sites/Pumps/_layouts/15/Doc.aspx?sourcedoc=%7B1%7D&wd=target%28Pumps.one%7C4f2c%2F%29", "Pumps"),  # a section alone
    (SP + "/sites/Pumps/_layouts/15/Doc.aspx?wd=target%28Pumps.one%7C4f2c%2FFlush%20%5C%2F%20drain%7C9a1b%2F%29", "Flush / drain"),
    (FOLDER_VIEW, "Rigging"),  # was "AllItems.aspx"
    (WORD, "Rigging plan.docx"),  # file= names the file, as before
    (SHARE, "contoso.sharepoint.com"),
    (SECTION_PAGE, "Seal flush plan"),  # was "Seals.one"
    (SP + "/sites/Pumps/SiteAssets/Pumps%20Notebook/Seals.one#section-id={1a}&end", "Seals"),  # a section's link: its name
    (NOTEBOOK, "Ops Notebook"),  # was "OneNote.aspx"
    (SP + "/sites/Ops/SitePages/Home.aspx", "Ops"),  # an app page: its site
    (SP + "/sites/Ops/SitePages/Lifting%20rules.aspx", "Lifting rules"),  # a site page, without its .aspx
    (SP + "/sites/Ops/Shared%20Documents/Pump%20spec.pdf", "Pump spec.pdf"),  # a file in the path, as before
    ("https://forms.example.com/crane/booking?id=7", "forms.example.com"),  # id= that isn't a path says nothing
    ("https://example.com/pages/Home.aspx?web=1", "example.com"),
])
def test_a_links_name_is_read_from_its_address(address, name):
    assert display_name(address) == name
    assert display_name(address, link_name(address)) == name  # a name DocRepo gave it before 5.204 is read again


def test_a_name_it_was_given_is_kept():
    assert display_name(ONENOTE, "Seal flush notes", "Flush plan, rev 2") == "Flush plan, rev 2"  # the owner's (5.270)
    assert display_name(ONENOTE, "Seal flush notes") == "Seal flush plan"  # the address leads the title since 5.270
    assert display_name(SHARE, "Crane budget - Excel") == "Crane budget"  # a title leads where the address names nothing
    assert display_name(ONENOTE, "Doc.aspx") == "Seal flush plan"  # DocRepo's own (link_name's) is read from the address
    assert display_name(ONENOTE, "") == display_name(ONENOTE, None) == "Seal flush plan"
    assert len(display_name(SP + "/sites/Ops/Shared%20Documents/" + "a" * 150 + ".pdf")) == 100


# ---- 907: the owner's words first ----
def test_the_owners_description_takes_the_hosts_place():
    made_up = f"Installation – Attached link – {link_name(ONENOTE)}"
    assert own_words(made_up, link_name(ONENOTE)) == "" and own_words("Doc.aspx", "Doc.aspx") == "" and own_words("  ", "x") == ""
    assert own_words("Installation – Attached folder – Rigging", "Rigging") == ""
    assert own_words("The seal  flush\nplan.", "Doc.aspx") == "The seal flush plan."
    assert link_lines(ONENOTE, link_name(ONENOTE), made_up) == ("Seal flush plan", "OneNote · Pumps")  # its section (5.270)
    assert link_lines(ONENOTE, link_name(ONENOTE), "Flush rates for P-204A.") == ("Seal flush plan", "Flush rates for P-204A.")
    # Only the host to go by: the owner's words are its name, its app under them; the host says nothing more (5.270).
    assert link_lines(SHARE, link_name(SHARE), "The crane budget.") == ("The crane budget.", "SharePoint")
    assert link_lines(SHARE, link_name(SHARE), "") == ("contoso.sharepoint.com", "SharePoint")


# ---- 908: a notes line's label ----
@pytest.mark.parametrize("line, found", [
    (r"Crane vendor's booking page \<https://crane.example.com/booking>", {"https://crane.example.com/booking": "Crane vendor's booking page"}),
    ("- Crane vendor's booking page: https://crane.example.com/booking", {"https://crane.example.com/booking": "Crane vendor's booking page"}),
    (r"- [ ] Read the **pump spec** \<https://example.com/spec.pdf>.", {"https://example.com/spec.pdf": "Read the pump spec"}),
    (r"Spec \<https://example.com/a.pdf> and drawings \<https://example.com/b>", {"https://example.com/a.pdf": "Spec", "https://example.com/b": "and drawings"}),
    ("Torque values are in https://example.com/torque, section 4.", {}),  # an address inside a sentence has no label
    ("Call at 10:30 https://example.com/x", {}),
    (r"\<https://example.com/x>", {}),
    # A link shown as its words (release 5.257): its words are its label, a path's none, as it's no web link.
    ('See <a href="https://example.com/pumps/p-204a">the **pump** spec</a> today', {"https://example.com/pumps/p-204a": "the pump spec"}),
    (r'- [ ] <a href="https://example.com/view?id=7&amp;tab=2">Seal kit order</a> and Spec \<https://example.com/a.pdf>',
     {"https://example.com/view?id=7&tab=2": "Seal kit order", "https://example.com/a.pdf": "and Spec"}),
    (r'Trial plan: <a href="C:\Docs\Trial plan.xlsx">Trial plan.xlsx</a>', {}),
])
def test_a_notes_line_gives_its_label(line, found):
    assert labels_in(line) == found


def test_a_links_address_is_read_from_its_tag_not_its_escapes():
    from docrepo.task_links import labelled_addresses

    page = "\n".join(['See <a href="https://example.com/view?id=7&amp;tab=2">the order</a> and https://example.com/b.',
                      r'Trial plan: <a href="C:\Docs\Trial plan.xlsx">Trial plan.xlsx</a>'])
    assert labelled_addresses(page) == [("https://example.com/view?id=7&tab=2", "the order"), ("https://example.com/b", "")]


def test_a_page_without_http_has_no_addresses_and_capitals_still_count():
    """Release 5.278 reads a page line by line only when it holds "http" in any case, as every web address does."""
    from docrepo.task_links import labelled_addresses

    assert labelled_addresses("Rigging plan agreed.\n- Crane booked for Tuesday\nSee C:\\Docs\\Plan.xlsx") == []
    assert labelled_addresses("") == []
    page = "Rigging plan agreed.\nVendor site: HTTPS://Crane.example.com/Booking\nNo address here."
    assert [a for a, _ in labelled_addresses(page)] == ["HTTPS://Crane.example.com/Booking"]


# ---- over the sample data ----
def _save(env, files: list[FileRow], content: str = "Links for the rigging.") -> None:
    conn, root, fs = env
    save_capture(conn, root, fs, SETTINGS, CaptureDraft(content=content, task=INSTALLATION, files=files), AT)


@pytest.fixture
def linked(sample_root):
    """Installation with the links of 2026: named by DocRepo as it always has (link_name), two with the owner's words."""
    _save(sample_root, [FileRow(link_name(ONENOTE), ONENOTE, ""), FileRow(link_name(FOLDER_VIEW), FOLDER_VIEW, "Lift plans and rigging studies."),
                        FileRow(link_name(SHARE), SHARE, "The crane budget."), FileRow(link_name(NOTEBOOK), NOTEBOOK, "")])
    conn, root, fs = sample_root
    page = Model(conn).pages.get(INSTALLATION, "")
    edits.save_page(conn, root, fs, INSTALLATION, page + "\nCrane vendor's booking page \\<https://crane.example.com/booking>", AT)
    return sample_root


def _documents(conn) -> list[tuple]:
    return [tuple(r) for r in conn.execute("SELECT * FROM documents ORDER BY id")]


def test_lists_name_a_link_without_rewriting_its_record(linked):
    """906 is applied when listing: every list below names the links anew, and docs.db's documents are as they were."""
    conn, root, _ = linked
    before = _documents(conn)
    assert {r[1] for r in conn.execute("SELECT id, name FROM documents WHERE original LIKE 'https://%'")} >= {
        "Doc.aspx", "AllItems.aspx", "contoso.sharepoint.com", "OneNote.aspx"}
    m = Model(conn)
    pages = Pages(m, TODAY, lambda _cid: "", "P001", conn)
    xs = {x.address: (x.name, x.where) for x in links_of(m, INSTALLATION)}
    # Since release 5.270 the owner's words lead where the address names nothing (the folder), and the second line says the app.
    assert xs[ONENOTE] == ("Seal flush plan", "OneNote · Pumps")
    assert xs[FOLDER_VIEW] == ("Lift plans and rigging studies.", "SharePoint · Rigging")
    assert xs[SHARE] == ("The crane budget.", "SharePoint")
    assert xs[NOTEBOOK] == ("Ops Notebook", "OneNote notebook")
    assert xs["https://crane.example.com/booking"] == ("Crane vendor's booking page", "In a note · crane.example.com")
    page = pages.task_page(INSTALLATION, PageState(), 600, "top")
    for words in ("Seal flush plan", "Lift plans and rigging studies.", "The crane budget.", "Ops Notebook"):
        assert words in page, words
    assert not re.search(r">(?:Doc|AllItems|OneNote)\.aspx<", page)
    files = pages.task_page(INSTALLATION, PageState(tab="files"))
    assert ">Seal flush plan</a>" in files and ">Lift plans and rigging studies.</a>" in files and "Attached link" not in files
    pages.task_page(INSTALLATION, PageState(details=True), 900, "top")
    ws.resources(pages, INSTALLATION)
    records = overview.build(m, root, INSTALLATION, {})
    assert {(r.title, r.desc) for r in records if r.type == "link"} >= {
        ("Seal flush plan", "OneNote · Pumps"), ("Lift plans and rigging studies.", "SharePoint · Rigging"),
        ("The crane budget.", "SharePoint"), ("Ops Notebook", "OneNote notebook")}
    found = search.search(conn, m, "rigging studies", TODAY)
    assert [(r.title, r.sub.split(" · ", 1)[1]) for r in found if r.group == "Document"] == [("Lift plans and rigging studies.", "SharePoint · Rigging")]
    assert _documents(conn) == before  # nothing listed changed a record


def test_the_workspace_lists_links_once_and_finds_them_by_their_words(linked):
    conn = linked[0]
    m = Model(conn)
    found = ws.resources(Pages(m, TODAY, lambda _cid: "", "P001", conn), INSTALLATION)
    names = [(r.name, r.second) for r in found["links"]]
    assert ("Seal flush plan", "OneNote · Pumps") in names and ("Lift plans and rigging studies.", "SharePoint · Rigging") in names
    assert ("Crane vendor's booking page", "In a note · crane.example.com") in names
    assert not [r for r in found["files"] if r.href.startswith("opendoc:") and r.mark == "ft:link"]  # 909: links only under Links
    assert {r.name for r in found["files"]} & {"Seal flush plan", "Lift plans and rigging studies.", "The crane budget.", "Ops Notebook"} == set()
    assert {r.name: r.mark for r in found["links"]}["Seal flush plan"] == "ft:onenote"  # its app's mark (5.270)
    rigging = next(r for r in found["links"] if r.name == "Lift plans and rigging studies.")
    assert ws.matches(rigging, ["rigging", "studies"])  # by its description
    assert ws.matches(rigging, ["contoso"])  # and by its host, though the description is in the host's place
    assert [r.name for r in ws.filtered(found, "crane budget")["links"]] == ["The crane budget."]


def test_a_folder_stays_in_the_workspaces_files(linked, tmp_path):
    folder = tmp_path / "Drawings"
    folder.mkdir()
    _save(linked, [FileRow("Drawings", str(folder) + "\\", "The lift drawings.")], "Drawings folder.")
    conn = linked[0]
    found = ws.resources(Pages(Model(conn), TODAY, lambda _cid: "", "P001", conn), INSTALLATION)
    assert "Drawings" in {r.name for r in found["files"]} and "Drawings" in {r.name for r in found["links"]}
