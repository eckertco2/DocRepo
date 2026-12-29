"""The arithmetic of a glossary's table (release 5.321, the design workspace's ``docs/mods/email-notes-2026-12-28-plan.md``,
decisions 1584 and 1585): words measured, text wrapped between them and never inside one, the columns' widths, a table of
two thousand rows laid out quickly, and a row's names and values. Offscreen; the sheets are made up."""
from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import time  # noqa: E402

import pytest  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from docrepo import glossaries  # noqa: E402
from docrepo.glossaries import Glossary  # noqa: E402
from docrepo.ui import glossary_table  # noqa: E402
from docrepo.ui.glossary_table import KEPT_LETTERS, GlossaryTable, Words, fit, longest, wrap  # noqa: E402


class Ten:
    """Every letter ten wide."""

    space = 10.0

    def width(self, word: str) -> float:
        return 10.0 * len(word)

    def cut(self, word: str, width: float) -> int:
        return max(1, int(width // 10))

    def line(self, words) -> float:
        return self.width(" ".join(words))


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


def glossary(columns, tag=None) -> Glossary:
    return Glossary(1, "Made up", tuple(columns), tag, "", "2026-12-28", 0)


def test_text_wraps_between_words_and_never_at_a_hyphen():
    assert wrap("Reactor feed pump P-204A", Ten(), 120) == ["Reactor feed", "pump P-204A"]
    assert wrap("pump P-204A", Ten(), 90) == ["pump", "P-204A"]
    assert wrap("one\n\ntwo\n", Ten(), 90) == ["one", "", "two"] and wrap("", Ten(), 90) == [""]


def test_a_word_wider_than_its_column_is_cut_only_when_it_must_be():
    assert wrap("see abcdefghijkl now", Ten(), 50) == ["see", "abcde", "fghij", "kl", "now"]
    assert wrap("ab", Ten(), 1) == ["a", "b"]  # never stuck


def test_a_long_word_is_cut_where_a_letter_more_wouldnt_fit(qapp):
    words = Words(QApplication.font())
    word = "https://plant.example.com/" + "Wimllx/_-9" * 30
    at, width = 0, 320.0
    for piece in wrap(word, words, width):
        assert word.startswith(piece, at) and words.width(piece) <= width
        at += len(piece)
        assert at == len(word) or words.width(word[at - len(piece):at + 1]) > width
    assert at == len(word)
    assert all(len(w) <= KEPT_LETTERS for w in words._seen)  # no long piece kept


def test_the_widths_kept_have_an_end(qapp, monkeypatch):
    monkeypatch.setattr(glossary_table, "KEPT_WORDS", 3)
    words = Words(QApplication.font())
    assert [words.width(f"P-{n}") for n in range(9)] == [words.width(f"P-{n}") for n in range(9)] and len(words._seen) == 3


def test_two_thousand_rows_of_long_links_are_laid_out_in_a_moment(qapp):
    rows = [[f"P-{r}", (f"https://plant.example.com/documents/{r}/" + "line-2-reactor-feed-pump-data-sheet/" * 9)[:300]] for r in range(glossaries.SHOWN)]
    t = GlossaryTable()
    t.resize(900, 600)
    began = time.perf_counter()
    t.show_rows(glossary(["Tag", "Link"], 0), rows)
    took = time.perf_counter() - began
    print(f"links laid out in {took:.2f} s")
    assert took < 3 and "".join(t.lines(5, 1)) == rows[5][1]
    t.deleteLater()


def test_the_widest_word_and_line():
    assert longest("Knock-out drum\nV-110", Ten()) == (90.0, 140.0) and longest("  ", Ten()) == (0.0, 0.0)


def test_columns_never_under_their_widest_word_and_the_room_left_is_shared():
    needs = [(60, 60), (90, 900), (500, 500), (50, 300)]
    tight = fit(needs, 100, 320, 240)
    assert tight == [60, 240, 320, 240] and sum(tight) > 100  # so the table scrolls
    wide = fit(needs, 1200, 320, 240)
    assert wide[0] == 60 and wide[3] == 300 and all(w >= min(n[0], 320) for w, n in zip(wide, needs, strict=True))
    assert sum(wide) == pytest.approx(1200)
    assert fit([(60, 60)], 1000, 320, 240) == [60]  # nothing is stretched past what it says


def test_a_rows_names_and_values_blanks_left_out():
    g = glossary(["Tag", "", "Service"], 0)
    assert glossaries.row_pairs(g, ["V-110", " x ", "  ", "extra"]) == [("Tag", "V-110"), ("Column 2", "x"), ("Column 4", "extra")]


def test_the_tag_first_only_past_eight_columns():
    nine, eight = [f"c{n}" for n in range(9)], [f"c{n}" for n in range(8)]
    assert glossaries.table_order(glossary(nine, 3)) == [3, 0, 1, 2, 4, 5, 6, 7, 8]
    assert glossaries.table_order(glossary(nine)) == list(range(9)) and glossaries.table_order(glossary(eight, 3)) == list(range(8))


def test_two_thousand_rows_of_twenty_columns_are_laid_out_in_a_moment(qapp):
    columns = [f"Column {n}" for n in range(20)]
    rows = [[f"P-{r}{c}" if c % 5 else f"A made-up description of item {r}, long enough to wrap in its column of the sheet" for c in range(20)]
            for r in range(glossaries.SHOWN)]
    t = GlossaryTable()
    t.resize(900, 600)
    began = time.perf_counter()
    t.show_rows(glossary(columns, 1), rows)
    took = time.perf_counter() - began
    print(f"laid out in {took:.2f} s")
    assert t.rows.rowCount() == glossaries.SHOWN and took < 5  # generous: a busy computer runs this too
    t.deleteLater()
