"""The task page's Files and Links groups, without Qt (release 5.278, the design workspace's
``docs/mods/file-navigation-plan.md``, release D, decision 1333): the work window's Files rows (``file_list.rows``) over
the page's tasks, one line a file, grouped by type with small grey heads and counts, the task's pinned files first, versions
folded, the limit across groups; a link to a file among the files with its ring (``ftr:``); the Links group only the
links that aren't files. Over ``files_example``'s made-up work; every name and address here is made up."""
from __future__ import annotations

import html as html_lib
import re

import pytest

from docrepo import captures, detail, file_list, pins
from docrepo import summary as qs
from docrepo.activity import Line
from docrepo.detail import ROW_DESC_CHARS, PageState, Pages, cut_name
from docrepo.model import Model
from files_example import REFS, Files, doc, make_files, note
from workspace_example import AT

TODAY = AT.date()  # Thursday 12 Nov 2026
LONG = ("The weekly vendor data book for the new pump skid, with every datasheet, curve and test certificate the vendor has "
        "sent so far")
FOLDER = ("https://example.sharepoint.com/sites/Ops/Shared%20Documents/Forms/AllItems.aspx"
          "?id=%2Fsites%2FOps%2FShared%20Documents%2FVendor%20data")


@pytest.fixture
def env(sample_root) -> tuple:
    conn, root, fs = sample_root
    return conn, make_files(conn, root, fs)


def pages(conn) -> Pages:
    return Pages(Model(conn), TODAY, lambda _cid: "", "P001", conn, reference_links=REFS)


def rows_of(html: str) -> list[str]:
    """The file rows of a Files group's table: those with a mark."""
    return [r for r in re.findall(r"<tr>.*?</tr>", html, re.S) if 'src="ft' in r]


def heads_of(html: str) -> list[tuple[str, str]]:
    """Each group's head: its words and its count."""
    return re.findall(r'<span class="month">([^<]+)</span> <span class="rel">(\d+)</span>', html)


def files(conn, f: Files, task: str | None = None, ids: list[str] | None = None, limit: int | None = None) -> str:
    p = pages(conn)
    task = task or f.work.crane
    return p.files_body(p.m.task(task), ids or p.m.scope_ids(task, "descendants"), limit, intro=False)


# ---- one line a file, grouped by type (decision 1333) ----
def test_each_file_is_one_line_under_its_type(env):
    conn, f = env
    html = files(conn, f)
    rows = rows_of(html)
    assert len(rows) == 3 and all("<br" not in r and "\n" not in r and r.count('class="tl"') == 1 for r in rows)
    assert heads_of(html) == [("Excel", "2"), ("PDF", "1")]  # the kind chips' order, each with its count, newest first
    assert "Tie-in list rev C.xlsx" in rows[0] and "Weld map.xlsx" in rows[1]
    # the two days' columns, named once, on the first head
    assert html.count(">Last&nbsp;opened<") == 1 and html.count(">Added<") == 1 and html.index(">Added<") < html.index("ftr:sheet")
    pump = next(r for r in rows if "Pump curve rev B.pdf" in r)
    assert 'src="ft:pdf"' in pump and 'src="lk:link"' in pump  # a linked file keeps the link mark (decision 631)
    assert ">The vendor&#x27;s curve for the new pump<" in pump  # its words in grey after its name
    assert re.search(r'class="rel"[^>]*>1 Oct</td></tr>$', pump)  # Added at the right


def test_a_link_to_a_file_has_the_ring_and_its_versions_folded(env):
    conn, f = env
    rev_c = rows_of(files(conn, f))[0]
    assert 'src="ftr:sheet"' in rev_c and f'width="{detail.RING_MARK}"' in rev_c and 'title="A link: the file isn' in rev_c
    assert f'href="opendoc:{f.rev_c}"' in rev_c and f'href="copylink:{f.rev_c}"' in rev_c and ">Copy link<" in rev_c
    # rev B (saved) and rev A (an old version) fold under it (decision 1321): "2 older", each in the tooltip, a link to Find
    # files on its task, which lists them
    older = re.search(rf'<a href="taskview:{f.work.crane}" title="Older: ([^"]+)"><span class="sub">2 older</span></a>', rev_c)
    assert older and "Tie-in list rev B.xlsx" in older.group(1) and "Tie-in list rev A.xlsx" in older.group(1)
    assert older.group(1).endswith("Click to see them in Find files.")
    assert "Details" not in rev_c  # on its right-click menu (``file_menu.page_menu``)
    # the ring's cell has no padding, so the marks' column is no wider than the others' (22 px)
    assert 'width="22" style="padding-left: 0px; padding-right: 0px; padding-top: 0px; padding-bottom: 0px"><img src="ftr:' in rev_c


