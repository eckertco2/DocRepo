"""Notes linked to files (release 5.324; the design workspace's ``docs/mods/email-notes-2026-12-28-plan.md``, decisions 1598
to 1603), without Qt: the link's form in the markup, what it covers, Save giving a new file's links its document, notes
about a file and the version they were written on, the list ``[[`` opens, and the pages the agents read. Over the made-up
sample data; every file here is made up."""
from __future__ import annotations

from dataclasses import replace
from datetime import datetime, timedelta

import pytest

from docrepo import edits, file_cards, file_edits, file_notes, items, markup, notes_page
from docrepo.config import Settings
from docrepo.file_notes import Row, cover
from docrepo.model import Model
from docrepo.pages import capture_dir, write_pages
from docrepo.save import CaptureDraft, FileRow, NewTaskFields, item_names, save_capture

SETTINGS = Settings(me="P001")
AT = datetime(2026, 10, 9, 9, 0)
RIGGING, INSTALLATION = "T000012", "T000008"


def to(target: str, words: str) -> str:
    return f'<a href="{target}">{words}</a>'


def save(root, draft: CaptureDraft, at: datetime = AT):
    conn, data_root, fs = root
    r = save_capture(conn, data_root, fs, SETTINGS, draft, at)
    assert r.capture_id or r.noted_on, r
    return Model(conn), r.capture_id


def linked_note(root, tmp_path, content: str, name: str = "Lift study.txt", at: datetime = AT, task: str = RIGGING, **row):
    """A capture whose text links to a file it brings, by the key ``9a1c``: (the Model, the capture, the document)."""
    src = tmp_path / name
    src.write_text("Made up.", encoding="utf-8")
    m, cid = save(root, CaptureDraft(content=content, formatted=True, task=task,
                                     files=[FileRow(name, str(src), "The lift study", save_a_copy=True, link_key="9a1c", **row)]), at)
    return m, cid, m.captures[cid].document_ids[0]


# ---- the link's form (1599) ----
def test_a_file_link_reads_and_writes_back_in_text_and_in_a_heading():
    text = f'- See {to("document:D000012", "Rigging plan")} first'
    assert markup.file_links(text) == ["document:D000012"] and markup.to_plain(text) == "- See Rigging plan first"
    assert "openfile:D000012" in markup.to_html(text) and "document:" not in markup.to_html(text)
    head = f'## Notes on {to("document:D000012", "Rigging plan")}'
    assert markup.heading_of(head) == (2, "Notes on Rigging plan") and markup.heading_kept(head) == head
    line = notes_page.lines_of(head)[0]
    assert line.text == "Notes on Rigging plan" and notes_page.write([line]) == head


@pytest.mark.parametrize("typed", ['<a href="document:D000001">x</a>', "[[D000001", "document:D000001", "[x](document:D000001)"])
def test_text_that_looks_like_a_link_stays_text(sample_root, typed):
    m, cid = save(sample_root, CaptureDraft(content=typed + "\n# not a heading", task=RIGGING))
    assert file_notes.linked_in(m.pages[RIGGING]) == set() and "D000001" not in file_notes.by_document(m)
    kept = markup.heading_line(typed, 1)  # typed in a heading
    assert markup.file_links(kept) == [] and markup.heading_of(kept)[1] == typed


# ---- what it covers (1600) ----
def test_coverage_follows_the_outline():
    a, b, c = "document:D1", "document:D2", "document:D3"
    rows = [Row("heading", 1, (a,)), Row("line"), Row("item", 0, (b,)), Row("item", 1), Row("item", 2, (c,)), Row("item", 0),
            Row("heading", 2), Row("line"), Row("blank"), Row("heading", 1), Row("line", 0, (a,)), Row("line")]
    got = [(s.target, s.start, s.end) for s in cover(rows)]
    assert got == [(a, 0, 8), (b, 2, 5), (c, 4, 5), (a, 10, 11)]  # deeper ones add; the empty line at the end is nobody's
    assert [(s.start, s.end) for s in cover([Row("heading", 2, (a,)), Row("line"), Row("end"), Row("line")])] == [(0, 2)]


def test_coverage_moves_with_the_line():
    link = to("document:D000001", "plan")
    under = file_notes.page_spans(f"- Crane\n  - {link}\n    - bay 4\n  - other")
    out = file_notes.page_spans(f"- Crane\n- {link}\n    - bay 4\n  - other")
    assert [(s.start, s.end) for s in under] == [(1, 3)] and [(s.start, s.end) for s in out] == [(1, 4)]


