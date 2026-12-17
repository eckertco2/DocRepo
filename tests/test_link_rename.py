"""Links named for what they are, and Rename… (release 5.270, the design workspace's ``docs/mods/file-navigation-plan.md``,
decisions 1322 and 1324): a link's name from the first rule that gives words (the owner's own name for it, what its
address names, their description, the title it came with less its app's tail, where it is), its second line and its
mark; ``edits.rename_link``; and docs.db's schema 35 from the schema 34 root. No Qt here, so it's in the fast run.

Every host and address is made up (example.sharepoint.com, example-my.sharepoint.com and the like), and nothing is
fetched: each name comes from the address and the words kept with it."""
from __future__ import annotations

import sqlite3
import zipfile
from datetime import datetime
from pathlib import Path

import pytest

from docrepo import db, edits, search
from docrepo.config import Settings
from docrepo.file_cards import card_parts
from docrepo.links import (APP_TAILS, NAME_CHARS, app_of, display_name, document_lines, kept_title, link_lines, link_name, link_type, named_in,
                           own_words, place_of, trim_title)
from docrepo.model import Document, Model
from docrepo.safe_fs import SafeFS
from docrepo.save import CaptureDraft, FileRow, save_capture
from docrepo.task_links import links_of

AT = datetime(2026, 12, 16, 9, 30)
TODAY = AT.date()
SETTINGS = Settings(me="P001")
INSTALLATION = "T000008"
ROOTS = Path(__file__).resolve().parent / "fixtures" / "roots"

# ---- board 5's six links, the tests' vectors (the plan's table) ----
PDF = "https://example-my.sharepoint.com/personal/someone_example_com/Documents/Pumps/Pump%20curve%20rev%20B.pdf"
REPORT = "https://app.powerbi.com/groups/me/reports/5e6f7a8b/ReportSection"
CHANNEL = "https://teams.microsoft.com/l/channel/19%3aabc%40thread.tacv2/Pump%20package?groupId=1a2b&tenantId=3c4d"
PAGE = ("https://example.sharepoint.com/sites/Pumps/_layouts/15/Doc.aspx?sourcedoc=%7B5a1b%7D&action=edit"
        "&wd=target%28Seal%20flush.one%7C4f2c%2FSeal%20flush%20plan%7C9a1b%2F%29&wdorigin=703")
SHEET = "https://example.sharepoint.com/sites/Ops/_layouts/15/Doc.aspx?sourcedoc=%7B1A2B%7D&file=Tie-in%20list%20rev%20C.xlsx&action=default"
FOLDER = ("https://example.sharepoint.com/sites/Ops/Shared%20Documents/Forms/AllItems.aspx"
          "?id=%2Fsites%2FOps%2FShared%20Documents%2FVendor%20data")
VECTORS = [
    # (kept as: title, address, description) -> (name, second line), mark
    (("Pump curve rev B.pdf - Adobe Acrobat", PDF, ""), ("Pump curve rev B.pdf", "PDF on OneDrive"), "pdf"),
    (("Turnaround dashboard - Power BI", REPORT, ""), ("Turnaround dashboard", "Power BI report"), "powerbi"),
    (("Pump package | General | Microsoft Teams", CHANNEL, "Where the vendor's weekly calls are posted"),
     ("Where the vendor's weekly calls are posted", "Teams · Pump package, General"), "teams"),
    (("OneNote", PAGE, ""), ("Seal flush plan", "OneNote · Seal flush"), "onenote"),
    (("Tie-in list rev C.xlsx", SHEET, "The tie-in list the contractor marks up each week"),
     ("Tie-in list rev C.xlsx", "The tie-in list the contractor marks up each week"), "sheet"),
    (("Vendor data - All Documents", FOLDER, ""), ("Vendor data", "SharePoint folder"), "sharepoint"),
]
#: An address that names nothing, with no site: only its host to go by.
SHARE = "https://example.sharepoint.com/:x:/g/personal/someone_example_com/EaBcDeFgHiJ"


