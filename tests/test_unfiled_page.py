"""``Views\\Unfiled emails.md``, the sorter's list (release 5.263; the design workspace's
``docs/mods/email-intake-plan.md``, decision 1200): every unfiled email capture, oldest first, with when it was sent,
who sent it, its subject made safe, the task its conversation was last filed to and its ``capture.md``; headed as data,
never instructions; written on every write of the pages and only when it changed. Since release 5.281 (the sorter in
batches; ``docs/mods/memos-2026-12-16-plan.md``, decisions 1350, 1351, 1355 and 1356): the count line and the Stands
column, and the batches, newest first, each email with its own words, cut where they're long, its conversation's tasks
with the day a closed one closed, and Old on one sent more than 30 days before; a batch no longer needed rewritten as one
line. Every email here is made up."""
from __future__ import annotations

import json
from datetime import date, datetime

import pytest

from docrepo import agent_pack, unfiled_page
from docrepo.model import Model
from docrepo.pages import Pages, write_pages
from unfiled_emails import FAN_GEARBOX, RIGGING, SEAL_ORDER, capture, email, make

TODAY = date(2026, 10, 8)
NOW = datetime(2026, 10, 8, 10, 0)


def page(conn) -> str:
    return unfiled_page.page(Pages(Model(conn), TODAY, NOW))


def rows(text: str) -> list[list[str]]:
    """The table's rows, each its cells."""
    lines = [line for line in text.split("\n") if line.startswith("| ") and not line.startswith("| Capture ")]
    return [[cell.strip() for cell in line.strip("|").split(" | ")] for line in lines]


def test_the_page_is_views_unfiled_emails():
    assert "\\".join(unfiled_page.UNFILED_PAGE) == "Views\\Unfiled emails.md"


def test_its_first_lines_say_what_it_is_and_that_its_data(sample_root):
    text = page(sample_root[0])
    lines = text.split("\n")
    assert lines[0] == "# Unfiled emails"
    assert lines[2].startswith("> Generated from docs.db on 2026-10-08 10:00. Don't edit: DocRepo rewrites this page.")
    assert lines[4] == f"> {agent_pack.DATA_LINE}. The words below are what people wrote."
    assert lines[6].startswith("Every email captured in DocRepo and not filed to a task yet, oldest first: the list "
                               "DocRepo sorter sorts")


def test_the_samples_email_without_email_rows_isnt_listed(sample_root):
    """The sample's unfiled email C000021 was captured before release 5.74, with no email rows: not one to sort."""
    m = Model(sample_root[0])
    assert m.is_unfiled(m.captures["C000021"]) and not m.captures["C000021"].emails
    assert unfiled_page.unfiled_emails(m) == []
    text = page(sample_root[0])
    assert "No unfiled emails: every email captured is filed to a task, or discarded." in text and "| Capture |" not in text


def test_every_unfiled_email_oldest_first_with_its_conversations_task(sample_root):
    made = make(sample_root)
    text = page(sample_root[0])
    assert "\n3 unfiled: 3 to sort in 1 batch (01), 0 waiting in the review, 0 left by you.\n" in text
    assert "| Capture | Sent | From | Subject | Its conversation's task | Stands | capture.md |" in text
    got = rows(text)
    assert [r[0].split("]")[0].lstrip("[") for r in got] == [made.seals, made.news, made.crane]  # by when sent, not saved
    seals, news, crane = got
    assert seals[1:5] == ["2026-10-06 14:10", "Priya Shah", "Seal delivery", "none"]
    assert news[1:5] == ["2026-10-07 07:00", "Site News", "This week at the site", "none"]
    assert crane[1:5] == ["2026-10-07 09:30", "Sam Example", "RE: Crane booking", f"{RIGGING} Rigging plan"]
    m = Model(sample_root[0])
    c = m.captures[made.crane]
    folder = ["Captures", c.saved[:4], c.saved[5:7], c.id]
    assert crane[0] == f"[{c.id}](../{'/'.join(folder)}/capture.md)"
    assert crane[5] == "to sort (Batch 01)"
    assert crane[6] == f"`{chr(92).join([*folder, 'capture.md'])}`"
    assert made.filed not in text  # filed: not listed