# ---- Save (1599) ----
def test_save_gives_a_new_files_links_its_document(sample_root, tmp_path):
    m, cid, doc = linked_note(sample_root, tmp_path, f'# On {to("capfile:9a1c", "the study")}\nCrane is 80 t\n- see {to("capfile:9a1c", "p. 4")}\n'
                                                     f'- and {to("capfile:dead", "gone")}')
    page = m.pages[RIGGING]
    assert f'# On {to(f"document:{doc}", "the study")}' in page and to(f"document:{doc}", "p. 4") in page
    assert "capfile" not in page and "- and gone" in page  # a key whose file wasn't kept is its words
    kept = (sample_root[1].joinpath(*capture_dir(m.captures[cid])) / "capture.md").read_text(encoding="utf-8")
    assert "capfile" not in kept and f"document:{doc}" in kept


def test_a_split_notes_link_takes_its_file_along(sample_root, tmp_path):
    src = tmp_path / "Crane card.txt"
    src.write_text("Made up.", encoding="utf-8")
    m0 = Model(sample_root[0])
    text = (f"# #{m0.task(RIGGING).title}\nBay 4\n# #{m0.task(INSTALLATION).title}\nSee {to('capfile:9a1c', 'the card')}")
    conn, data_root, fs = sample_root
    save_capture(conn, data_root, fs, SETTINGS,
                 CaptureDraft(content=text, formatted=True, files=[FileRow("Crane card.txt", str(src), "The card", link_key="9a1c", section=RIGGING)]), AT)
    m = Model(conn)
    assert len(m.captures) == len(m0.captures) + 2
    doc = next(d.id for d in m.documents.values() if d.name == "Crane card.txt")
    assert to(f"document:{doc}", "the card") in m.pages[INSTALLATION]


# ---- notes about a file (1601 and 1603) ----
def test_notes_about_a_file_by_day_and_task(sample_root, tmp_path):
    conn, data_root, fs = sample_root
    m, _, doc = linked_note(sample_root, tmp_path, f'- {to("capfile:9a1c", "Study")}: crane is 80 t\n  - check bay 4\n- not about it')
    save(sample_root, CaptureDraft(content=f'{to(f"document:{doc}", "Study")} agreed', formatted=True, task=INSTALLATION), AT + timedelta(days=1))
    m = Model(conn)
    groups = file_notes.notes_about(m, doc)
    assert [(str(g.day), g.task) for g in groups] == [("2026-10-10", INSTALLATION), ("2026-10-09", RIGGING)]
    assert groups[1].notes[0].lines == ("- Study: crane is 80 t", "  - check bay 4")
    card = file_cards.card(__import__("docrepo.pages", fromlist=["Pages"]).Pages(m, AT.date(), AT), m.documents[doc])
    assert "## Notes about this file" in card and "> - Study: crane is 80 t" in card and "not about it" not in card
    assert card.index("Sat 10 Oct 2026") < card.index("Fri 9 Oct 2026")


def test_the_index_is_kept_with_the_model(sample_root, tmp_path):
    m, _, _doc = linked_note(sample_root, tmp_path, f'{to("capfile:9a1c", "Study")}')
    assert file_notes.by_document(m) is file_notes.by_document(m)


def test_a_discarded_tasks_notes_are_left_out(sample_root, tmp_path):
    m, _, doc = linked_note(sample_root, tmp_path, f'{to("capfile:9a1c", "Study")}')
    assert file_notes.notes_about(m, doc)
    sample_root[0].execute("UPDATE tasks SET discarded = 1 WHERE id = ?", (RIGGING,))
    assert not file_notes.notes_about(Model(sample_root[0]), doc)


def test_notes_on_a_version_replaced_say_which(sample_root, tmp_path):
    m, _, doc = linked_note(sample_root, tmp_path, f'{to("capfile:9a1c", "Study")} says 80 t')
    later = AT + timedelta(days=3)
    m, _, again = _replace(sample_root, tmp_path, doc, later)
    assert again == doc
    notes = [n for g in file_notes.notes_about(m, doc) for n in g.notes]
    assert [file_notes.version_words(m, doc, n) for n in notes] == ["", "written on 2026-10-09 Lift study (replaced 2026-10-12).txt, replaced since"]