@pytest.mark.parametrize("kept, lines, mark", VECTORS, ids=[v[1][0] for v in VECTORS])
def test_board_fives_six_links(kept, lines, mark):
    title, address, words = kept
    assert link_lines(address, title, words) == lines
    assert link_type(address) == mark
    d = Document("D000009", title, words or None, address, "C000001", "Current", None)
    assert document_lines(d) == lines  # a document is read the same way, with no name of its own


# ---- the name: each rule alone, then the order between them ----
def test_rule_0_the_owners_own_name_leads_everything():
    assert link_lines(PDF, "Pump curve rev B.pdf - Adobe Acrobat", "", "Curve for P-204A") == ("Curve for P-204A", "PDF on OneDrive")
    assert link_lines(CHANNEL, "Pump package | General | Microsoft Teams", "Where the calls are", "Vendor calls") == (
        "Vendor calls", "Where the calls are")  # the owner's words under it, as they aren't the name
    assert display_name(PAGE, "OneNote", "Flush plan, rev 2") == "Flush plan, rev 2"
    assert display_name(PAGE, "OneNote", "  ") == "Seal flush plan"  # a name of only spaces is none


def test_rule_1_what_the_address_names():
    assert named_in(PDF) == "Pump curve rev B.pdf"  # the path's last part, a file
    assert named_in(SHEET) == "Tie-in list rev C.xlsx"  # SharePoint's file=, not Doc.aspx
    assert named_in(PAGE) == "Seal flush plan"  # OneNote's page in wd=target(…)
    assert named_in(PAGE.replace("%7C4f2c%2FSeal%20flush%20plan%7C9a1b%2F", "%7C4f2c%2F")) == "Seal flush"  # its section alone
    assert named_in("https://example.sharepoint.com/sites/Pumps/SiteAssets/Pumps%20Notebook/Seals.one#Flush%20plan&section-id={1a}") == "Flush plan"
    assert named_in(FOLDER) == named_in(REPORT) == named_in(CHANNEL) == named_in(SHARE) == ""  # none names a file or a page
    assert named_in("https://example.sharepoint.com/sites/Ops/SitePages/Home.aspx") == ""  # an app page says nothing


# ---- rule 1 is a file, or a site page, and not an app page (found in checking release 5.270) ----
#: Web pages whose last part looks like a file's name: each kept with a title (its name, trimmed, and its second line) and
#: with none (its place, and its second line). None of them names anything, so the title or the place names it.
WEB_PAGES = [
    # (address, title) -> (name, second line) with the title, (name, second line) with none, mark
    ("https://example.sharepoint.com/sites/Ops/Lists/Issues/DispForm.aspx?ID=5", "Issue 5: seal leak - SharePoint",
     ("Issue 5: seal leak", "SharePoint"), ("Ops", "SharePoint"), "sharepoint"),  # a list's form, not "DispForm"
    ("https://example.sharepoint.com/sites/Ops/default.aspx", "Ops team site - SharePoint",
     ("Ops team site", "SharePoint"), ("Ops", "SharePoint"), "sharepoint"),  # a site's home, not "default"
    ("https://example.sharepoint.com/sites/Ops/Pages/Default.aspx", "Ops news - SharePoint",
     ("Ops news", "SharePoint"), ("Ops", "SharePoint"), "sharepoint"),  # in Pages, but still the home: not "Default"
    ("https://onedrive.live.com/edit.aspx?resid=ABC123%21101&cid=abc123", "Shift budget.xlsx - Microsoft Excel",
     ("Shift budget.xlsx", "OneDrive"), ("onedrive.live.com", "OneDrive"), "onedrive"),  # OneDrive's editor, not "edit"
    ("https://intranet.example.com/hr/policy.jsp?id=12", "Travel policy",
     ("Travel policy", "intranet.example.com"), ("intranet.example.com", "intranet.example.com"), "link"),  # not "policy.jsp", "JSP"
    ("https://code.example.com/example/tool/releases/tag/v1.2.3", "Release v1.2.3 · example/tool",
     ("Release v1.2.3 · example/tool", "code.example.com"), ("code.example.com", "code.example.com"), "link"),  # not "v1.2.3", "3"
]