def test_an_old_version_kept_by_replace_it_folds_under_its_file(env):
    """Replace it (release 5.206) names an old version "… (replaced <day>).xlsx"; it folds under the file that took its place
    all the same (found in building release 5.278)."""
    conn, f = env
    conn.execute("UPDATE saved_copies SET name = ? WHERE id = ?", ("Tie-in list rev A (replaced 2026-10-01).xlsx", f.rev_a))
    conn.commit()
    rev_c = rows_of(files(conn, f))[0]
    assert ">2 older<" in rev_c and "Tie-in list rev A (replaced 2026-10-01).xlsx" in rev_c


def survey_sheet(conn, f: Files, new_name: str = "2026-10-08 Survey sheet.xlsx") -> tuple[str, int, int]:
    """A sheet saved on the survey, and its old version kept by Replace it on the same document (release 5.206): the
    document, the saved file and the old one."""
    c = note(conn, f.work.survey, "2026-10-08 09:00:00", "The survey sheet")
    d = doc(conn, c, "Survey sheet.xlsx", "C:\\Work\\Survey sheet.xlsx", held=True)
    new = captures.add_saved_copy(conn, task=f.work.survey, name=new_name, document=d, from_capture=c)
    old = captures.add_saved_copy(conn, task=f.work.survey, name="2026-10-01 Survey sheet (replaced 2026-10-08).xlsx",
                                  document=d, from_capture=c, replaced="2026-10-08", old=True)
    return d, new, old


def test_a_pin_is_the_current_file_s_and_its_old_version_folds_under_it(env):
    """Replace it keeps the old copy on the same document, so a pin is the current file's alone (release 5.278): the old
    version isn't pinned, isn't in Pinned on the page or in At hand, and folds under its file."""
    conn, f = env
    d, new, old = survey_sheet(conn, f)
    pins.set_pinned(conn, f.work.survey, d, True)
    p = pages(conn)
    rows = [r for r in file_list.rows(p, f.work.survey) if r.chip != "Links"]
    assert [r.copy for r in rows] == [new] and rows[0].pinned
    assert [o.copy for o in rows[0].older] == [old] and rows[0].older[0].pin == -1
    html = files(conn, f, f.work.survey)
    assert heads_of(html) == [("Pinned", "1")] and len(rows_of(html)) == 1 and ">1 older<" in rows_of(html)[0]
    pinned = dict(file_list.at_hand(rows, p, f.work.survey).groups)["Pinned"]
    assert len(pinned) == 1 and "2026-10-01" not in pinned[0].name


def test_an_old_version_of_a_document_of_its_own_keeps_the_pin_set_while_it_was_current(env):
    """When the file that took its place is a new document, a pin set on the old one before it was replaced is still its own
    (release 5.278): listed in Pinned, so it can be unpinned, and not folded away; once unpinned it folds under its file."""
    conn, f = env
    c = note(conn, f.work.survey, "2026-10-08 09:00:00", "The survey sheet")
    d_old = doc(conn, c, "Survey sheet.xlsx", "C:\\Work\\Survey sheet.xlsx", held=True)
    d_new = doc(conn, c, "Survey sheet v2.xlsx", "C:\\Work\\Survey sheet v2.xlsx", held=True)
    new = captures.add_saved_copy(conn, task=f.work.survey, name="2026-10-08 Survey sheet.xlsx", document=d_new, from_capture=c)
    old = captures.add_saved_copy(conn, task=f.work.survey, name="2026-10-01 Survey sheet (replaced 2026-10-08).xlsx",
                                  document=d_old, from_capture=c, replaced="2026-10-08", old=True)
    pins.set_pinned(conn, f.work.survey, d_old, True)
    sheets = [r for r in file_list.rows(pages(conn), f.work.survey) if "Survey sheet" in r.name]
    assert {r.copy: r.pinned for r in sheets} == {old: True, new: False} and not any(r.older for r in sheets)
    pins.set_pinned(conn, f.work.survey, d_old, False)
    sheets = [r for r in file_list.rows(pages(conn), f.work.survey) if "Survey sheet" in r.name]
    assert [r.copy for r in sheets] == [new] and [o.copy for o in sheets[0].older] == [old]