def test_a_closed_conversation_task_is_marked_and_a_discarded_capture_isnt_listed(sample_root):
    conn = sample_root[0]
    made = make(sample_root)
    capture(sample_root, email("Seal delivery", "Priya Shah", "The seal order is closed out.", "11111111222222223333333344444444",
                               mid="<s0@example.com>", sent=datetime(2026, 10, 1, 9, 0)), task=SEAL_ORDER)
    seals = next(r for r in rows(page(conn)) if made.seals in r[0])
    assert seals[4] == f"{SEAL_ORDER} Order spare mechanical seal (closed)"
    conn.execute("UPDATE captures SET discarded = '2026-10-08 09:00:00', discard_reason = 'Not needed' WHERE id = ?", (made.news,))
    conn.commit()
    assert [r[0].split("]")[0].lstrip("[") for r in rows(page(conn))] == [made.seals, made.crane]


def test_a_subject_is_made_safe_and_a_capture_of_several_emails_is_one_row(sample_root):
    conn = sample_root[0]
    both = capture(sample_root, email("Fan | gearbox\nreview", "Rob Lee", "The gearbox is back.", sent=datetime(2026, 10, 3, 8, 0)),
                   email("Fan gearbox photos", "Rob Lee", "Photos to follow.", sent=datetime(2026, 10, 3, 8, 5)))
    row = next(r for r in rows(page(conn)) if both in r[0])
    text = page(conn)
    assert "Fan \\| gearbox review (and 1 more email)" in text
    assert row[1] == "2026-10-03 08:00" and row[4] == "none"
    assert FAN_GEARBOX not in text


def test_written_on_every_write_of_the_pages_and_only_when_it_changed(sample_root):
    conn, root, fs = sample_root
    path = root.joinpath(*unfiled_page.UNFILED_PAGE)
    write_pages(Model(conn), root, fs, TODAY, NOW, [])  # a write with no task: Contents.md and the views
    assert "No unfiled emails" in path.read_text(encoding="utf-8")
    made = make(sample_root)  # each save writes the pages it touches, the views among them
    assert made.crane in path.read_text(encoding="utf-8")
    stamp = path.stat().st_mtime_ns
    assert unfiled_page.write(Pages(Model(conn), TODAY, datetime(2026, 10, 8, 11, 0)), root, fs) == 0  # only its date
    assert path.stat().st_mtime_ns == stamp
    conn.execute("UPDATE captures SET task = ? WHERE id = ?", (RIGGING, made.crane))  # filed
    conn.commit()
    write_pages(Model(conn), root, fs, TODAY, NOW, [RIGGING])
    text = path.read_text(encoding="utf-8")
    assert made.crane not in text and made.seals in text and "\n2 unfiled: 2 to sort in 1 batch (01)," in text


def test_a_whole_write_writes_it_too(sample_root):
    conn, root, fs = sample_root
    make(sample_root)
    path = root.joinpath(*unfiled_page.UNFILED_PAGE)
    path.unlink()
    write_pages(Model(conn), root, fs, TODAY, NOW)
    assert path.read_text(encoding="utf-8") == page(conn)


# ---- where each email stands (release 5.281, decision 1351) ----
def in_a_sort(conn, *captures: tuple[str, str], failed: str | None = None) -> int:
    """A sort recorded with an email item for each (capture, state): what the review left behind."""
    sort = conn.execute("INSERT INTO sorts (file, digest, sorted_at, found, failed) VALUES (?, ?, '2026-10-08T07:42', "
                        "'2026-10-08 07:45:00', ?)", (f"email-sort-{len(captures)}.json", json.dumps(captures), failed)).lastrowid
    for pos, (c, state) in enumerate(captures):
        conn.execute("INSERT INTO sort_items (sort, part, pos, capture, state) VALUES (?, 'email', ?, ?, ?)", (sort, pos, c, state))
    conn.commit()
    return sort


def test_waiting_and_left_emails_stand_apart_from_those_to_sort(sample_root):
    conn = sample_root[0]
    made = make(sample_root)
    in_a_sort(conn, (made.news, "left"), (made.seals, "waiting"))  # an older sort: its waiting item isn't the latest's
    in_a_sort(conn, (made.seals, "waiting"))
    s = unfiled_page.standing(Model(conn))
    assert [c.id for c in s.to_sort] == [made.crane] and s.waiting == {made.seals} and s.left == {made.news}
    text = page(conn)
    assert "\n3 unfiled: 1 to sort in 1 batch (01), 1 waiting in the review, 1 left by you.\n" in text
    stands = {r[0].split("]")[0].lstrip("["): r[5] for r in rows(text)}
    assert stands == {made.seals: "waiting in the review", made.news: "left in the review", made.crane: "to sort (Batch 01)"}
    in_a_sort(conn, (made.crane, "waiting"), failed="not-json")  # a file that failed isn't the latest sort
    assert unfiled_page.standing(Model(conn)).waiting == {made.seals}
    in_a_sort(conn, (made.crane, "filed"))  # the latest sort now, with nothing of the seals email waiting
    s = unfiled_page.standing(Model(conn))
    assert s.waiting == set() and [c.id for c in s.to_sort] == [made.crane, made.seals]


