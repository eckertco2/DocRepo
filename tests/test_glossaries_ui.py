"""Glossaries in the browse tool (release 5.171, the design workspace's glossaries plan, decisions 804 to 806), driven
offscreen over the sample data with a made-up equipment list: the view beside Tagged labels, Import… through the form
with every column kept and the tag column guessed, Add these to the tag list too, a glossary's page with Find in rows,
Import again's preview, Rename and Remove, and the pages they write; and (release 5.239, decisions 1056 and 1057) the
Lookup column, Search it only when named, a big import starting only when named, and Remove taking it off both lists."""
from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from datetime import datetime  # noqa: E402

import pytest  # noqa: E402
from PySide6.QtCore import QPoint, Qt  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from docrepo import glossaries  # noqa: E402
from docrepo.config import Settings  # noqa: E402
from docrepo.pages import CONTENTS_FILE, GLOSSARY_DIR  # noqa: E402
from docrepo.ui.browse_window import BrowseWindow  # noqa: E402
from docrepo.ui.capture_window import CaptureWindow  # noqa: E402
from docrepo.ui.context import AppContext  # noqa: E402
from docrepo.ui.glossary_import_dialog import GlossaryImportDialog  # noqa: E402
from docrepo.ui.lists import glossaries as glossary_list  # noqa: E402
from docrepo.ui.tree_view import HTML_ROLE, KEY_ROLE  # noqa: E402
from docrepo.views import VIEW_IDS  # noqa: E402

NOW = datetime(2026, 11, 18, 21, 30)
SHEET = ("Line,Tag No.,Description,Service,Area\n"
         "Line 2,P-204A,Reactor feed pump A,Feed,North\n"
         "Line 2,P-204B,Reactor feed pump B,Feed,North\n"
         "Line 1,V-110,Knock-out drum,,South\n")


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def ctx(qapp, sample_root):
    conn, root, fs = sample_root
    return AppContext(conn, root, fs, Settings(me="P001"), now=lambda: NOW, settings_changed=lambda _: None)


@pytest.fixture
def browse(ctx):
    capture = CaptureWindow(ctx)
    w = BrowseWindow(ctx, capture)
    w.confirm = lambda title, text: True
    w.show_browse()
    yield w
    capture.deleteLater()
    w.deleteLater()


def import_through_the_form(w, path, to_tags: bool = False):
    seen: dict[str, str] = {}

    def run(dialog):
        assert isinstance(dialog, GlossaryImportDialog)
        dialog.load(path)
        seen["name"] = dialog.name.text()
        seen["tag"] = dialog.tag.currentText()
        seen["preview"] = dialog.preview.toPlainText()
        if to_tags:
            dialog.to_tags.setChecked(True)
            seen["description"] = dialog.description.currentText()
            seen["tags"] = dialog.preview.toPlainText()
        assert dialog.import_button.isEnabled()
        dialog.import_now()
        return True
    w.run_dialog = run
    return seen


def test_the_view_is_beside_tagged_labels_and_starts_empty(browse):
    assert VIEW_IDS["glossaries"].section == "Manage"
    ids = [v.id for v in __import__("docrepo.views", fromlist=["VIEWS"]).VIEWS]
    assert ids.index("glossaries") == ids.index("tagged") + 1
    browse.set_view("glossaries")
    QApplication.processEvents()
    assert browse.view == "glossaries" and glossary_list.first(browse) is None
    assert browse.glossary_box.placeholderText().startswith("Find in rows")


def test_import_keeps_every_column_and_writes_its_page(browse, ctx, tmp_path):
    path = tmp_path / "Equipment.csv"
    path.write_text(SHEET, encoding="utf-8")
    seen = import_through_the_form(browse, path)
    browse.set_view("glossaries")
    glossary_list.import_new(browse)
    assert seen["name"] == "Equipment" and seen["tag"] == "Tag No."
    assert "3 rows in 5 columns, the tags in Tag No." in seen["preview"]
    g = glossaries.all_glossaries(ctx.conn)[0]
    assert g.columns == ("Line", "Tag No.", "Description", "Service", "Area") and g.rows == 3
    assert browse.sel == ("glossary", str(g.id))
    html = browse.glossary_page.text()
    assert "Equipment" in html and "Reactor feed pump A" in html and "Knock-out drum" in html
    page = ctx.data_root.joinpath(*GLOSSARY_DIR, "Equipment.md").read_text(encoding="utf-8")
    assert "| Line 2 | P-204A | Reactor feed pump A | Feed | North |" in page
    assert "[Equipment](Views/Glossaries/Equipment.md) (3 rows)" in (ctx.data_root / CONTENTS_FILE).read_text(encoding="utf-8")