def test_an_old_version_folds_under_the_file_that_holds_its_document(env):
    """An old version joins the saved file on its document first, whatever the new file is named (release 5.278), and only
    then a file of its own name."""
    conn, f = env
    _d, new, old = survey_sheet(conn, f, "2026-10-08 Survey results.xlsx")
    rows = [r for r in file_list.rows(pages(conn), f.work.survey) if r.chip != "Links"]
    assert [r.copy for r in rows] == [new] and [o.copy for o in rows[0].older] == [old]
    assert "Survey results.xlsx" in rows[0].name


def test_the_words_after_a_name_are_cut_with_the_whole_in_the_tooltip(env):
    conn, f = env
    c = note(conn, f.work.crane, "2026-10-07 09:00:00", "The data book")
    doc(conn, c, "Vendor data book.pdf", "C:\\Work\\Vendor data book.pdf", LONG)
    row = next(r for r in rows_of(files(conn, f)) if "Vendor data book.pdf" in r)
    shown = re.search(r'<span class="faint" title="([^"]+)">([^<]+)</span>', row)
    assert shown and shown.group(1) == LONG and shown.group(2).endswith("…") and len(shown.group(2)) <= ROW_DESC_CHARS + 1
    assert ROW_DESC_CHARS == 70


def name_cell(row: str) -> str:
    """A file row's name cell as it reads: its words, without tags."""
    cell = re.findall(r"<td[^>]*>(.*?)</td>", row, re.S)[1]
    return html_lib.unescape(re.sub(r"<[^>]+>", "", cell))


@pytest.mark.parametrize("width", [1040, 787, 600, 400])
def test_a_row_keeps_to_one_line_at_the_page_s_width(env, width):
    """The words are cut to the room the row has left (``row_room``), and a name longer than the room is cut too, the whole in
    its tooltip, so no row wraps at the page's width; with too little room left, the words are left out."""
    conn, f = env
    c = note(conn, f.work.crane, "2026-10-07 09:00:00", "The data book")
    long_name = "Vendor data book for the new pump skid with every datasheet and curve, issue 4.pdf"
    doc(conn, c, long_name, "C:\\Work\\Vendor data book.pdf", LONG)
    p = pages(conn)
    room = detail.row_room(width)
    html = p.files_body(p.m.task(f.work.crane), p.m.scope_ids(f.work.crane, "descendants"), intro=False, width=width)
    for row in rows_of(html):
        assert len(name_cell(row)) <= room, (width, name_cell(row))
    book = next(r for r in rows_of(html) if "Vendor data book" in r)
    assert f"{long_name} · " in book or long_name in name_cell(book)  # the whole name: shown, or in its tooltip
    links = p.links_group(p.m.task(f.work.crane), width=width)
    assert links.count("<tr>") == 1 and "<br" not in links


def test_the_task_pins_come_first(env):
    conn, f = env
    pins.set_pinned(conn, f.work.crane, f.pump, True)
    html = files(conn, f)
    assert heads_of(html) == [("Pinned", "1"), ("Excel", "2")]  # not listed again under PDF
    assert "Pump curve rev B.pdf" in rows_of(html)[0]


def test_a_file_on_a_task_under_the_page_has_its_arrow(env):
    conn, f = env
    html = files(conn, f, f.work.project)
    weld = next(r for r in rows_of(html) if "Weld map.xlsx" in r)
    assert f'href="task:{f.work.rig}"' in weld and ">↳</span>" in weld and "under this task" in weld
    p = pages(conn)
    assert "above this task" in p.arrow_chip(f.work.project, "↑") and p.arrow_chip(f.work.project, "") == ""