@pytest.mark.parametrize("address, title, titled, untitled, mark", WEB_PAGES, ids=[w[2][0] for w in WEB_PAGES])
def test_a_web_page_is_named_by_its_title_not_its_last_part(address, title, titled, untitled, mark):
    assert named_in(address) == ""
    assert link_lines(address, title, "") == titled
    assert link_lines(address, "", "") == untitled
    assert link_lines(address, link_name(address), "") == untitled  # DocRepo's own reading (before 5.204) is no title
    assert link_type(address) == mark
    d = Document("D000009", title, None, address, "C000001", "Current", None)
    assert document_lines(d) == titled


def test_what_counts_as_a_file_or_a_site_page():
    sp = "https://example.sharepoint.com/sites/Ops"
    # A file: an extension with a letter in it that isn't a web page's; an unknown document type still counts.
    assert named_in("https://files.example.com/drawings/GA-101.dwg") == "GA-101.dwg"
    assert link_lines("https://files.example.com/x/Tie-ins.qzx", "", "") == ("Tie-ins.qzx", "QZX")
    assert link_type("https://files.example.com/x/Tie-ins.qzx") == "other"
    assert named_in("https://files.example.com/x/build.7z1") == "build.7z1"  # a letter anywhere in it
    for page in ("index.html", "a.htm", "run.php", "go.asp", "x.shtml", "y.cfm", "z.cgi", "save.do"):
        assert named_in(f"https://example.com/{page}") == "", page
    assert named_in("https://example.com/notes/2.10") == ""  # an extension with no letter
    # A site page: an .aspx in SitePages or Pages, case aside, that isn't the site's home.
    assert named_in(sp + "/SitePages/Lifting%20rules.aspx") == "Lifting rules"
    assert named_in(sp + "/sitepages/Lifting%20rules.aspx") == "Lifting rules"
    assert named_in(sp + "/Pages/Shutdown%20news.aspx") == "Shutdown news"
    assert link_lines(sp + "/Pages/Shutdown%20news.aspx", "Shutdown news - SharePoint", "") == ("Shutdown news", "SharePoint")
    for page in ("/SitePages/Home.aspx", "/SitePages/default.aspx", "/Pages/home.aspx", "/Lists/Issues/EditForm.aspx",
                 "/Lists/Issues/NewForm.aspx", "/Lists/Issues/AllItems.aspx", "/Shared%20Documents/Forms/AllItems.aspx",
                 "/_layouts/15/Pages/x.aspx", "/Shift%20report.aspx"):
        assert named_in(sp + page) == "", page
    assert named_in("https://onedrive.live.com/view.aspx?resid=ABC123%21102") == ""
    assert named_in(sp + "/_layouts/15/Doc.aspx?sourcedoc=%7B1%7D&file=Shift%20news.aspx") == ""  # a file= that's a page


def test_rule_2_the_owners_words():
    assert link_lines(SHARE, link_name(SHARE), "The crane budget.")[0] == "The crane budget."
    assert link_lines(SHARE, link_name(SHARE), "The  crane\nbudget.")[0] == "The crane budget."  # on one line


def test_rule_3_the_title_it_came_with_less_its_apps_tail():
    assert link_lines(SHARE, "Crane budget - Excel", "")[0] == "Crane budget"
    assert link_lines(SHARE, link_name(SHARE), "")[0] == "example.sharepoint.com"  # DocRepo's own reading is no title
    assert link_lines(SHARE, "https://example.sharepoint.com/:x:/g/x", "")[0] == "example.sharepoint.com"  # nor an address
    assert link_lines(SHARE, "Microsoft Excel", "")[0] == "example.sharepoint.com"  # nor a title that's only a tail