def test_find_in_rows_narrows_the_picked_glossary(browse, tmp_path):
    path = tmp_path / "Equipment.csv"
    path.write_text(SHEET, encoding="utf-8")
    import_through_the_form(browse, path)
    glossary_list.import_new(browse)
    glossary_list.set_find(browse, "pump b")
    text = browse.glossary_page.text()
    assert "Reactor feed pump B" in text and "Reactor feed pump A" not in text and "1 row with" in text
    glossary_list.set_find(browse, "")
    assert "Reactor feed pump A" in browse.glossary_page.text()


# ---- read at any number of columns, and a row column by column (release 5.321, decisions 1584 and 1585) ----
WIDE_COLUMNS = ["Line", "Service", "Tag No.", "Description", "Manufacturer", "Model", "Discharge pressure (kPag)", "Area", "Criticality",
                "Lubricant", "Spares held", "Remarks"]
WIDE_ROWS = [["Line 2", "Feed", f"P-{200 + n}A", "Reactor feed pump, horizontal, driven by a made-up motor", "Examplecorp", f"EX-{n}", "1250",
              "North", "High", "", "Mechanical seal; coupling insert", "Overhauled in the spring turnaround\nBearing changed"] for n in range(40)]


@pytest.fixture
def wide(browse, ctx):
    gid = glossaries.create(ctx.conn, "Pumps", WIDE_COLUMNS, 2, WIDE_ROWS, "Pumps.xlsx", NOW)
    browse.resize(1100, 800)
    browse.view, browse.sel = "glossaries", ("glossary", str(gid))
    browse.render_all()
    QApplication.processEvents()
    browse.glossary_page.table.fit()
    return browse.glossary_page


def test_twelve_columns_each_as_wide_as_its_longest_word_and_no_word_broken(wide):
    t = wide.table
    assert t.horizontalScrollBar().maximum() > 0  # the table scrolls sideways, inside the page
    assert wide.facts.horizontalScrollBar().maximum() == 0
    for column in range(t.rows.columnCount()):
        name = t.rows.headerData(column, Qt.Orientation.Horizontal)
        assert " ".join(t.head_lines(column)).split() == name.split()
        words, _font = t.words_for(column)
        for word in {x for r in range(3) for x in t.rows.cell(r, column).split()}:
            assert words.width(word) <= t.columnWidth(column) - 2 * t.pad
        for r in range(3):
            assert " ".join(t.lines(r, column)).split() == t.rows.cell(r, column).split()
    head = t.horizontalHeader()
    assert head.height() >= max(len(t.head_lines(c)) for c in range(12)) * t.head_words.step  # every heading whole
    for r in range(3):
        assert t.rowHeight(r) >= max(len(t.lines(r, c)) for c in range(12)) * t.body_words.step


def test_past_eight_columns_the_tag_comes_first_and_the_facts_stay(wide):
    t = wide.table
    assert t.rows.headerData(0, Qt.Orientation.Horizontal) == "Tag No." and t.rows.cell(0, 0) == "P-200A"
    assert t.verticalScrollBar().value() == 0 and t.horizontalScrollBar().value() == 0
    at = wide.facts.mapToGlobal(QPoint(0, 0))
    t.horizontalScrollBar().setValue(t.horizontalScrollBar().maximum())
    t.verticalScrollBar().setValue(t.verticalScrollBar().maximum())
    assert wide.facts.mapToGlobal(QPoint(0, 0)) == at and wide.facts.isVisible()


def test_eight_columns_or_fewer_keep_the_sheets_order_and_fill_the_page(browse, ctx, tmp_path):
    path = tmp_path / "Equipment.csv"
    path.write_text(SHEET, encoding="utf-8")
    import_through_the_form(browse, path)
    glossary_list.import_new(browse)
    t = browse.glossary_page.table
    assert [t.rows.headerData(c, Qt.Orientation.Horizontal) for c in range(5)] == ["Line", "Tag No.", "Description", "Service", "Area"]