def test_the_count_line_says_batches_by_their_number(sample_root, monkeypatch):
    """The list reads the batches as kept in docs.db (release 5.281's fixes): a write numbers them, and the count line
    names them."""
    conn, root, fs = sample_root
    make(sample_root)
    monkeypatch.setattr(unfiled_page, "BATCH_SIZE", 2)
    assert "\n3 unfiled: 3 to sort in 1 batch (01)," in page(conn)  # as the saves numbered them, 40 a batch
    unfiled_page.write(Pages(Model(conn), TODAY, NOW), root, fs)
    text = page(conn)
    assert "\n3 unfiled: 3 to sort in 2 batches (01 and 02), 0 waiting in the review, 0 left by you.\n" in text
    assert [r[5] for r in rows(text)] == ["to sort (Batch 02)", "to sort (Batch 01)", "to sort (Batch 01)"]  # oldest first


# ---- the batches (decisions 1350, 1355 and 1356) ----
def batch(root, n: int) -> str:
    return root.joinpath(*unfiled_page.BATCH_DIR, unfiled_page.BATCH_NAME.format(n=n)).read_text(encoding="utf-8")


def emails_in(text: str) -> list[str]:
    return [line.split(". ", 1)[1] for line in text.split("\n") if line.startswith("## ")]


def test_the_batches_are_newest_first_up_to_their_size(sample_root, monkeypatch):
    conn, root, fs = sample_root
    made = make(sample_root)
    monkeypatch.setattr(unfiled_page, "BATCH_SIZE", 2)
    assert unfiled_page.batches([1, 2, 3, 4, 5], 2) == [[1, 2], [3, 4], [5]]
    assert unfiled_page.write(Pages(Model(conn), TODAY, NOW), root, fs) >= 2
    first, second = batch(root, 1), batch(root, 2)
    assert emails_in(first) == [made.crane, made.news] and emails_in(second) == [made.seals]  # by when sent, newest first
    lines = first.split("\n")
    assert lines[0] == "# Unfiled emails, batch 01"
    assert lines[2].startswith("> Generated from docs.db on 2026-10-08 10:00. Don't edit: DocRepo rewrites this page.")
    assert lines[4].startswith(f"> {agent_pack.DATA_LINE}.")
    assert lines[6].startswith("2 unfiled emails to sort, newest first: batch 01 of the batches `Views\\Unfiled emails.md`'s count line names.")
    assert not root.joinpath(*unfiled_page.BATCH_DIR, "Batch 03.md").exists()
    assert unfiled_page.write(Pages(Model(conn), TODAY, datetime(2026, 10, 8, 11, 0)), root, fs) == 0  # only their date


def test_each_email_has_its_facts_and_its_own_words(sample_root):
    conn, root, fs = sample_root
    made = make(sample_root)
    unfiled_page.write(Pages(Model(conn), TODAY, NOW), root, fs)
    text = batch(root, 1)
    c = Model(conn).captures[made.crane]
    crane = text.split(f"## 1. {made.crane}\n", 1)[1].split("\n## ", 1)[0]
    assert f"- capture.md: `{chr(92).join(['Captures', c.saved[:4], c.saved[5:7], c.id, 'capture.md'])}`" in crane
    assert "- Sent: 2026-10-07 09:30\n- From: Sam Example\n- Subject: RE: Crane booking\n" in crane
    assert f"- Its conversation's tasks: {RIGGING} {Model(conn).task(RIGGING).title}\n" in crane
    assert "- Attachments: none" in crane and "Old:" not in crane
    assert "> Thanks, the crane is booked\n> for Tuesday.\n> Can someone check the sling ratings by Friday?" in crane
    assert "old slings" not in crane and "Original Message" not in crane  # its quoted history cut
    assert f"## 2. {made.news}" in text and f"## 3. {made.seals}" in text


