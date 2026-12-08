"""A tile's fields (release 5.248, the design workspace's ``docs/mods/notes-tasks-plan.md``, release B: decisions 1088 to
1091), without Qt: a tile to make's fields written on its item line and read back, ⋯'s words, what a tile's making sets,
a made tile's fields from its task, and Task details' words. ``test_tile_fields_ui.py`` has the bubbles. Every name here
is made up."""
from __future__ import annotations

from datetime import datetime

from docrepo import edits, notes_page
from docrepo.model import TODAY, Model
from docrepo.save import CaptureDraft, save_capture
from docrepo.tile_fields import Fields, Pick, details, field_people, line_fields, line_words, made, made_people, making, pick_words, read_more, split
from notes_example import SETTINGS

AT = datetime(2026, 12, 7, 10, 0)  # a Monday
TODAY_ = AT.date()
PEOPLE = [("Me", "P001"), ("Priya Shah", "P002"), ("Tom Becker", "P003"), ("Mike Ortiz", "P004"), ("Tyler Nguyen", "P005")]
NAMES = dict((pid, n) for n, pid in PEOPLE)
TASKS = [("Rigging plan", "T000012"), ("Business team meeting", "T000010")]
FULL = Fields((("P003", "Tom Becker"),), "2026-12-11",
              (Pick("lead", "Mike Ortiz", "P004"), Pick("today"), Pick("urgent"), Pick("label", "rigging"), Pick("agenda", "Rigging plan", "T000012"),
               Pick("agenda", "Priya Shah", "P002"), Pick("key date", "2026-12-14 to 2026-12-18 Crane lift"), Pick("start", "2026-12-08")))


# ---- the item line ----
def test_a_tile_to_make_s_fields_are_its_line_s_people_and_operators():
    words = line_words("Book the crane", FULL)
    assert words == ("@[Tom Becker](P003) Book the crane \\*\\*due, 2026-12-11. \\*\\*lead, @Mike Ortiz. \\*\\*today \\*\\*urgent, yes. "
                     "\\*\\*label, rigging. \\*\\*agenda, #T000012. \\*\\*agenda, @Priya Shah. "
                     "\\*\\*key date, 2026-12-14 to 2026-12-18 Crane lift. \\*\\*start, 2026-12-08.")
    assert line_words("Book the crane", Fields()) == "Book the crane"  # no fields: the name alone
    back = split(words, today=TODAY_, person=lambda n: {"Priya Shah": "P002", "Mike Ortiz": "P004"}.get(n))
    assert back.name == "Book the crane" and words[back.start:back.end] == "Book the crane"
    assert back.fields.who == FULL.who and back.fields.due == FULL.due
    assert back.fields.lead == Pick("lead", "Mike Ortiz", "P004")
    assert Pick("agenda", "", "T000012") in back.fields.more  # a task agenda by its ID; its title is the model's
    assert Pick("agenda", "Priya Shah", "P002") in back.fields.more
    assert {p.kind for p in back.fields.more} == {"lead", "today", "urgent", "label", "agenda", "key date", "start"}
    # The lead is an operator of its own, found by name, so the capture window gives it a card; one not found is kept by
    # name, for the making to find.
    unfound = split(words, today=TODAY_).fields.lead
    assert unfound == Pick("lead", "Mike Ortiz", "") and making(Fields(more=(unfound,)), TODAY_).lead_name == "Mike Ortiz"
    # As plain words, as the capture window's items read them.
    plain = line_words("Book the crane", FULL, escaped=False)
    assert plain.startswith("@[Tom Becker](P003) Book the crane **due, 2026-12-11. **lead, @Mike Ortiz. **today")
    s = line_fields("**task, " + plain)
    assert s is not None and s.name == "Book the crane" and ("**task, " + plain)[s.start:s.end] == "Book the crane"
    assert line_fields("Book the crane") is None


def test_a_name_with_markup_or_odd_words_after_it_stays_the_name():
    marked = line_words("Ring **Tom**", Fields(due="2026-12-11"))
    assert split(marked).name == "Ring **Tom**" and split(marked).fields.due == "2026-12-11"
    for words in ("Book the crane \\*\\*due, someday.", "Book the crane \\*\\*today later", "Book the crane \\*\\*urgent, maybe.",
                  "Book the crane \\*\\*colour, red."):
        s = split(words, today=TODAY_)
        assert s.name == words and not s.fields, words  # what isn't fields as written stays in the name
    assert split("@[Tom Becker](P003) ").name == "@[Tom Becker](P003)"  # no name left: the words as they were
    # An older line's Due in words is read with a day to read it from.
    assert split("Book the crane \\*\\*due, fri.", today=TODAY_).fields.due == "2026-12-11"
    assert split("Book the crane \\*\\*due, fri.").name == "Book the crane \\*\\*due, fri."


