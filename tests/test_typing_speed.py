"""Typing in the capture window and the notes (release 5.307, decision 1489): the page's side of the "Save adds this…"
sentence is read once per page, the heading list reads only the page's headings, and the date fields are left alone while
their groups are hidden. Each is proved to give what the plain functions give. Made-up data."""
from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import random  # noqa: E402
from datetime import date, datetime  # noqa: E402

import pytest  # noqa: E402
from capture_kit import make_home  # noqa: E402
from PySide6.QtGui import QTextCursor  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from docrepo import capacity, db, notes_page, prompts, topics  # noqa: E402
from docrepo.config import Settings  # noqa: E402
from docrepo.notes_page import Landing, heading_line, read_line  # noqa: E402
from docrepo.sample import load_sample  # noqa: E402
from docrepo.markup import esc  # noqa: E402
from docrepo.ui.capture_window import CaptureWindow, and_list  # noqa: E402
from docrepo.ui.context import AppContext  # noqa: E402
from docrepo.ui.notes_edit import NotesEdit  # noqa: E402

NOW = datetime(2026, 10, 8, 14, 10)


# ---- the plain functions, as they were before the page's side was kept (the reference) ----
def old_add_block(page, new, day, day_headings):
    raw = page.split("\n") if page else []
    if not day_headings:
        return "\n".join(notes_page._trim_end(raw) + new)
    lines = [read_line(x) for x in raw]
    days = [(i, d) for i, x in enumerate(lines) if x.kind == "heading" and (d := notes_page.day_of(x.text))]
    same = next((i for i, d in days if d == day), None)
    if same is not None:
        end = next((i for i, _ in days if i > same), len(raw))
        while end > same + 1 and not raw[end - 1].strip():
            end -= 1
        return "\n".join(raw[:end] + new + raw[end:])
    later = next((i for i, d in days if d > day), None)
    head = [heading_line(notes_page.day_title(day), 1)]
    if later is None:
        return "\n".join(notes_page._trim_end(raw) + head + new)
    return "\n".join(raw[:later] + head + new + raw[later:])


def old_place_note_where(page, note, day):
    loose, sections = [], []
    for x in note:
        line = read_line(x)
        if line.kind == "heading":
            sections.append((line.level, line.text, []))
        elif sections:
            sections[-1][2].append(x)
        else:
            loose.append(x)

    def trimmed(lines):
        lines = notes_page._trim_end(lines)
        while lines and not lines[0].strip():
            lines = lines[1:]
        return lines

    out, under, landed = page, [], []
    loose = trimmed(loose)
    if loose:
        out = old_add_block(out, loose, day, True)
        under.append(notes_page.day_title(day))
    for level, words, lines in sections:
        lines = trimmed(lines)
        raw = out.split("\n") if out else []
        read = [read_line(x) for x in raw]
        heads = [i for i, x in enumerate(read) if x.kind == "heading"]
        last = heads[-1] if heads else None
        if last is not None and notes_page._same_words(read[last].text, words):
            end = len(raw)
            while end > last + 1 and not raw[end - 1].strip():
                end -= 1
            out = "\n".join(raw[:end] + lines + raw[end:])
            under.append(read[last].text)
            landed.append(Landing(read[last].text, "under"))
            continue
        higher = any(notes_page._same_words(read[i].text, words) for i in heads)
        out = "\n".join(notes_page._trim_end(raw) + [heading_line(words, level)] + lines)
        under.append(words)
        landed.append(Landing(words, "end", higher))
    return out, list(dict.fromkeys(under)), landed


def a_page(n: int, seed: int, last_heading: str = "Delivery") -> str:
    rnd = random.Random(seed)  # noqa: S311 - a made-up page, not a secret
    out = []
    for i in range(n):
        r = rnd.random()
        if r < 0.05:
            out.append(heading_line(notes_page.day_title(date(2026, 9, 1 + rnd.randrange(28))), 1))
        elif r < 0.12:
            out.append(heading_line(rnd.choice(["Vendor", "Quotes", "Lead time", "Vendor"]), rnd.choice([1, 2, 3])))
        elif r < 0.15:
            out.append("")
        else:
            out.append(f"Line {i}: the pump trial goes on")
    return "\n".join(out + [heading_line(last_heading, 1), "Last words."])


NOTES = [
    ["Just a line", "and another"],
    ["# Delivery", "By 1 Dec."],
    ["# Vendor", "Quote one", "## Lead time", "10 weeks", "# Delivery", "More"],
    ["Loose first", "# Quotes", "text", "# Brand new"],
    ["# vendor  ", "x"],
    [""],
]