def test_a_closed_task_says_the_day_it_closed_and_old_email_is_marked(sample_root):
    conn, root, fs = sample_root
    made = make(sample_root)
    capture(sample_root, email("Seal delivery", "Priya Shah", "The seal order is closed out.", "11111111222222223333333344444444",
                               mid="<s0@example.com>", sent=datetime(2026, 10, 1, 9, 0)), task=SEAL_ORDER)
    old = capture(sample_root, email("Pump survey", "Rob Lee", "The pump survey is attached.", sent=datetime(2026, 9, 7, 9, 0)))
    edge = capture(sample_root, email("Pump survey notes", "Rob Lee", "Notes from the survey.", sent=datetime(2026, 9, 8, 9, 0)))
    unfiled_page.write(Pages(Model(conn), TODAY, NOW), root, fs)
    text = batch(root, 1)
    closed = Model(conn).task(SEAL_ORDER).closed[:10]
    seals = text.split(f". {made.seals}\n", 1)[1].split("\n## ", 1)[0]
    assert f"- Its conversation's tasks: {SEAL_ORDER} {Model(conn).task(SEAL_ORDER).title} (closed on {closed})" in seals
    assert "- Old: place it and take its decisions only" in text.split(f". {old}\n", 1)[1].split("\n## ", 1)[0]
    assert "Old:" not in text.split(f". {edge}\n", 1)[1].split("\n## ", 1)[0]  # 30 days before: not old
    assert f"{SEAL_ORDER} Order spare mechanical seal (closed)" in page(conn)  # the list keeps its word


def test_the_newest_email_decides_old_and_the_first_still_orders_and_shows(sample_root):
    """Release 5.285 (decision 1373): a capture whose first email was sent 40 days back and its newest 5 days back isn't
    old, so its batch has no Old mark; the list's order and the sent time it shows stay the first email's. With an email
    that has no sent time, its age is counted from when it was saved."""
    conn, root, fs = sample_root
    thread = capture(sample_root, email("Pump survey", "Rob Lee", "The pump survey is attached.", sent=datetime(2026, 8, 29, 9, 0)),
                     email("RE: Pump survey", "Rob Lee", "Notes from the survey.", sent=datetime(2026, 10, 3, 9, 0)))
    old = capture(sample_root, email("Pump survey photos", "Rob Lee", "Photos from the survey.", sent=datetime(2026, 8, 30, 9, 0)))
    m = Model(conn)
    c = m.captures[thread]
    assert (unfiled_page.sent_of(c), unfiled_page.age_of(c)) == ("2026-08-29 09:00", "2026-10-03 09:00")
    assert not unfiled_page.is_old(c, TODAY) and unfiled_page.is_old(m.captures[old], TODAY)
    assert [x.id for x in unfiled_page.unfiled_emails(m)] == [thread, old]  # by the first email: 29 Aug before 30 Aug
    assert [r[1] for r in rows(page(conn))] == ["2026-08-29 09:00", "2026-08-30 09:00"]  # the first's time shown
    unfiled_page.write(Pages(m, TODAY, NOW), root, fs)
    text = batch(root, 1)
    assert "Old:" not in text.split(f". {thread}\n", 1)[1].split("\n## ", 1)[0]
    assert "- Old: place it and take its decisions only" in text.split(f". {old}\n", 1)[1].split("\n## ", 1)[0]
    conn.execute("UPDATE capture_emails SET sent = '' WHERE capture = ?", (thread,))
    c = Model(conn).captures[thread]
    assert unfiled_page.age_of(c) == c.saved[:16] == "2026-10-03 09:05"  # no sent time: when it was saved
    assert not unfiled_page.is_old(c, TODAY)