def test_the_limit_counts_rows_across_the_groups(env):
    conn, f = env
    html = files(conn, f, limit=2)
    assert len(rows_of(html)) == 2 and heads_of(html) == [("Excel", "2")]  # the PDF group not reached
    assert "Show all 3 in Find files" in html and f"taskview:{f.work.crane}" in html
    cut = files(conn, f, limit=1)  # a group cut short keeps its whole count in its head
    assert len(rows_of(cut)) == 1 and heads_of(cut) == [("Excel", "2")]
    assert "Show all" not in files(conn, f, limit=3)


def test_the_page_counts_its_files_as_it_lists_them(env):
    conn, f = env
    parts = pages(conn).task_parts(f.work.crane, PageState())
    assert parts["files_short"] == "3" and len(rows_of(parts["files"])) == 3  # rev C, with rev B and rev A folded; the pump curve; the weld map
    assert files(conn, f, ids=[f.work.survey]) == '<p class="note">No files yet.</p>'


# ---- the Links group: only links that aren't files (decision 1333) ----
def test_links_lists_only_the_links_that_are_not_files(env):
    conn, f = env
    p = pages(conn)
    crane = p.task_parts(f.work.crane, PageState())
    assert "Tie-in list rev C.xlsx" not in crane["links"] and "Crane vendor&#x27;s booking page" in crane["links"]
    assert crane["links_short"] == "1" and ">Copy link<" in crane["links"]
    project = p.task_parts(f.work.project, PageState())
    words = re.sub(r"<[^>]+>", " ", project["links"])
    assert "Piping channel" in words and "Drawings" in words and "Work order" in words
    assert "Crane vendor" in words and project["links_short"] == "4"  # its subtask's link in the notes too
    assert ">Copy path<" in project["links"]  # a folder's
    # one line each: the name, then its second line in grey; no two spaces running
    rows = re.findall(r"<tr>.*?</tr>", project["links"])
    assert all("<br" not in r and "  " not in r for r in rows)
    # in the Links group's order: the reference field's link, the links and folders, then the link in the notes
    assert words.index("Work order") < words.index("Piping channel") < words.index("Crane vendor")


SITE = "https://example.sharepoint.com/sites/line2/SitePages/Lift%20plan.aspx"
LAN = "\\\\fileserver\\eng\\Crane lift\\"


def test_a_subtask_s_links_and_folders_are_on_its_parent_s_page(env):
    """The Links group gathers what the page gathers (release 5.278): a subtask's site link and LAN folder are on its
    parent's page, each with ↳ to the subtask, and counted; with more than SHOWN, Find files' link follows; and a parent's
    are on its subtask's page with the Whole family, with ↑."""
    conn, f = env
    c = note(conn, f.work.crane, "2026-10-09 10:00:00", "Where the lift is planned")
    site = doc(conn, c, "Lift plan", SITE)
    lan = doc(conn, c, "Crane lift", LAN)
    p = pages(conn)
    project = p.task_parts(f.work.project, PageState())
    assert project["links_short"] == "6" and len(re.findall(r"<tr>.*?</tr>", project["links"])) == 5  # SHOWN of them
    assert "Show link files in Find files" in project["links"] and f"taskviewlinks:{f.work.project}" in project["links"]
    xs = p.page_links(p.m.task(f.work.project))
    mine = [r for r in xs if r.document in (site, lan)]
    assert len(mine) == 2 and all(r.task == f.work.crane and r.arrow == "↳" for r in mine)
    shown = p.links_group(p.m.task(f.work.project), [r for r in xs if r.kind != "Reference"], 1040)
    lift = next(r for r in re.findall(r"<tr>.*?</tr>", shown) if f"opendoc:{site}" in r)
    assert f'href="task:{f.work.crane}"' in lift and ">↳</span>" in lift and ">Copy link<" in lift
    folder = next(r for r in re.findall(r"<tr>.*?</tr>", shown) if f"opendoc:{lan}" in r)
    assert 'src="lk:folder"' in folder and ">Copy path<" in folder and ">↳</span>" in folder
    # the subtask's page with the Whole family: its parent's links, with ↑; with its own scope, not
    crane = p.task_parts(f.work.crane, PageState(scope="family"))
    assert "Piping channel" in crane["links"] and ">↑</span>" in crane["links"]
    assert "Piping channel" not in p.task_parts(f.work.crane, PageState())["links"]


