"""The vocabulary, ``Config\\vocabulary.md`` (release 5.244, stage C of meeting processing; the design workspace's
``docs/mods/meeting-processing-plan.md``, decision 1024): made when missing, a hand-edited table read well, terms added
or merged with the rest of the file kept, and the pack's joined table. Made-up terms only."""
from __future__ import annotations

import codecs
import logging

import pytest

from docrepo import vocabulary
from docrepo.vocabulary import SEED, VOCABULARY_FILE, Entry, Row, Vocabulary, VocabularyError

#: A hand-edited table, as Notepad saves one: a BOM and Windows' line endings; the columns in another order, named
#: loosely; an extra column; no outer pipes on some rows; a short row; a row with no term (line 9); an escaped pipe; a
#: value with a comma; two rows of one term; a separator written ``|:--|---|``.
HAND = [
    "# My words",
    "",
    "Terms I keep hearing wrong.",
    "",
    "Heard as | TERM |kind| Notes |  Also-Written",
    "|:--|---|",
    "| low toe;  lotto |LOTO|acronym| ask Dana |lock-out",
    "chaos drum | KO drum",
    "| nothing here |  | term | | |",
    "| zen, troll; pipe \\| bar | Zentrol |  | a, b | Zentrol 2; zentrol 2 |",
    "| lotto; low-toe | loto | | second note | |",
    "",
    "Text after.",
    "",
]


def path_of(root):
    return root / VOCABULARY_FILE


def write_hand(root, lines=HAND, bom=True, newline="\r\n") -> bytes:
    path = path_of(root)
    path.parent.mkdir(parents=True, exist_ok=True)
    data = (codecs.BOM_UTF8 if bom else b"") + newline.join(lines).encode("utf-8")
    path.write_bytes(data)
    return data


def table_rows(root) -> list[str]:
    """The table's lines as the file has them now, header first."""
    lines = path_of(root).read_bytes().decode("utf-8-sig").replace("\r\n", "\n").split("\n")
    start = next(i for i, line in enumerate(lines) if line.startswith("| Term |"))
    end = next((i for i in range(start, len(lines)) if "|" not in lines[i]), len(lines))
    return lines[start:end]


# ---- a missing file, and ensure ----
def test_a_missing_file_reads_as_empty(data_root):
    v = vocabulary.read(data_root)
    assert (v.found, v.table, v.entries, v.problems) == (False, False, [], [])


def test_ensure_writes_the_seed_once(fs, data_root):
    assert vocabulary.ensure(fs, data_root)
    assert path_of(data_root).read_text(encoding="utf-8") == SEED
    assert not vocabulary.ensure(fs, data_root)
    v = vocabulary.read(data_root)
    assert (v.found, v.table, v.entries, v.problems) == (True, True, [], [])
    assert "| Term | Kind | Also written | Heard as | First seen |" in SEED and "Data from DocRepo" not in SEED


def test_ensure_leaves_a_file_that_is_there_byte_for_byte(fs, data_root):
    data = write_hand(data_root, ["Just my own notes, no table."], newline="\n")
    assert not vocabulary.ensure(fs, data_root)
    assert path_of(data_root).read_bytes() == data
    v = vocabulary.read(data_root)
    assert (v.found, v.table, v.entries) == (True, False, [])


def test_an_unreadable_file_reads_as_empty_and_never_raises(data_root):
    path = path_of(data_root)
    path.parent.mkdir(parents=True)
    path.write_bytes(b"| Term |\n| caf\xe9 |\n")  # not UTF-8
    assert vocabulary.read(data_root) == Vocabulary()


# ---- a hand-edited table ----
def test_a_hand_edited_table_is_read_well(data_root):
    write_hand(data_root)
    v = vocabulary.read(data_root)
    assert (v.found, v.table, v.problems, v.extra_columns) == (True, True, [9], ["Notes"])
    assert [e.term for e in v.entries] == ["LOTO", "KO drum", "Zentrol"]
    loto, ko, zentrol = v.entries
    assert (loto.kind, loto.also_written, loto.first_seen) == ("acronym", ["lock-out"], "")
    assert loto.heard_as == ["low toe", "lotto", "low-toe"]  # the second row's merged in, "lotto" once
    assert loto.extra == {"Notes": "ask Dana; second note"}
    assert (ko.kind, ko.heard_as, ko.also_written, ko.extra) == ("term", ["chaos drum"], [], {"Notes": ""})
    assert zentrol.heard_as == ["zen, troll", "pipe | bar"]  # a comma stays in its value; \| read back as |
    assert zentrol.also_written == ["Zentrol 2"]  # folded duplicates dropped, the first spelling kept
    assert zentrol.extra == {"Notes": "a, b"}