def test_rule_4_where_it_is():
    assert place_of(FOLDER) == "Vendor data"  # the folder id= names
    assert place_of("https://example.sharepoint.com/sites/Ops/SitePages/Home.aspx") == "Ops"  # the site
    assert place_of("https://example.sharepoint.com/teams/Pumps/Lists/Issues") == "Pumps"
    assert place_of(SHARE) == "example.sharepoint.com"  # the host
    assert link_lines(FOLDER, link_name(FOLDER), "")[0] == "Vendor data"


def test_a_teams_address_with_no_title_is_named_by_its_channel():
    """Teams' Get link to channel copies an address with no title: its channel's name, after its id, is where it is (a call
    made in building release 5.270); a message's link names its team and channel."""
    channel = "https://teams.microsoft.com/l/channel/19%3aabc%40thread.tacv2/General?groupId=1a2b&tenantId=3c4d"
    message = ("https://teams.microsoft.com/l/message/19:abc@thread.tacv2/1700000000000?tenantId=3c&groupId=1a"
               "&parentMessageId=1700000000000&teamName=Pump%20package&channelName=General&createdTime=1700000000000")
    team = "https://teams.microsoft.com/l/team/19%3aabc%40thread.tacv2/conversations?groupId=1a&tenantId=3c"
    assert place_of(channel) == "General" and link_lines(channel, link_name(channel), "") == ("General", "Teams channel")
    assert link_lines(channel, "", "Vendor calls") == ("Vendor calls", "Teams · General")
    assert link_lines(message, "", "") == ("Pump package, General", "Teams message")
    assert link_lines("https://teams.microsoft.com/l/meetup-join/19%3ameeting_abc%40thread.v2/0?context=%7b%7d", "", "")[1] == "Teams meeting"
    assert link_lines(team, "", "") == ("teams.microsoft.com", "Teams")  # nothing in it names the team
    assert link_lines(team, "", "Pump team") == ("Pump team", "Teams")  # an app's host says nothing its name doesn't


def test_the_order_between_the_rules():
    title, words = "Pump curve - Adobe Acrobat", "The curve the vendor sent"
    assert link_lines(PDF, title, words, "Mine")[0] == "Mine"  # 0 before 1
    assert link_lines(PDF, title, words)[0] == "Pump curve rev B.pdf"  # 1 before 2
    assert link_lines(REPORT, "Turnaround - Power BI", words)[0] == words  # 2 before 3
    assert link_lines(FOLDER, "Vendor stuff - All Documents", "")[0] == "Vendor stuff"  # 3 before 4
    assert link_lines(FOLDER, "AllItems.aspx", "")[0] == "Vendor data"  # 4, last


def test_a_name_is_cut_to_a_links_length():
    long = "https://example.com/" + "a" * 150 + ".pdf"
    assert len(display_name(long)) == NAME_CHARS and display_name(long).endswith("…")
    assert len(link_lines(SHARE, "", "w" * 150)[0]) == NAME_CHARS
    assert len(display_name(SHARE, "", "x" * 150)) == NAME_CHARS


# ---- trim_title ----
@pytest.mark.parametrize("title, trimmed", [
    ("Pump package | General | Microsoft Teams", "Pump package | General"),
    ("Pump curve rev B.pdf - Adobe Acrobat", "Pump curve rev B.pdf"),
    ("Rigging plan - Word - Microsoft Edge", "Rigging plan"),  # several tails, from the end
    ("Vendor data - All Documents - SharePoint Online", "Vendor data"),
    ("Seal kit – ONENOTE", "Seal kit"),  # case aside, and an en dash
    ("Turnaround — power bi", "Turnaround"),
    ("Crane plan · OneNote for the web", "Crane plan"),
    ("OneNote", ""),  # a title that's only a tail gives nothing
    ("Microsoft Teams", ""),
    ("Pump - spare parts", "Pump - spare parts"),  # no tail: as it is
    ("Pump Teams", "Pump Teams"),  # a tail needs its separator
    ("Teams | Pump", "Teams | Pump"),  # and only at the end
    ("", ""),
])
def test_trim_title(title, trimmed):
    assert trim_title(title) == trimmed