def _replace(root, tmp_path, doc: str, at: datetime):
    from docrepo.duplicates import REPLACE

    there = tmp_path / "newer"
    there.mkdir()
    return linked_note(root, there, f'{to("capfile:9a1c", "Study")} now says 90 t', at=at, answer=REPLACE, match=doc)


def test_an_edit_that_takes_the_link_off_writes_the_files_card(sample_root, tmp_path):
    conn, root, fs = sample_root
    m, _, doc = linked_note(sample_root, tmp_path, f'{to("capfile:9a1c", "Study")} says 80 t')
    write_pages(m, root, fs, AT.date(), AT)
    card = root / "Documents" / doc / "card.md"
    assert "says 80 t" in card.read_text(encoding="utf-8")
    edits.save_page(conn, root, fs, RIGGING, m.pages[RIGGING].replace(to(f"document:{doc}", "Study"), "Study"), AT + timedelta(hours=1))
    assert "Notes about this file" not in card.read_text(encoding="utf-8")


# ---- what the agents read ----
def test_task_md_names_the_file(sample_root, tmp_path):
    m, _, doc = linked_note(sample_root, tmp_path, f'# On {to("capfile:9a1c", "the study")}\nSee {to("capfile:9a1c", "p. 4")}')
    write_pages(m, sample_root[1], sample_root[2], AT.date(), AT)
    text = (sample_root[1] / "Tasks" / RIGGING / "Task.md").read_text(encoding="utf-8")
    assert f"the study (file: Lift study.txt, {doc})" in text and f"p. 4 (file: Lift study.txt, {doc})" in text and "<a href" not in text


def test_a_moved_line_keeps_its_link(sample_root, tmp_path):
    conn, root, fs = sample_root
    m, _, doc = linked_note(sample_root, tmp_path, f'- {to("capfile:9a1c", "Study")}: bay 4\n- other')
    at = next(i for i, x in enumerate(m.pages[RIGGING].split("\n")) if "Study" in x)
    edits.move_lines(conn, root, fs, RIGGING, at, at + 1, INSTALLATION, AT + timedelta(hours=1))
    m = Model(conn)
    assert file_notes.linked_in(m.pages[RIGGING]) == set()
    assert [(g.task, str(g.day)) for g in file_notes.notes_about(m, doc)] == [(INSTALLATION, "2026-10-09")]


# ---- the list (1598) ----
def test_the_lists_groups_in_order_each_file_once(sample_root, tmp_path):
    m, _, doc = linked_note(sample_root, tmp_path, "x")
    held = [file_notes.Held("ab12", "New drawing.pdf", "The bay layout")]
    first = file_notes.choices(m, [RIGGING], "", held)
    assert [g.title for g in first][:2] == [file_notes.CAPTURE_FILES, file_notes.TASK_FILES]
    assert file_notes.ALL_FILES not in [g.title for g in first]  # only once something is typed
    assert first[0].choices[0].words == "The bay layout" and first[0].choices[0].target == "capfile:ab12"
    found = file_notes.choices(m, [RIGGING], "lift", held)
    assert [c.target for g in found for c in g.choices].count(f"document:{doc}") == 1
    everywhere = file_notes.choices(m, [], "lift stu")
    assert [g.title for g in everywhere] == [file_notes.ALL_FILES] and everywhere[0].choices[0].name == "Lift study.txt"
    assert file_notes.choices(m, [RIGGING], "zzzz", held) == []
    known = [replace(held[0], document=doc)]
    assert f"document:{doc}" not in [c.target for g in file_notes.choices(m, [RIGGING], "", known) for c in g.choices]


@pytest.mark.parametrize("before, typed", [("see [[", ""), ("see [[lift st", "lift st"), ("see [[lift]] st", None), ("see [lift", None),
                                           ("[[" + "x" * 61, None)])
def test_what_is_typed_after_the_brackets(before, typed):
    assert file_notes.typing(before) == typed


def test_a_heading_with_a_link_keeps_it_when_items_are_stored(sample_root):
    names = item_names(Model(sample_root[0]), SETTINGS)
    head = f'# {to("document:D000001", "Plan")} with @Tom Becker'
    stored = items.store(head, names, True)
    assert markup.file_links(stored) == ["document:D000001"]