@pytest.mark.parametrize("page", ["", "One line", a_page(40, 1), a_page(400, 2), a_page(400, 3, "Vendor"),
                                  "# Wed 7 Oct 2026\nA\n# Thu 8 Oct 2026\nB\n# Fri 9 Oct 2026\nC"])
@pytest.mark.parametrize("day", [date(2026, 10, 8), date(2026, 9, 15), date(2026, 12, 1)])
def test_placing_a_note_gives_what_the_plain_functions_give(page, day):
    for note in NOTES:
        assert notes_page.place_note_where(page, note, day) == old_place_note_where(page, note, day)
        assert notes_page.add_block(page, note, day, True) == old_add_block(page, note, day, True)
        assert notes_page.add_block(page, note, day, False) == old_add_block(page, note, day, False)
        assert notes_page.place_note_where(page, note, day) == old_place_note_where(page, note, day)  # a second ask: from the keep


# ---- the capture window ----
@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def ctx(qapp, data_root, fs):
    conn = db.connect(fs, data_root)
    load_sample(conn)
    settings = Settings(me="P001")
    capacity.rebuild_all(conn, NOW.date(), settings)
    prompts.write_defaults(fs, data_root)
    context = AppContext(conn, data_root, fs, settings, notify=lambda t, m: None, now=lambda: NOW)
    yield context
    conn.close()


@pytest.fixture
def window(ctx):
    w = CaptureWindow(ctx)
    w.show_capture()
    yield w
    QApplication.processEvents()
    w.hide()
    w.deleteLater()


def old_lands(window, name: str) -> str:
    """``_lands_where`` with the plain placing functions."""
    from docrepo import items
    content, formatted = window.content.value()
    typed = items.store(content.strip(), window.names(), formatted)
    lines = notes_page.note_markup(typed, formatted, own=window.task)
    page = window.ctx.model().pages.get(window.task, "")
    _, _, landed = old_place_note_where(page, lines, window.ctx.now().date())
    if not landed:
        return f"on {name}."  # under today's heading: not said (release 5.337)
    last = [x for x in landed if x.how == "under"]
    if last and len(last) == len(landed):
        return f"on {name}, under {and_list([f'<b>{esc(x.words)}</b>' for x in last])}, the last heading there"
    higher = [x for x in landed if x.how == "end" and x.higher_up]
    aside = (f" ({and_list([f'a <b>{esc(x.words)}</b> heading' for x in higher])} {'is' if len(higher) == 1 else 'are'} higher up)"
             if higher else "")
    return f"on {name}, at the end of its notes{aside}"


def check_sentence(window) -> str:
    t = window.ctx.model().tasks[window.task]
    want = "Save puts the notes " + old_lands(window, f"<b>{esc(t.title)}</b>")
    got = window.does.text()
    assert want in got, (want, got)
    return got


def type_keys(window, text: str, each=None) -> None:
    window.content.setFocus()
    cur = window.content.textCursor()
    cur.movePosition(QTextCursor.MoveOperation.End)
    window.content.setTextCursor(cur)
    for ch in text:
        QTest.keyClick(window.content, ch)
        if each:
            each()


def test_the_sentence_at_every_key_is_the_plain_functions_sentence(window, ctx):
    page = a_page(400, 5, "Delivery")
    notes_page.put(ctx.conn, "T000008", page, NOW)
    window.set_task("T000008")
    window.content.setPlainText("\n".join(f"Pump line {i}" for i in range(30)))
    sentences = []
    type_keys(window, " and the crew", lambda: sentences.append(check_sentence(window)))
    # a heading typed on the page's last heading goes under it; one that's higher up goes at the end; the sentence says so
    assert not any("the last heading there" in s for s in sentences)  # the first note is loose lines
    for words, said in (("Delivery", "the last heading there"), ("Vendor", "higher up"), ("Brand new", "at the end")):
        window.content.set_value(f"# {words}\nfirst line", True)
        assert said in check_sentence(window)
        type_keys(window, " and some more", lambda: check_sentence(window))