def test_every_tail_the_plan_names():
    assert {"Microsoft Teams", "Teams", "SharePoint", "SharePoint Online", "OneNote", "Microsoft OneNote", "OneNote for the web",
            "OneDrive", "OneDrive for Business", "All Documents", "All Items", "Power BI", "Microsoft Power BI", "Adobe Acrobat",
            "Excel", "Microsoft Excel", "Word", "Microsoft Word", "PowerPoint", "Visio", "Microsoft Lists", "Planner",
            "Microsoft Edge", "Google Chrome"} == set(APP_TAILS)
    for tail in APP_TAILS:
        assert trim_title(f"Pump plan | {tail}") == "Pump plan"


# ---- app_of and link_type ----
@pytest.mark.parametrize("address, app, mark", [
    (CHANNEL, "Teams", "teams"),
    (REPORT, "Power BI", "powerbi"),
    ("https://app.powerbi.com/groups/me/dashboards/9f8e", "Power BI", "powerbi"),
    (PDF, "OneDrive", "pdf"),  # a file named by its address takes its file's type
    ("https://example-my.sharepoint.com/personal/someone_example_com/_layouts/15/onedrive.aspx", "OneDrive", "onedrive"),
    ("https://onedrive.live.com/?id=root", "OneDrive", "onedrive"),
    ("https://1drv.ms/f/s!AbCdEf", "OneDrive", "onedrive"),
    (PAGE, "OneNote", "onenote"),
    ("https://www.onenote.com/notebooks", "OneNote", "onenote"),
    # A notebook kept in someone's OneDrive is still OneNote: OneNote is read first (a call made in building 5.270).
    ("https://example-my.sharepoint.com/personal/someone_example_com/_layouts/15/Doc.aspx?wd=target%28Pumps.one%7C1%2FFlush%7C2%2F%29",
     "OneNote", "onenote"),
    ("https://example.sharepoint.com/sites/Ops/_layouts/15/OneNote.aspx?id=%2Fsites%2FOps%2FSiteAssets%2FOps%20Notebook", "OneNote", "onenote"),
    (SHEET, "SharePoint", "sheet"),
    (FOLDER, "SharePoint", "sharepoint"),
    (SHARE, "SharePoint", "sharepoint"),
    ("https://example.sharepoint.com/sites/Ops/Shared%20Documents/Pump%20spec.zip", "SharePoint", "other"),
    ("https://example.com/pumps/p-204a", "", "link"),
    ("https://example.com/pumps/spec.pdf", "", "pdf"),
])
def test_its_app_and_its_mark(address, app, mark):
    assert (app_of(address), link_type(address)) == (app, mark)


# ---- the second line, case by case ----
def test_case_1_the_owners_words_when_they_arent_the_name():
    assert link_lines(PAGE, "OneNote", "Flush rates for P-204A.") == ("Seal flush plan", "Flush rates for P-204A.")


def test_case_2_a_file_its_type_and_app():
    assert link_lines(SHEET, "", "")[1] == "Excel on SharePoint"
    assert link_lines(PDF, "", "")[1] == "PDF on OneDrive"
    assert link_lines("https://example.com/pumps/spec.pdf", "", "")[1] == "PDF"  # its type alone, with no app
    assert link_lines("https://example.sharepoint.com/sites/Ops/Shared%20Documents/Pump%20spec.zip", "", "")[1] == "ZIP on SharePoint"


def test_case_3_a_onenote_pages_section():
    assert link_lines(PAGE, "", "")[1] == "OneNote · Seal flush"
    assert link_lines("https://example.sharepoint.com/sites/Pumps/SiteAssets/Pumps%20Notebook/Seals.one#Flush%20plan&section-id={1a}", "", "") == (
        "Flush plan", "OneNote · Seals")