def test_a_file_taken_off_its_task_keeps_its_notes_and_its_link(sample_root, tmp_path):
    conn, root, fs = sample_root
    m, _, doc = linked_note(sample_root, tmp_path, f'{to("capfile:9a1c", "Study")} says 80 t')
    file_edits.remove(conn, root, fs, file_edits.targets(m, doc, [RIGGING])[0], AT + timedelta(hours=1))
    m = Model(conn)
    assert to(f"document:{doc}", "Study") in m.pages[RIGGING] and file_notes.notes_about(m, doc)
    assert file_notes.facts(m, doc).live


@pytest.mark.parametrize("meeting", [False, True])
def test_no_key_is_left_anywhere_after_a_save_that_makes_tasks(sample_root, tmp_path, meeting):
    """A follow-up and what's under it go to their own task's page: their links name the document too."""
    conn = sample_root[0]
    src = tmp_path / "Lift study.txt"
    src.write_text("Made up.", encoding="utf-8")
    text = (f'# Loads in {to("capfile:9a1c", "the study")}\n- @Tom Becker to check {to("capfile:9a1c", "the study")}\n'
            f'  - see {to("capfile:9a1c", "p. 4")}\n**new task, Order shackles from {to("capfile:9a1c", "the list")}')
    kind = {"meeting": True, "meeting_name": "2026-10-09 Lift review"} if meeting else {"task": RIGGING}
    save(sample_root, CaptureDraft(content=text, formatted=True, files=[FileRow("Lift study.txt", str(src), "x", save_a_copy=True, link_key="9a1c")], **kind))
    left = [line for line in conn.iterdump() if "capfile:" in line]
    assert left == []
    m = Model(conn)
    doc = next(d.id for d in m.documents.values() if d.name == "Lift study.txt")
    assert file_notes.notes_about(m, doc)
    titled = [t.title for t in m.tasks.values() if "document:" in t.title or "<a " in t.title]
    assert titled == []


# ---- the review of 5.324 ----
@pytest.mark.parametrize("pieces", [
    [("S:\\Eng\\", ""), ("the study", "document:D000001")],
    [("the study \\\\", "document:D000001"), (" now\\", "")],
    [("a\\ ", "document:D000001"), (" ", "")],
    [('x\\\\</a>\\<a href="document:D9">y', ""), ("z</a>", "capfile:9a1c"), ('<a href="capfile:1">', "")],
])
def test_a_heading_loses_no_character_beside_a_link(pieces):
    kept = "# " + markup.heading_marked(pieces)
    assert markup.heading_of(kept)[1] == " ".join("".join(w for w, _ in pieces).split())
    assert [t for t in markup.file_links(kept)] == [t for _, t in pieces if t]
    assert markup.heading_kept(kept) == kept


@pytest.mark.parametrize("words", ["- first", "1. first", "# first"])
def test_a_link_that_becomes_words_starts_no_list_or_heading(words):
    now = markup.swap_files(to("capfile:9a1c", words) + " now", {})
    assert markup.to_plain(now) == f"{words} now"
    assert not markup.LIST_LINE.match(now) and not markup.heading_of(now)
    assert markup.swap_files(f"- a {to('capfile:9a1c', 'b')}", {}) == "- a b"


def test_with_its_only_file_taken_off_nothing_keeps_the_windows_key(sample_root):
    conn, data_root, _ = sample_root
    text = f"# On {to('capfile:9a1c', 'the bay')}\nSee {to('capfile:9a1c', 'the layout')} first\n- \\*\\*task, Check {to('capfile:9a1c', 'it')} over"
    for task, types in ((RIGGING, {"note"}), (None, {"note"}), (RIGGING, {"update"}), (None, {"new_task"})):
        save(sample_root, CaptureDraft(content=text, formatted=True, task=task, types=types, new_task=NewTaskFields(title="Bay")))
    assert not [x for x in conn.iterdump() if "capfile:" in x]
    assert not [p for p in data_root.rglob("*.md") if "capfile:" in p.read_text(encoding="utf-8")]
    assert "the layout first" in Model(conn).pages[RIGGING]


def _card(data_root, doc: str) -> str:
    return (data_root / "Documents" / doc / "card.md").read_text(encoding="utf-8")


