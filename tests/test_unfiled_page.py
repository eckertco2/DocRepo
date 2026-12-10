"""``Views\\Unfiled emails.md``, the sorter's list (release 5.263; the design workspace's
``docs/mods/email-intake-plan.md``, decision 1200): every unfiled email capture, oldest first, with when it was sent,
who sent it, its subject made safe, the task its conversation was last filed to and its ``capture.md``; headed as data,
never instructions; written on every write of the pages and only when it changed. Every email here is made up."""
from __future__ import annotations

from datetime import date, datetime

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
    assert "\n3 unfiled emails.\n" in text
    assert "| Capture | Sent | From | Subject | Its conversation's task | capture.md |" in text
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
    assert crane[5] == f"`{chr(92).join([*folder, 'capture.md'])}`"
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
    assert unfiled_page.write(Pages(Model(conn), TODAY, datetime(2026, 10, 8, 11, 0)), root, fs) is False  # only its date
    assert path.stat().st_mtime_ns == stamp
    conn.execute("UPDATE captures SET task = ? WHERE id = ?", (RIGGING, made.crane))  # filed
    conn.commit()
    write_pages(Model(conn), root, fs, TODAY, NOW, [RIGGING])
    text = path.read_text(encoding="utf-8")
    assert made.crane not in text and made.seals in text and "\n2 unfiled emails.\n" in text


def test_a_whole_write_writes_it_too(sample_root):
    conn, root, fs = sample_root
    make(sample_root)
    path = root.joinpath(*unfiled_page.UNFILED_PAGE)
    path.unlink()
    write_pages(Model(conn), root, fs, TODAY, NOW)
    assert path.read_text(encoding="utf-8") == page(conn)