def test_a_table_ends_at_the_first_line_without_a_pipe(data_root):
    write_hand(data_root, ["| Term | Kind |", "|---|---|", "| KO drum | term |", "", "| LOTO | acronym |"], newline="\n")
    assert [e.term for e in vocabulary.read(data_root).entries] == ["KO drum"]


def test_a_line_with_a_pipe_but_no_term_column_is_not_the_table(data_root):
    write_hand(data_root, ["| Day | What |", "|---|---|", "| Mon | x |", "", "| term | heard as |", "| KO drum | chaos drum |"],
               newline="\n")
    v = vocabulary.read(data_root)
    assert [(e.term, e.heard_as) for e in v.entries] == [("KO drum", ["chaos drum"])]


# ---- add ----
def test_add_a_new_term_puts_a_row_at_the_tables_end(fs, data_root):
    write_hand(data_root)
    assert vocabulary.add(fs, data_root, Entry("Ventura valve", heard_as=["ventura valve", "vent your a valve"],
                                               first_seen="T000123")) == "added"
    rows = table_rows(data_root)
    assert rows[0] == "| Term | Kind | Also written | Heard as | First seen | Notes |"
    assert rows[-1] == "| Ventura valve | term |  | vent your a valve | T000123 |  |"  # a Heard as that's its term dropped
    assert [e.term for e in vocabulary.read(data_root).entries] == ["LOTO", "KO drum", "Zentrol", "Ventura valve"]


def test_add_the_same_term_in_other_case_merges(fs, data_root):
    write_hand(data_root)
    assert vocabulary.add(fs, data_root, Entry("ko  DRUM", heard_as=["Chaos Drum", "cay oh drum"])) == "merged"
    v = vocabulary.read(data_root)
    assert [e.term for e in v.entries].count("KO drum") == 1 and len(v.entries) == 3
    assert v.entries[1].heard_as == ["chaos drum", "cay oh drum"]


def test_add_a_term_that_is_another_rows_also_written_merges_into_that_row(fs, data_root):
    write_hand(data_root)
    assert vocabulary.add(fs, data_root, Entry("Lock-Out", heard_as=["lock about", "LOTO"])) == "merged"
    loto = vocabulary.read(data_root).entries[0]
    assert loto.term == "LOTO" and loto.heard_as == ["low toe", "lotto", "low-toe", "lock about"]  # "LOTO" is its term


def test_add_the_same_entry_again_changes_nothing(fs, data_root):
    write_hand(data_root)
    entry = Entry("Ventura valve", "equipment", heard_as=["vent your a valve"])
    assert vocabulary.add(fs, data_root, entry) == "added"
    path = path_of(data_root)
    data, when = path.read_bytes(), path.stat().st_mtime_ns
    assert vocabulary.add(fs, data_root, entry) == "unchanged"
    assert vocabulary.add(fs, data_root, Entry("ventura VALVE", heard_as=["Vent your a valve"])) == "unchanged"
    assert path.read_bytes() == data and path.stat().st_mtime_ns == when


def test_add_fills_a_blank_kind_and_first_seen_and_keeps_set_ones(fs, data_root):
    write_hand(data_root)
    assert vocabulary.add(fs, data_root, Entry("KO drum", "equipment", first_seen="T000123")) == "merged"
    assert vocabulary.add(fs, data_root, Entry("LOTO", "term", first_seen="T000123")) == "merged"
    assert vocabulary.add(fs, data_root, Entry("LOTO", "procedure", first_seen="T000456")) == "unchanged"
    ko, loto = vocabulary.read(data_root).entries[1], vocabulary.read(data_root).entries[0]
    assert (ko.kind, ko.first_seen) == ("equipment", "T000123")
    assert (loto.kind, loto.first_seen) == ("acronym", "T000123")


def test_add_keeps_the_lines_around_the_table_its_extra_column_and_a_row_it_cant_read(fs, data_root):
    write_hand(data_root)
    vocabulary.add(fs, data_root, Entry("Ventura valve"))
    data = path_of(data_root).read_bytes()
    assert data.startswith(codecs.BOM_UTF8) and b"\r\n" in data and b"\n" not in data.replace(b"\r\n", b"")
    lines = data.decode("utf-8-sig").split("\r\n")
    assert lines[:4] == HAND[:4] and lines[-3:] == HAND[-3:]
    assert table_rows(data_root) == [
        "| Term | Kind | Also written | Heard as | First seen | Notes |",
        "|---|---|---|---|---|---|",
        "| LOTO | acronym | lock-out | low toe; lotto; low-toe |  | ask Dana; second note |",
        "| KO drum |  |  | chaos drum |  |  |",
        "|  | term |  | nothing here |  |  |",  # the row with no term, where it was, its cells under their columns
        "| Zentrol |  | Zentrol 2 | zen, troll; pipe \\| bar |  | a, b |",
        "| Ventura valve | term |  |  |  |  |",
    ]
    v = vocabulary.read(data_root)
    assert [e.term for e in v.entries] == ["LOTO", "KO drum", "Zentrol", "Ventura valve"] and v.problems == [9]