def test_fields_kept_on_the_block_come_back_as_they_were():
    assert Fields.loads(FULL.dumps()) == FULL
    for bad in ("", "nonsense", "[1, 2]", '{"who": 3}', '{"due": "friday"}'):
        assert Fields.loads(bad).due == "" and not Fields.loads(bad).who
    assert not Fields() and Fields(due="2026-12-11")
    f = Fields().with_pick(Pick("lead", "Tom Becker", "P003")).with_pick(Pick("lead", "Mike Ortiz", "P004"))
    assert f.of("lead") == [Pick("lead", "Mike Ortiz", "P004")]  # one lead: a new pick replaces it
    f = f.with_pick(Pick("label", "rigging")).with_pick(Pick("label", "rigging")).with_today(True)
    assert f.of("label") == [Pick("label", "rigging")] and f.today
    assert not f.with_today(False).today and not f.without(Pick("label", "rigging")).of("label")


# ---- ⋯'s words ----
def read(words: str):
    return read_more(words, TODAY_, people=PEOPLE, person_name=NAMES.get, me="P001", tasks=TASKS, labels=["Line 1", "Safety"])


def test_more_s_words_read_as_picks():
    assert read("today") == (Pick("today"), "Today")
    assert read("Urgent") == (Pick("urgent"), "Urgent")
    assert read("lead, tom") == (Pick("lead", "Tom Becker", "P003"), "Lead: Tom Becker")
    assert read("agenda, Priya Shah")[0] == Pick("agenda", "Priya Shah", "P002")
    assert read("agenda, #Rigging plan")[0] == Pick("agenda", "Rigging plan", "T000012")
    assert read("agenda, today")[0] == Pick("today")
    assert read("label, safety") == (Pick("label", "Safety"), "Label: Safety")
    assert read("label, cranes") == (Pick("label", "cranes"), "Label: cranes (new)")
    assert read("start, 2026-12-14")[0] == Pick("start", "2026-12-14")
    kd, said = read("key date, 15 Dec crane lift")
    assert kd is not None and kd.kind == "key date" and kd.words.startswith("2026-12-15") and "Tue 15 Dec" in said
    assert read("") == (None, "")
    assert read("colour, red")[0] is None and read("colour, red")[1].startswith("Type a kind first")
    assert read("lead")[0] is None and read("lead")[1] == "Then a comma and the lead"
    assert read("lead, Zed Nobody") == (None, "Not on the people list: Zed Nobody")
    assert read("agenda, me") == (None, "Your own agenda is Today: pick today")
    assert read("start, someday")[0] is None


def test_pills_and_task_details_say_the_fields_shortly():
    assert pick_words(Pick("start", "2026-12-14"), TODAY_) == "Start: Mon 14 Dec"
    assert pick_words(Pick("agenda", "", "T000012"), TODAY_, title={"T000012": "Rigging plan"}.get) == "Agenda: Rigging plan"
    assert pick_words(Pick("key date", "2026-12-15 Crane lift"), TODAY_) == "Key date: Tue 15 Dec Crane lift"
    assert details(["Tom Becker"], "2026-12-11", TODAY_) == ("Tom · Fri 11 Dec", False)
    assert details(["Tom Becker", "Priya Shah", "Tom Becker"], "", TODAY_) == ("Tom, Priya", False)
    assert details([], "2026-12-04", TODAY_) == ("Fri 4 Dec", True)  # overdue
    assert details([], "2026-12-04", TODAY_, closed=True) == ("Fri 4 Dec", False)
    assert details([], "", TODAY_) == ("", False)
    assert field_people(FULL) == ["Mike Ortiz", "Tom Becker"]  # the lead first


# ---- making ----
def test_making_sets_what_the_fields_say():
    m = making(FULL, TODAY_)
    assert m.values == {"assignees": ["P003"], "leads": ["P004"], "due": "2026-12-11", "start": "2026-12-08", "urgent": True,
                        "labels": ["rigging"]}
    assert m.agendas == [TODAY, "T000012", "P002"] and m.agenda_names == []
    assert [(k.start, k.end, k.description) for k in m.key_dates] == [("2026-12-14", "2026-12-18", "Crane lift")]
    assert making(Fields((("P003", "Tom Becker"),), "", (Pick("agenda", "Priya Shah"),)), TODAY_).agenda_names == ["Priya Shah"]