def test_case_4_the_owners_words_as_the_name():
    assert link_lines(CHANNEL, "Pump package | General | Microsoft Teams", "Vendor calls") == ("Vendor calls", "Teams · Pump package, General")
    assert link_lines(FOLDER, link_name(FOLDER), "Datasheets from the vendor") == ("Datasheets from the vendor", "SharePoint · Vendor data")
    assert link_lines("https://example.com/pumps/portal", "Vendor portal", "The vendor's portal.") == ("The vendor's portal.", "Vendor portal")
    assert link_lines("https://example.com/pumps/portal", "", "The vendor's portal.") == ("The vendor's portal.", "example.com")


def test_case_5_the_app_and_what_it_is():
    assert link_lines(REPORT, "", "")[1] == "Power BI report"
    assert link_lines("https://app.powerbi.com/groups/me/dashboards/9f8e", "", "")[1] == "Power BI dashboard"
    assert link_lines(FOLDER, "", "")[1] == "SharePoint folder"
    assert link_lines(CHANNEL, "", "")[1] == "Teams channel"  # a call made in building 5.270
    assert link_lines(SHARE, "", "")[1] == "SharePoint"  # the app alone
    assert link_lines("https://example.com/pumps/portal", "Vendor portal", "") == ("Vendor portal", "example.com")  # the host


def test_words_docrepo_made_up_arent_the_owners():
    made_up = "Installation – Attached link – OneNote"
    assert own_words(made_up, "OneNote") == ""
    assert link_lines(PAGE, "OneNote", made_up) == ("Seal flush plan", "OneNote · Seal flush")
    assert link_lines(REPORT, "Turnaround dashboard - Power BI", "Installation – Pasted link – Turnaround dashboard - Power BI") == (
        "Turnaround dashboard", "Power BI report")


def test_a_document_that_isnt_a_link_keeps_its_name_and_description():
    d = Document("D000009", "Pump curve.pdf", "The vendor's curve.", "C:\\Docs\\Pump curve.pdf", None, "Current", None, own_name="")
    assert document_lines(d) == ("Pump curve.pdf", "The vendor's curve.")


# ---- rename_link (1324) ----
def _save_links(env, files: list[FileRow]) -> dict[str, str]:
    conn, root, fs = env
    save_capture(conn, root, fs, SETTINGS, CaptureDraft(content="Links for the pumps.", task=INSTALLATION, files=files), AT)
    m = Model(conn)
    return {d.original: d.id for d in m.documents.values() if d.original in {f.path for f in files}}


@pytest.fixture
def linked(sample_root):
    ids = _save_links(sample_root, [FileRow("OneNote", PAGE, ""), FileRow("Turnaround dashboard - Power BI", REPORT, "")])
    return (*sample_root, ids)


def test_rename_writes_the_name_and_hands_back_the_old_one(linked):
    conn, root, fs, ids = linked
    doc = ids[PAGE]
    out = edits.rename_link(conn, root, fs, doc, "  Seal  flush\nplan, rev 2 ", AT)
    assert out.message == "Renamed to Seal flush plan, rev 2." and out.undo == "" and not out.problems
    m = Model(conn)
    assert m.documents[doc].own_name == "Seal flush plan, rev 2" and m.documents[doc].name == "OneNote"  # its title stays
    assert {x.document: x.name for x in links_of(m, INSTALLATION)}[doc] == "Seal flush plan, rev 2"
    assert out.model is not None and out.model.documents[doc].own_name == "Seal flush plan, rev 2"
    again = edits.rename_link(conn, root, fs, doc, "Flush plan", AT)
    assert again.undo == "Seal flush plan, rev 2"  # Undo puts back the name it had
    assert edits.rename_link(conn, root, fs, doc, "Flush plan", AT).message == "Nothing changed."