def test_add_to_a_file_with_no_table_puts_one_at_its_end(fs, data_root):
    write_hand(data_root, ["# Words", "", "Mine, not DocRepo's."], bom=False, newline="\n")
    assert vocabulary.add(fs, data_root, Entry("LOTO", "acronym", heard_as=["low toe"])) == "added"
    assert path_of(data_root).read_text(encoding="utf-8") == (
        "# Words\n\nMine, not DocRepo's.\n\n| Term | Kind | Also written | Heard as | First seen |\n|---|---|---|---|---|\n"
        "| LOTO | acronym |  | low toe |  |\n")


def test_add_to_a_missing_file_seeds_it_first(fs, data_root):
    assert vocabulary.add(fs, data_root, Entry("LOTO", "acronym", heard_as=["low toe"])) == "added"
    assert path_of(data_root).read_text(encoding="utf-8") == SEED + "| LOTO | acronym |  | low toe |  |\n"


def test_add_refuses_a_file_it_cant_read_and_a_blank_term(fs, data_root):
    with pytest.raises(ValueError, match="needs a term"):
        vocabulary.add(fs, data_root, Entry("  "))
    assert not path_of(data_root).exists()
    path_of(data_root).parent.mkdir(parents=True)
    path_of(data_root).write_bytes(b"| Term |\n| caf\xe9 |\n")
    with pytest.raises(VocabularyError, match="can't be read"):
        vocabulary.add(fs, data_root, Entry("LOTO"))
    assert path_of(data_root).read_bytes() == b"| Term |\n| caf\xe9 |\n"


# ---- the pack's table ----
def test_join_people_then_tags_then_the_file(data_root):
    write_hand(data_root, ["| Term | Kind | Also written | Heard as |", "|---|---|---|---|",
                           "| p204a | tag | P 204 A | pea two oh four |", "| LOTO | acronym | | low toe |",
                           "| Thomas | person | | Tomas |"], newline="\n")
    people = [Row("Tom Becker", "person", ["Tom", "Thomas"], [], "Planner", ["People"])]
    tags = [Row("P-204A", "tag", ["P204A"], [], "Cooling water pump", ["tag list"])]
    joined = vocabulary.join(people + tags, vocabulary.read(data_root))
    assert [(r.term, r.sources) for r in joined] == [("Tom Becker", ["People", "vocabulary file"]),
                                                     ("P-204A", ["tag list", "vocabulary file"]),
                                                     ("LOTO", ["vocabulary file"])]
    assert joined[0].heard_as == ["Tomas"] and joined[0].also_written == ["Tom", "Thomas"]
    assert joined[1].also_written == ["P204A", "P 204 A"] and joined[1].heard_as == ["pea two oh four"]
    assert (joined[2].kind, joined[2].heard_as, joined[2].what) == ("acronym", ["low toe"], "")
    assert people[0].sources == ["People"] and tags[0].also_written == ["P204A"]  # the rows given aren't changed


def test_join_keeps_a_person_and_a_tag_of_one_term_apart():
    rows = [Row("Dana", "person", ["D"], [], "", ["People"]), Row("Dana", "tag", ["DANA"], [], "", ["tag list"])]
    joined = vocabulary.join(rows, [Entry("dana", heard_as=["Donna"])])
    assert [(r.kind, r.heard_as, r.sources) for r in joined] == [("person", ["Donna"], ["People", "vocabulary file"]),
                                                                 ("tag", [], ["tag list"])]


# ---- the log ----
def test_the_log_says_counts_never_a_term(fs, data_root, caplog):
    write_hand(data_root)
    with caplog.at_level(logging.DEBUG, logger="docrepo.vocabulary"):
        vocabulary.read(data_root)
        vocabulary.add(fs, data_root, Entry("Ventura valve", heard_as=["vent your a valve"]))
        vocabulary.add(fs, data_root, Entry("LOTO", heard_as=["lock toe"]))
    logged = "\n".join(r.getMessage() for r in caplog.records)
    assert "3 rows read, 1 can't be read" in logged and "a term added" in logged and "a term merged" in logged
    for word in ("LOTO", "Ventura", "vent your", "KO drum", "Zentrol", "lock toe", "Dana"):
        assert word.casefold() not in logged.casefold(), word