def test_a_page_s_tile_is_made_with_its_fields_and_undo_takes_its_today_off(sample_root):
    conn, root, fs = sample_root
    # The lead and the person agenda by name only, as a line read back without the people list gives them: found here.
    fields = Fields((("P003", "Tom Becker"),), "2026-12-11", (Pick("lead", "Mike Ortiz"), Pick("today"), Pick("label", "cranes"),
                                                              Pick("agenda", "Priya Shah"), Pick("key date", "2026-12-15 Crane lift"),
                                                              Pick("urgent")))
    out = edits.make_tiles(conn, root, fs, SETTINGS, "T000008", [("Book the crane", None, fields), ("Ring the vendor", 0)], AT)
    a, b = out.undo
    m = Model(conn)
    t = m.tasks[a]
    assert (t.assignees, t.leads, t.due, t.urgent) == (["P003"], ["P004"], "2026-12-11", True)
    assert "cranes" in t.labels  # a new label, made
    assert {x.target for x in m.agendas_on(a)} == {TODAY, "P002"}
    assert [(k.start, k.description) for k in m.key_dates_of(a)] == [("2026-12-15", "Crane lift")]
    assert m.parents_of(b) == [a] and not m.agendas_on(b)  # a tile with no fields: as before
    assert out.model is not None and {x.target for x in out.model.agendas_on(a)} == {TODAY, "P002"}
    page = notes_page.get(conn, "T000008") + f"\n{notes_page.task_line('Book the crane', a)}\n{notes_page.task_line('Ring the vendor', b, 2)}"
    edits.save_page(conn, root, fs, "T000008", page, AT)
    back = edits.unmake_tiles(conn, root, fs, SETTINGS, "T000008", out.undo, AT)
    m = Model(conn)
    assert m.tasks[a].discarded and m.tasks[b].discarded and back.message.startswith("Undone: the 2 tasks")
    assert not m.agendas_on(a)  # its Today and its agenda taken off with it


def test_a_capture_s_tile_is_made_at_save_with_its_fields(sample_root):
    """The capture window's Save reads a tile's line as it reads any item (decision 1083)."""
    conn, root, fs = sample_root
    fields = Fields((("P003", "Tom Becker"),), "2026-12-11", (Pick("today"), Pick("agenda", "", "T000012"), Pick("start", "2026-12-08"),
                                                              Pick("lead", "Mike Ortiz", "P004")))
    content = "Notes first\n" + notes_page.tile_line(line_words("Book the crane", fields))
    r = save_capture(conn, root, fs, SETTINGS, CaptureDraft(content=content, formatted=True, task="T000008"), AT)
    m = Model(conn)
    made_ = [m.captures[c].created_task for c in r.items if m.captures[c].created_task]
    assert len(made_) == 1
    t = m.tasks[made_[0]]
    assert (t.title, t.assignees, t.leads, t.due, t.start) == ("Book the crane", ["P003"], ["P004"], "2026-12-11", "2026-12-08")
    assert {x.target for x in m.agendas_on(t.id)} == {TODAY, "T000012"}


# ---- a made tile's fields ----
def test_a_made_tile_s_fields_are_its_task_s(sample_root):
    conn, root, fs = sample_root
    out = edits.make_tiles(conn, root, fs, SETTINGS, "T000008", [("Book the crane", None, FULL)], AT)
    (a,) = out.undo
    m = Model(conn)
    f = made(m, a)
    assert f.who == (("P003", "Tom Becker"),) and f.due == "2026-12-11"
    assert f.lead == Pick("lead", "Mike Ortiz", "P004") and f.today
    assert Pick("agenda", "Rigging plan", "T000012") in f.more and Pick("agenda", "Priya Shah", "P002") in f.more
    assert Pick("urgent") in f.more and Pick("label", "rigging") in f.more and Pick("start", "2026-12-08") in f.more
    assert made(m, "T999999") == Fields()
    assert made_people(m, a) == (["Mike Ortiz", "Tom Becker"], "2026-12-11", False)
    assert made_people(m, "T999999") == ([], "", False)


def test_a_making_with_fields_doesn_t_read_docs_db_again(sample_root):
    """T8 kept (decision 1100's speed): the Model handed back has the new tasks' agenda items and key dates, read alone."""
    conn, root, fs = sample_root
    before = Model(conn)
    fields = Fields((("P003", "Tom Becker"),), "2026-12-11", (Pick("today"), Pick("label", "Safety"), Pick("agenda", "", "T000012"),
                                                              Pick("key date", "2026-12-15 Crane lift")))
    out = edits.make_tiles(conn, root, fs, SETTINGS, "T000008", [("Book the crane", None, fields)], AT, before)
    (a,) = out.undo
    m, after = Model(conn), out.model
    assert after is not None and {x.target for x in after.agendas_on(a)} == {x.target for x in m.agendas_on(a)} == {TODAY, "T000012"}
    assert [k.description for k in after.key_dates_of(a)] == [k.description for k in m.key_dates_of(a)] == ["Crane lift"]
    assert after.tasks[a].labels == m.tasks[a].labels and "Safety" in m.tasks[a].labels
    assert any(e.to_value == "Today" for e in after.status_log_of(a))  # its history has its Today
    assert not before.agendas_on(a) and a not in before.key_dates  # the one passed in is left as it was