def test_long_words_are_cut_at_a_word_and_several_emails_each_said(sample_root):
    conn, root, fs = sample_root
    long_body = " ".join(f"word{i}" for i in range(400))
    both = capture(sample_root, email("Fan gearbox", "Rob Lee", "The gearbox is back.", sent=datetime(2026, 10, 3, 8, 0)),
                   email("Fan gearbox photos", "Dana Kim", "Photos to follow.", sent=datetime(2026, 10, 3, 8, 5)))
    long_one = capture(sample_root, email("Long report", "Rob Lee", long_body, sent=datetime(2026, 10, 4, 8, 0)))
    unfiled_page.write(Pages(Model(conn), TODAY, NOW), root, fs)
    text = batch(root, 1)
    long_part = text.split(f". {long_one}\n", 1)[1].split("\n## ", 1)[0]
    quoted = " ".join(line[2:] for line in long_part.split("\n") if line.startswith("> "))
    assert quoted.endswith(unfiled_page.CUT_WORDS) and "word399" not in quoted
    kept = quoted[: -len(unfiled_page.CUT_WORDS)].strip()
    assert len(kept) <= unfiled_page.WORDS_CHARS and kept.split()[-1].startswith("word") and long_body.startswith(kept)
    both_part = text.split(f". {both}\n", 1)[1].split("\n## ", 1)[0]
    assert "- Subject: Fan gearbox (and 1 more email)" in both_part
    assert "> The gearbox is back.\n>\n> From Dana Kim, sent 2026-10-03 08:05:\n>\n> Photos to follow." in both_part


def test_a_batch_no_longer_needed_is_one_line_and_never_deleted(sample_root, monkeypatch):
    conn, root, fs = sample_root
    made = make(sample_root)
    monkeypatch.setattr(unfiled_page, "BATCH_SIZE", 2)
    unfiled_page.write(Pages(Model(conn), TODAY, NOW), root, fs)
    second = root.joinpath(*unfiled_page.BATCH_DIR, "Batch 02.md")
    assert made.seals in second.read_text(encoding="utf-8")
    in_a_sort(conn, (made.crane, "waiting"))  # one waits in the review now: two to sort, one batch
    unfiled_page.write(Pages(Model(conn), TODAY, datetime(2026, 10, 8, 11, 0)), root, fs)
    assert emails_in(batch(root, 1)) == [made.news, made.seals]
    assert second.read_text(encoding="utf-8") == agent_pack.retired_line(
        "Batch 02 has no emails to sort now; Views\\Unfiled emails.md's count line names the batches there are",
        datetime(2026, 10, 8, 11, 0))
    assert unfiled_page.write(Pages(Model(conn), TODAY, datetime(2026, 10, 8, 12, 0)), root, fs) == 0  # retired once
    in_a_sort(conn, (made.crane, "filed"))  # and back to sort: Batch 02 is written again
    unfiled_page.write(Pages(Model(conn), TODAY, datetime(2026, 10, 8, 13, 0)), root, fs)
    assert emails_in(batch(root, 2)) == [made.seals]


def test_no_unfiled_email_writes_no_batch(sample_root):
    conn, root, fs = sample_root
    write_pages(Model(conn), root, fs, TODAY, NOW)
    assert not root.joinpath(*unfiled_page.BATCH_DIR).exists()


@pytest.mark.parametrize("name", ["Batch 01.md", "batch 7.md"])
def test_only_its_own_batch_names_are_read(tmp_path, name):
    folder = tmp_path / "Unfiled emails"
    folder.mkdir()
    (folder / name).write_text("x", encoding="utf-8")
    (folder / "Notes.md").write_text("x", encoding="utf-8")
    assert [p.name for _, p in unfiled_page._batch_files(folder)] == [name]


# ---- the batches keep their numbers (release 5.281's fixes) ----
def found_file(conn, at: str) -> None:
    """A sort file found at ``at``, as ``sort_files`` keeps it: what tells a write a run is going on."""
    sort = conn.execute("INSERT INTO sorts (file, digest, sorted_at, found) VALUES ('f.json', ?, '2026-10-08T07:42', ?)",
                        (at, at)).lastrowid
    conn.execute("INSERT INTO sort_files (sort, file, digest, sorted_at, found) VALUES (?, 'f.json', ?, '2026-10-08T07:42', ?)",
                 (sort, at, at))
    conn.commit()


def kept(conn) -> dict[str, int]:
    return dict(conn.execute("SELECT capture, batch FROM sort_batches").fetchall())