def test_an_empty_name_takes_it_off(linked):
    conn, root, fs, ids = linked
    doc = ids[PAGE]
    edits.rename_link(conn, root, fs, doc, "Flush plan", AT)
    out = edits.rename_link(conn, root, fs, doc, "   ", AT)
    assert out.message == "Back to Seal flush plan, the name DocRepo reads." and out.undo == "Flush plan"
    assert conn.execute("SELECT own_name FROM documents WHERE id = ?", (doc,)).fetchone()[0] is None
    assert Model(conn).documents[doc].own_name == ""


def test_a_long_name_is_cut(linked):
    conn, root, fs, ids = linked
    edits.rename_link(conn, root, fs, ids[REPORT], "Turnaround " + "x" * 200, AT)
    name = Model(conn).documents[ids[REPORT]].own_name
    assert len(name) == NAME_CHARS and name.startswith("Turnaround x") and name.endswith("…")


def test_only_a_link_is_renamed(linked):
    conn, root, fs, _ids = linked
    m = Model(conn)
    file_doc = next(d.id for d in m.documents.values() if d.original and not d.original.startswith("http"))
    with pytest.raises(edits.EditError, match="isn't a link"):
        edits.rename_link(conn, root, fs, file_doc, "A file", AT)
    with pytest.raises(edits.EditError, match="no document"):
        edits.rename_link(conn, root, fs, "D999999", "Nothing", AT)


def test_search_finds_the_new_name_and_the_card_says_it(linked):
    conn, root, fs, ids = linked
    doc = ids[REPORT]
    assert not [r for r in search.search(conn, Model(conn), "outage scorecard", TODAY) if r.id == doc]
    edits.rename_link(conn, root, fs, doc, "Outage scorecard", AT)
    found = [r for r in search.search(conn, Model(conn), "outage scorecard", TODAY) if r.group == "Document"]
    assert [(r.id, r.title, r.sub) for r in found] == [(doc, "Outage scorecard", f"{doc} · Power BI report")]
    assert search.search(conn, Model(conn), "turnaround dashboard", TODAY)  # the title it came with is still searched
    card = root.joinpath(*card_parts(doc)).read_text(encoding="utf-8")
    assert card.startswith("# Outage scorecard\n") and "| Its title | Turnaround dashboard - Power BI |" in card
    task_md = (root / "Tasks" / INSTALLATION / "Task.md").read_text(encoding="utf-8")
    assert "- [Outage scorecard](" in task_md  # the task's Links, written again
    edits.rename_link(conn, root, fs, doc, "", AT)
    assert root.joinpath(*card_parts(doc)).read_text(encoding="utf-8").startswith("# Turnaround dashboard\n")
    assert not [r for r in search.search(conn, Model(conn), "outage scorecard", TODAY) if r.id == doc]


def test_the_notes_files_a_labels_page_and_find_files_name_a_link_as_the_lists_do(linked):
    """Found in checking release 5.270: the notes page's paperclip and All notes (``run_files``), a tagged label's page and
    an email's record in Find files read a link by the name the lists give it, not the title it was kept with."""
    from docrepo import detail, notes_page, overview, tagged

    conn, root, fs, ids = linked
    edits.rename_link(conn, root, fs, ids[REPORT], "Outage scorecard", AT)
    m = Model(conn)
    lines = [x for x in notes_page.lines_of(m.pages[INSTALLATION]) if x.kind == "file" and x.ref in ids.values()]
    files, _end = detail.run_files(m.documents, lines, 0)
    assert {name: words for _d, name, words in files} == {"Seal flush plan": "OneNote · Seal flush", "Outage scorecard": "Power BI report"}
    tagged.add_label(conn, "P-204A", AT)
    tagged.choose(conn, "document", ids[PAGE], tagged.key_of("P-204A"), "added", AT)
    page = detail.Pages(Model(conn), TODAY, lambda c: "", conn=conn).tagged_page(tagged.key_of("P-204A"))
    assert f'Seal flush plan</span></a> <span class="sub">{ids[PAGE]} · Document' in page and ">OneNote<" not in page
    names = overview._names_of(Model(conn), [ids[PAGE], ids[REPORT], "D999999"])
    assert names == ["OneNote", "Seal flush plan", "Turnaround dashboard - Power BI", "Outage scorecard", "Outage scorecard"]