def test_a_task_or_a_capture_discarded_takes_its_notes_off_the_files_card(sample_root, tmp_path):
    conn, data_root, fs = sample_root
    m, cid, doc = linked_note(sample_root, tmp_path, "The study came")
    save(sample_root, CaptureDraft(content="Pump base", task=RIGGING, types={"new_task"}, new_task=NewTaskFields(title="Check the pump base")))
    leaf = max(Model(conn).tasks)
    save(sample_root, CaptureDraft(content=f"{to(f'document:{doc}', 'the study')} says 80 t", formatted=True, task=leaf))
    assert "says 80 t" in _card(data_root, doc)
    edits.discard_task(conn, data_root, fs, SETTINGS, leaf, "", AT + timedelta(hours=1))
    assert "says 80 t" not in _card(data_root, doc)
    edits.bring_back_task(conn, data_root, fs, SETTINGS, leaf, AT + timedelta(hours=2))
    assert "says 80 t" in _card(data_root, doc)
    _, held = save(sample_root, CaptureDraft(content=f"{to(f'document:{doc}', 'the study')} in a capture", formatted=True, task=INSTALLATION,
                                             summary="Kept as a capture"))
    assert "in a capture" in _card(data_root, doc)
    edits.discard_capture(conn, data_root, fs, held, "", AT + timedelta(hours=3))
    assert "in a capture" not in _card(data_root, doc)
    edits.bring_back_capture(conn, data_root, fs, held, AT + timedelta(hours=4))
    assert "in a capture" in _card(data_root, doc)


@pytest.mark.parametrize("line", ["\\*\\*task, Check {} over", "@Tom Becker to check {} over", "\\*\\*task, Check {}"])
@pytest.mark.parametrize("meeting", [False, True])
def test_a_bullet_that_becomes_a_task_keeps_its_link_on_the_tasks_page(sample_root, tmp_path, line, meeting):
    conn, _, _ = sample_root
    _, _, doc = linked_note(sample_root, tmp_path, "The study came")
    before = set(Model(conn).tasks)
    study = to(f"document:{doc}", "the study")
    m, _ = save(sample_root, CaptureDraft(content=f"- {line.format(study)}\n  - 80 t at bay 4\n- other", formatted=True, task=RIGGING,
                                          meeting=meeting, meeting_name="Lift review" if meeting else ""))
    made = next(t for t in set(m.tasks) - before if "study" in m.tasks[t].title)
    assert "<a" not in m.tasks[made].title
    (note,) = [n for g in file_notes.notes_about(m, doc) for n in g.notes if n.task == made]
    assert "80 t at bay 4" in " ".join(note.lines) and "**" not in note.words and "other" not in " ".join(note.lines)
    assert study in m.pages[made]


def test_a_line_that_sets_a_field_keeps_its_link(sample_root, tmp_path):
    conn, _, _ = sample_root
    _, _, doc = linked_note(sample_root, tmp_path, "The study came")
    study = to(f"document:{doc}", "the study")
    m, _ = save(sample_root, CaptureDraft(content=f"Loads as in {study} \\*\\*label, Rigging", formatted=True, task=RIGGING))
    assert f"Loads as in {study}" in m.pages[RIGGING]


def test_a_tile_made_on_a_page_starts_its_tasks_notes_with_its_link(sample_root, tmp_path):
    conn, data_root, fs = sample_root
    _, _, doc = linked_note(sample_root, tmp_path, "The study came")
    study = to(f"document:{doc}", "the study")
    out = edits.make_tiles(conn, data_root, fs, SETTINGS, RIGGING, [("Check the study", None, None, f"Check {study}"), ("Crane", None)], AT)
    m = Model(conn)
    linked, plain = out.undo
    assert m.tasks[linked].title == "Check the study" and f"Check {study}" in m.pages[linked] and not m.pages.get(plain)
    assert out.model.pages[linked] == m.pages[linked] and "Check the study" in _card(data_root, doc)
    page = m.pages[RIGGING] + "\n" + notes_page.task_line("Check the study", linked)
    edits.save_page(conn, data_root, fs, RIGGING, page, AT)
    edits.unmake_tiles(conn, data_root, fs, SETTINGS, RIGGING, [linked], AT)
    assert Model(conn).pages[RIGGING].endswith(f"- Check {study}")


def test_relinked_words_are_found_whatever_was_written_round_them():
    line = f"@Tom Becker to check {to('document:D1', 'Bay *4* [x]')} and {to('document:D2', 'the hire rate')}"
    line = line.replace("*4*", "\\*4\\*")
    got = markup.relink("- Check Bay \\*4\\* [x] and the hire rate", line)
    assert got == f"- Check {to('document:D1', markup.escape_inline('Bay *4* [x]'))} and {to('document:D2', 'the hire rate')}"
    assert markup.relink("Order it", line).count("<a ") == 2  # words gone: the line, and after it