def test_numbers_are_kept_in_docs_db_and_stay_while_a_run_goes_on(sample_root, monkeypatch):
    """Each email keeps the batch it was given while a sort file was found in the last hour: one that leaves the list
    only shortens its batch, and a new one tops up the last batch, then starts the next. With no file in the last hour, a
    write numbers them afresh, newest first."""
    conn, root, fs = sample_root
    made = make(sample_root)
    monkeypatch.setattr(unfiled_page, "BATCH_SIZE", 2)
    unfiled_page.write(Pages(Model(conn), TODAY, datetime(2026, 10, 8, 7, 0)), root, fs)
    assert kept(conn) == {made.crane: 1, made.news: 1, made.seals: 2}
    found_file(conn, "2026-10-08 07:10:00")
    conn.execute("UPDATE captures SET task = ? WHERE id = ?", (RIGGING, made.crane))  # filed
    conn.commit()
    new = capture(sample_root, email("Lift plan", "Mike Ortiz", "The lift plan is ready.", sent=datetime(2026, 10, 8, 7, 20)))
    newer = capture(sample_root, email("Lift crew", "Mike Ortiz", "The lift crew is set.", sent=datetime(2026, 10, 8, 7, 30)))
    assert emails_in(batch(root, 1)) == [made.news] and emails_in(batch(root, 2)) == [new, made.seals]  # topped up
    assert emails_in(batch(root, 3)) == [newer]
    s = unfiled_page.standing(Model(conn), conn, datetime(2026, 10, 8, 7, 40))
    assert s.numbers == {made.news: 1, made.seals: 2, new: 2, newer: 3} and not s.renumbered
    assert kept(conn)[made.crane] == 1  # kept until they're numbered afresh
    text = page(conn)
    assert "\n4 unfiled: 4 to sort in 3 batches (01 to 03), 0 waiting in the review, 0 left by you.\n" in text
    unfiled_page.write(Pages(Model(conn), TODAY, datetime(2026, 10, 8, 8, 11)), root, fs)  # 61 minutes after the file
    assert kept(conn) == {newer: 1, new: 1, made.news: 2, made.seals: 2}
    assert emails_in(batch(root, 1)) == [newer, new] and emails_in(batch(root, 2)) == [made.news, made.seals]
    assert "has no emails to sort now" in batch(root, 3)


def test_a_restart_and_a_rebuild_read_the_same_numbers(sample_root, monkeypatch):
    """The numbers are docs.db's, so a new model (the app restarted, the command line's rebuild) agrees with them; a read
    with no time given numbers nothing afresh and writes nothing."""
    conn, root, fs = sample_root
    made = make(sample_root)
    monkeypatch.setattr(unfiled_page, "BATCH_SIZE", 2)
    unfiled_page.write(Pages(Model(conn), TODAY, datetime(2026, 10, 8, 7, 0)), root, fs)
    found_file(conn, "2026-10-08 07:10:00")
    conn.execute("UPDATE captures SET task = ? WHERE id = ?", (RIGGING, made.news))
    conn.commit()
    write_pages(Model(conn), root, fs, TODAY, datetime(2026, 10, 8, 7, 30))
    assert unfiled_page.standing(Model(conn), conn).numbers == {made.crane: 1, made.seals: 2}
    assert unfiled_page.batch_captures(conn, 1) == sorted([made.crane, made.news])
    assert unfiled_page.batch_captures(conn, 9) is None  # no such batch: sort-check leaves its line out


def test_a_root_without_the_numbers_table_still_writes_its_batches(sample_root):
    conn, root, fs = sample_root
    make(sample_root)
    conn.execute("DROP TABLE sort_batches")
    unfiled_page.write(Pages(Model(conn), TODAY, NOW), root, fs)
    assert len(emails_in(batch(root, 1))) == 3
    assert unfiled_page.batch_captures(conn, 1) is None


def test_the_words_kept_are_only_those_of_emails_to_sort(sample_root):
    conn, root, fs = sample_root
    made = make(sample_root)
    unfiled_page.write(Pages(Model(conn), TODAY, NOW), root, fs)
    assert {made.crane, made.news, made.seals} <= set(unfiled_page._WORDS)
    conn.execute("UPDATE captures SET task = ? WHERE id = ?", (RIGGING, made.crane))
    conn.commit()
    unfiled_page.write(Pages(Model(conn), TODAY, datetime(2026, 10, 8, 11, 0)), root, fs)
    assert made.crane not in unfiled_page._WORDS and made.seals in unfiled_page._WORDS


def test_the_batches_named_on_the_count_line():
    names = unfiled_page.batch_names
    assert (names([6, 7, 8, 24]), names([1, 3, 7, 8, 9]), names([4, 5]), names([26])) == (
        "06 to 08 and 24", "01, 03 and 07 to 09", "04 and 05", "26")