def test_a_card_says_its_title_only_when_it_came_with_one(sample_root):
    """The card's "Its title" row (found in checking release 5.270): only for a title the link came with, never for
    DocRepo's own reading of its address (``link_name``: "AllItems.aspx", a host) or the address itself."""
    _conn, root, _fs = sample_root
    ids = _save_links(sample_root, [FileRow("AllItems.aspx", FOLDER, ""), FileRow(link_name(SHARE), SHARE, ""),
                                    FileRow(SHEET, SHEET, ""), FileRow("OneNote", PAGE, "")])
    cards = {url: root.joinpath(*card_parts(doc)).read_text(encoding="utf-8") for url, doc in ids.items()}
    assert cards[FOLDER].startswith("# Vendor data\n") and "Its title" not in cards[FOLDER]  # no "Its title | AllItems.aspx"
    assert "Its title" not in cards[SHARE] and "Its title" not in cards[SHEET]
    assert "| Its title | OneNote |" in cards[PAGE]  # the title it came with, though trimming leaves nothing of it
    assert kept_title(FOLDER, "AllItems.aspx") == kept_title(SHEET, SHEET) == kept_title(SHARE, "  ") == ""
    assert kept_title(PAGE, " OneNote\n") == "OneNote"


def test_the_index_check_agrees_with_a_renamed_link(linked):
    """``check``'s search index check compares each document's indexed body with ``document_body``: own_name is in both."""
    from docrepo import overview

    conn, root, fs, ids = linked
    doc = ids[PAGE]
    edits.rename_link(conn, root, fs, doc, "Flush plan", AT)
    m = Model(conn)
    body = conn.execute("SELECT body FROM search_text WHERE kind = 'document' AND id = ?", (doc,)).fetchone()[0]
    assert body == search.document_body(m, root, doc) and body.split("\n")[:3] == [doc, "Flush plan", "OneNote"]
    assert overview.file_texts(conn, m, [doc]) == {doc: ""}  # a link has no text: its head is all taken off


# ---- schema 35, from the schema 34 root ----
def test_schema_34_comes_up_to_35_with_its_links_named_anew(tmp_path):
    root = tmp_path / "DocRepoData-v34"
    with zipfile.ZipFile(ROOTS / "v34.zip") as z:
        z.extractall(root)
    old = sqlite3.connect(root / "System" / "docs.db")
    assert old.execute("PRAGMA user_version").fetchone()[0] == 34
    links = [tuple(r) for r in old.execute("SELECT id, name, description, original FROM documents WHERE original LIKE 'https://%' ORDER BY id")]
    old.close()
    assert [x[0] for x in links] == ["D000005", "D000006"]
    fs = SafeFS([root])
    conn = db.connect(fs, root)
    try:
        assert conn.execute("PRAGMA user_version").fetchone()[0] == db.SCHEMA_VERSION  # 35, and 36 since release 5.274
        assert "own_name" in [r[1] for r in conn.execute("PRAGMA table_info(documents)")]
        assert [tuple(r) for r in conn.execute("SELECT id, name, description, original FROM documents WHERE original LIKE 'https://%' ORDER BY id")] == links
        assert {r[0] for r in conn.execute("SELECT own_name FROM documents")} == {None}
        m = Model(conn)
        assert document_lines(m.documents["D000005"]) == ("Where the vendor's weekly calls are posted", "Teams · Pump package, General")
        assert document_lines(m.documents["D000006"]) == ("Seal flush plan", "OneNote · Seal flush")  # its description made up
        out = edits.rename_link(conn, root, fs, "D000006", "Seal flush notes", AT)
        assert out.message == "Renamed to Seal flush notes." and Model(conn).documents["D000006"].own_name == "Seal flush notes"
    finally:
        conn.close()