def test_a_link_to_a_file_only_leaves_the_links_group_empty(env):
    conn, f = env
    c = note(conn, f.work.survey, "2026-10-09 09:00:00", "The live list")
    captures.link_document(conn, c, f.rev_c, save_a_copy=False, extract=False)
    p = pages(conn)
    parts = p.task_parts(f.work.survey, PageState())
    assert "links" not in parts and "ftr:sheet" in parts["files"]


# ---- names cut to their line ----
def test_a_name_is_cut_with_its_type_kept():
    assert cut_name("2026 Q3 Vendor_data_book_for_the_new_pump.pdf", 30) == "2026 Q3 Vendor_data_book….pdf"
    assert cut_name("Vendor data book for the new pump skid.pdf", 30) == "Vendor data book for the….pdf"  # at a word near the cut
    assert cut_name("Line 2 team site home page for the east cell", 20) == "Line 2 team site…"
    assert cut_name("Weld map.xlsx", 30) == "Weld map.xlsx"
    for name in ("2026 Q3 Vendor_data_book_for_the_new_pump.pdf", "A" * 80, "Report v2.1 for the east cell of line 2"):
        for limit in (10, 16, 30):
            assert len(cut_name(name, limit)) <= limit, (name, limit)


def test_the_wide_page_s_rail_cuts_its_links_to_the_rail(env):
    """On a wide page the Links group is in the rail, its rows cut to the rail's width; the history's Files tab to its
    column's (release 5.278)."""
    conn, f = env
    c = note(conn, f.work.crane, "2026-10-09 10:00:00", "The data book")
    doc(conn, c, "Vendor data book for the new pump skid with every datasheet and curve, issue 4.pdf", "C:\\Work\\Vendor data book.pdf", LONG)
    p = pages(conn)
    wide = p.task_page(f.work.crane, PageState(tab="files"), 1040)
    # the link in the crane's notes, "Crane vendor's booking page", in the rail
    booking = re.search(r'<a href="openurl:https%3A%2F%2Fcrane[^"]*" title="([^"]+)">([^<]+)</a>', wide)
    assert booking and booking.group(2).endswith("…") and len(html_lib.unescape(booking.group(2))) <= detail.link_room(detail.RAIL)
    assert html_lib.unescape(booking.group(1)).startswith("Crane vendor's booking page · ")  # the whole in its tooltip
    narrow = p.task_page(f.work.crane, PageState(), 600)
    assert ">Crane vendor&#x27;s booking page</a>" in narrow
    # the Files tab, in the main column beside the rail
    column = min(1040, detail.PAGE_MAX) - 24 - 1 - 20 - detail.RAIL
    tab = wide[wide.index('class="tabon"'):]
    assert rows_of(tab) and all(len(name_cell(r)) <= detail.row_room(column) for r in rows_of(tab))


# ---- one build of the rows a page (release 5.278) ----
def test_a_page_builds_its_files_rows_once(env, monkeypatch):
    conn, f = env
    p = pages(conn)
    built: list[str] = []
    rows = file_list.rows
    monkeypatch.setattr(file_list, "rows", lambda *a, **k: built.append("rows") or rows(*a, **k))
    p.task_parts(f.work.project, PageState())
    assert built == ["rows"]
    built.clear()
    p.task_page(f.work.project, PageState(tab="files"), 1040)
    assert built == ["rows"]
    built.clear()
    p.task_page(f.work.project, PageState(tab="files"), 1040, part="bottom")
    assert built == ["rows"]


# ---- the quick summary names a link as A's lists do ----
def test_the_quick_summary_names_a_link_by_what_it_is(env):
    conn, f = env
    c = note(conn, f.work.crane, "2026-11-10 09:00:00", "Vendor data - All Documents")
    doc(conn, c, "Vendor data - All Documents", FOLDER)
    b = qs.Builder(Model(conn), TODAY, "P001", conn)
    x = Line(f"c:{c}", "2026-11-10 09:00", f.work.crane, f.work.crane, ["note", "doc"], "Note", "Vendor data - All Documents", [], ("capture", c))
    assert b.change_words(x) == "note: Vendor data"
    words = Line("c:x", "2026-11-10 09:00", f.work.crane, f.work.crane, ["note"], "Note", "Booked the crane.", [], ("capture", c))
    assert b.change_words(words) == "note: Booked the crane"