def test_a_row_picked_says_what_its_values_are(wide, browse):
    assert not wide.detail.isVisible() and wide.hint.isVisible()
    wide.table.pick(1)
    QApplication.processEvents()
    pairs = dict(wide.detail.pairs)
    assert pairs["Tag No."] == "P-201A" and pairs["Discharge pressure (kPag)"] == "1250" and "Lubricant" not in pairs  # blank
    assert [n for n, _v in wide.detail.pairs] == [c for c in WIDE_COLUMNS if c != "Lubricant"]  # the sheet's order
    assert "Overhauled in the spring turnaround\nBearing changed" in wide.detail.toPlainText()
    assert wide.detail.isVisible() and not wide.hint.isVisible() and wide.table.height() >= wide.table.minimumHeight()
    QTest.keyClick(wide.table, Qt.Key.Key_Down)
    assert dict(wide.detail.pairs)["Tag No."] == "P-202A"
    browse.render_detail(keep_scroll=True)  # drawn again as anything is saved: the row stays picked
    assert wide.table.picked() == 2 and dict(wide.detail.pairs)["Tag No."] == "P-202A"
    glossary_list.set_find(browse, "p-205a")
    assert wide.table.rows.rowCount() == 1 and wide.table.picked() == -1 and not wide.detail.pairs


def test_a_sheets_words_are_only_words(browse, ctx):
    gid = glossaries.create(ctx.conn, "Odd", ["Tag", "<b>Note</b>"], 0, [["P-1", "<img src=x> & <i>made up</i>"]], "Odd.csv", NOW)
    browse.view, browse.sel = "glossaries", ("glossary", str(gid))
    browse.render_all()
    p = browse.glossary_page
    p.table.pick(0)
    assert "<img src=x> & <i>made up</i>" in p.detail.toPlainText() and "<b>Note</b>" in p.detail.toPlainText()


def test_the_facts_of_a_sheet_of_many_columns_leave_the_table_its_room(browse, ctx):
    columns = [f"A fairly long column name {n}" for n in range(60)]
    gid = glossaries.create(ctx.conn, "Everything", columns, 0, [[f"P-{n}", *["x"] * 59] for n in range(5)], "Everything.csv", NOW)
    browse.resize(1000, 700)
    browse.view, browse.sel = "glossaries", ("glossary", str(gid))
    browse.render_all()
    QApplication.processEvents()
    p = browse.glossary_page
    assert p.facts.height() <= p.height() * 0.46 and p.table.height() >= p.table.minimumHeight()


def test_add_these_to_the_tag_list_too(browse, ctx, tmp_path):
    path = tmp_path / "Equipment.csv"
    path.write_text(SHEET, encoding="utf-8")
    seen = import_through_the_form(browse, path, to_tags=True)
    glossary_list.import_new(browse)
    assert seen["description"] == "Description" and "The tag list" in seen["tags"] and "3 to add" in seen["tags"]
    m = browse.model()
    assert m.tagged.by_key["V110"].description == "Knock-out drum"
    html = browse.pages().tagged_page("P204A")
    assert "In Equipment" in html and "North" in html


def test_import_again_rename_and_remove(browse, ctx, tmp_path):
    path = tmp_path / "Equipment.csv"
    path.write_text(SHEET, encoding="utf-8")
    import_through_the_form(browse, path)
    glossary_list.import_new(browse)
    gid = glossaries.all_glossaries(ctx.conn)[0].id
    again = tmp_path / "Equipment 2.csv"
    again.write_text(SHEET.replace("Knock-out drum", "Knock-out drum relined") + "Line 3,K-401,Air compressor,Utility,East\n", encoding="utf-8")
    seen = import_through_the_form(browse, again)
    glossary_list.import_again(browse, gid)
    assert seen["name"] == "Equipment" and "1 added · 0 gone · 1 changed · 2 as they were" in seen["preview"]
    assert glossaries.get(ctx.conn, gid).rows == 4
    browse.ask_text = lambda title, label, text: "Rotating equipment"
    glossary_list.rename(browse, gid)
    assert glossaries.get(ctx.conn, gid).name == "Rotating equipment"
    folder = ctx.data_root.joinpath(*GLOSSARY_DIR)
    assert "K-401" in (folder / "Rotating equipment.md").read_text(encoding="utf-8")
    assert "renamed Rotating equipment" in (folder / "Equipment.md").read_text(encoding="utf-8")
    asked: list[str] = []
    browse.confirm = lambda title, text: asked.append(text) or True
    glossary_list.remove(browse, gid)
    assert "its 4 rows" in asked[0]
    assert glossaries.get(ctx.conn, gid) is None
    assert "removed this glossary" in (folder / "Rotating equipment.md").read_text(encoding="utf-8")
    assert "Glossaries:" not in (ctx.data_root / CONTENTS_FILE).read_text(encoding="utf-8")


def test_a_failed_import_leaves_nothing(browse, ctx, tmp_path):
    path = tmp_path / "Empty.csv"
    path.write_text("Tag,Description\n", encoding="utf-8")
    dialog = GlossaryImportDialog(browse, ctx)
    dialog.load(path)
    assert not dialog.import_button.isEnabled() and "no rows" in dialog.error.text()
    dialog.import_now()
    assert glossaries.all_glossaries(ctx.conn) == [] and dialog.outcome == ""
    dialog.deleteLater()