def test_the_sentence_follows_a_change_of_task_type_place_and_page(window, ctx):
    notes_page.put(ctx.conn, "T000008", a_page(400, 6, "Delivery"), NOW)
    window.set_task("T000008")
    window.content.set_value("# Delivery\nfirst", True)
    type_keys(window, " more", lambda: check_sentence(window))
    other = next(t for t in ctx.model().tasks if t != "T000008")
    notes_page.put(ctx.conn, other, "# Vendor\nOne line", NOW)
    window.set_task(other)  # the task changes mid-way
    type_keys(window, " again", lambda: check_sentence(window))
    window.set_task("T000008")
    window.content.set_value("# Vendor\nx", True)  # the place changes
    type_keys(window, "yz", lambda: check_sentence(window))
    window.update_line.setText("Started")  # the type changes: it's no longer the notes alone
    type_keys(window, "q", lambda: QApplication.processEvents())
    assert "last heading" not in window.does.text() and "the update and the notes" in window.does.text()
    window.update_line.clear()
    notes_page.put(ctx.conn, "T000008", a_page(400, 7, "Vendor"), NOW)  # the page itself changes under the window
    type_keys(window, "w", lambda: check_sentence(window))
    window.content.set_value("# Vendor\nx", True)
    check_sentence(window)


def test_a_key_does_not_read_the_page_again(window, ctx):
    notes_page.put(ctx.conn, "T000008", a_page(400, 8, "Delivery"), NOW)
    window.set_task("T000008")
    window.content.setPlainText("Plain words")
    type_keys(window, "a")  # the first key reads the page once
    parsed, read = notes_page._parsed.cache_info(), notes_page._read_cached.cache_info()
    type_keys(window, "bcdefghij")
    assert notes_page._parsed.cache_info().misses == parsed.misses
    assert notes_page._read_cached.cache_info().misses == read.misses
    window.content.set_value("# Delivery\nx", True)  # a note with a heading changes the page it places, not the page it reads
    type_keys(window, "a")
    read = notes_page._read_cached.cache_info()
    type_keys(window, "bcdef")
    assert notes_page._read_cached.cache_info().misses - read.misses <= 5  # each key's one new line of the note, at most


# ---- the heading list ----
def edit_with(page: str) -> NotesEdit:
    notes = NotesEdit()
    notes.set_page(page)
    return notes


HEADED = [
    "",
    "Only text\nand more",
    "# One\n## Two\n### Three\ntext\n# One\n## Two",
    "# Tue 10 Nov 2026\n# Vendor\n## Quotes\n" + notes_page.caption_line("Tue 10 Nov 2026 · 9:00 am · Note", "C000101")
    + "\ntext\n# Thu 12 Nov 2026\n# Vendor\n## Lead time\n- item\n  - nested\n1. first\n|a|b|\n|-|-|\n|c|d|\n# Delivery\nBy 1 Dec.",
    notes_page.write([notes_page.Line("lead", "Fill media order", ref="T000008")]) + "\n# After\ntext\n"
    + notes_page.file_line("File: Spec.docx", "D000012") + "\n" + notes_page.task_line("A made task", "T000008"),
    a_page(400, 9),
]


@pytest.mark.parametrize("page", HEADED)
def test_the_heading_list_reads_the_same_headings_from_the_heading_blocks_alone(qapp, page):
    notes = edit_with(page)
    assert topics.sections(notes.headings_markup()) == topics.sections(notes.page())
    assert topics.sections(notes.headings_markup(), "T1") == topics.sections(notes.page(), "T1")


def test_the_heading_list_leaves_out_a_stock_heading_not_yet_typed_under(qapp):
    notes = edit_with("# One\ntext")
    notes.set_page("# One\ntext\n# Held\n")
    full = topics.sections(notes.page())
    assert topics.sections(notes.headings_markup()) == full


# ---- the date fields ----
def test_a_hidden_group_s_date_fields_are_left_alone(window, ctx):
    calls = []

    def watch(row) -> None:
        real = row.set_routine

        def counted(on: bool) -> None:
            calls.append(id(row))
            real(on)
        row.set_routine = counted

    for row in (window.n_lead_row, window.n_asg_row, window.u_lead_row, window.u_asg_row):
        watch(row)
    window.set_task("T000008")
    window.refresh()
    assert calls == []  # neither a new item's fields nor an update's are showing
    window._more_pressed(True)
    assert {id(window.u_lead_row), id(window.u_asg_row)} <= set(calls) and id(window.n_lead_row) not in calls
    calls.clear()
    window.u_recurrence.setCurrentIndex(1)  # a routine update: the fields follow at the next refresh, as they did
    window.refresh()
    assert window.u_asg_row.routine is True
    make_home(window, "Pump seal")
    assert id(window.n_lead_row) in calls