# ---- release 5.239: searched by default, or only when named (decisions 1056 and 1057) ----
def bar_labels(w) -> list[str]:
    lay = w.actions_layout
    return [lay.itemAt(i).widget().text() for i in range(lay.count()) if lay.itemAt(i).widget()]


def lookup_cell(w, gid: int) -> str:
    item = next(i for i in w.tree.items() if i.data(0, KEY_ROLE) == ("glossary", str(gid)))
    return item.data(3, HTML_ROLE)


def big_sheet(path, rows: int) -> None:
    path.write_text("Tag,Description\n" + "".join(f"T-{n:05d},Made-up part {n}\n" for n in range(rows)), encoding="utf-8")


def test_the_lookup_column_and_the_page_s_switch(browse, ctx, tmp_path):
    path = tmp_path / "Equipment.csv"
    path.write_text(SHEET, encoding="utf-8")
    import_through_the_form(browse, path)
    glossary_list.import_new(browse)
    gid = glossaries.all_glossaries(ctx.conn)[0].id
    assert browse.tree.headerItem().text(3) == "Lookup"
    assert lookup_cell(browse, gid) == "By default" and ctx.settings.glossary_named_only == []
    assert "Searched by default" in browse.glossary_page.text()
    assert "Search it only when named" in bar_labels(browse) and "Search it by default" not in bar_labels(browse)
    glossary_list.set_by_default(browse, gid, False)
    assert ctx.settings.glossary_named_only == [str(gid)]
    assert Settings.load(ctx.data_root).glossary_named_only == [str(gid)]  # kept in settings.json
    assert "Only when named" in lookup_cell(browse, gid)
    assert "Only when named: the lookup searches it when you type “Equipment:” first" in browse.glossary_page.text()
    assert "Search it by default" in bar_labels(browse) and "Search it only when named" not in bar_labels(browse)
    glossary_list.set_by_default(browse, gid, True)
    assert ctx.settings.glossary_named_only == [] and lookup_cell(browse, gid) == "By default"
    assert "glossary_named_only" not in (ctx.data_root / "Config" / "settings.json").read_text(encoding="utf-8")


def test_a_big_import_starts_only_when_named(browse, ctx, tmp_path):
    said: list[str] = []
    browse.say = lambda text, error=False: said.append(text)
    big = tmp_path / "Plant tags.csv"
    big_sheet(big, 5_001)
    import_through_the_form(browse, big)
    glossary_list.import_new(browse)
    g = glossaries.all_glossaries(ctx.conn)[0]
    assert g.rows == 5_001 and ctx.settings.glossary_named_only == [str(g.id)]
    assert "It has 5,001 rows, so the lookup searches it only when it's named: type “Plant tags:” first." in said[-1]
    assert Settings.load(ctx.data_root).glossary_named_only == [str(g.id)]
    small = tmp_path / "Spares.csv"
    big_sheet(small, 5_000)
    import_through_the_form(browse, small)
    glossary_list.import_new(browse)
    s = next(x for x in glossaries.all_glossaries(ctx.conn) if x.name == "Spares")
    assert s.rows == 5_000 and str(s.id) not in ctx.settings.glossary_named_only and "only when it's named" not in said[-1]
    glossary_list.set_by_default(browse, g.id, True)  # the owner's choice, which Import again keeps
    import_through_the_form(browse, big)
    glossary_list.import_again(browse, g.id)
    assert ctx.settings.glossary_named_only == [] and "only when it's named" not in said[-1]
    glossary_list.set_by_default(browse, s.id, False)
    import_through_the_form(browse, small)
    glossary_list.import_again(browse, s.id)
    assert ctx.settings.glossary_named_only == [str(s.id)]


def test_remove_takes_it_off_both_lists(browse, ctx, tmp_path):
    path = tmp_path / "Equipment.csv"
    path.write_text(SHEET, encoding="utf-8")
    import_through_the_form(browse, path)
    glossary_list.import_new(browse)
    gid = glossaries.all_glossaries(ctx.conn)[0].id
    glossary_list.set_by_default(browse, gid, False)
    ctx.settings.glossary_recent = [str(gid), "99"]
    glossary_list.remove(browse, gid)
    assert ctx.settings.glossary_named_only == [] and ctx.settings.glossary_recent == ["99"]
    saved = Settings.load(ctx.data_root)
    assert saved.glossary_named_only == [] and saved.glossary_recent == ["99"]
