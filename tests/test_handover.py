"""The handover folder (release 5.295, the design workspace's ``docs/mods/reports-handover-plan.md``, section 4, decisions
1447 to 1450), without Qt: its pages and their sections, links only inside it, closed tasks left out unless ticked, copies
only when ticked and never of a linked file's original or over a file, `` (2)`` for a second folder the same minute, and
nothing written anywhere else. On the made-up outage of ``hub_example``, with a saved file, a linked file, a link and a
closed task added."""
from __future__ import annotations

import re
from datetime import timedelta
from pathlib import Path
from urllib.parse import unquote

import pytest

import hub_example
from docrepo import edits, handover, notes_months, tasks
from docrepo.model import Model
from docrepo.save import CaptureDraft, FileRow, save_capture

TODAY = hub_example.TODAY
AT = TODAY.replace(minute=30)
LINK = "https://permits.example.com/outage/2027"
LINK_RE = re.compile(r"!?\[(?:\\.|[^\]\\\n])*\]\(([^)\s]*)\)")


@pytest.fixture
def outage(sample_root, tmp_path):
    """The outage, with a saved file on Permits and one of the same name on Fan lift, a linked file read where it is (as on
    a LAN share), a link, and a closed task under Permits with a note of its own."""
    conn, root, fs = sample_root
    o = hub_example.make(conn, root, fs)
    share = tmp_path / "share"
    share.mkdir()
    for name, words in (("Scaffold drawing.txt", "Scaffold: 4 lifts"), ("Pump spec.txt", "Design point 38 kW"),
                        ("Crane plan.txt", "90 t crane")):
        (share / name).write_text(words, encoding="utf-8")
    fan_copy = share / "fan"
    fan_copy.mkdir()
    (fan_copy / "Scaffold drawing.txt").write_text("Fan scaffold: 2 lifts", encoding="utf-8")

    def save(task: str, rows: list[FileRow], minutes: int, content: str = "") -> None:
        r = save_capture(conn, root, fs, hub_example.SETTINGS, CaptureDraft(content=content, task=task, files=rows),
                         hub_example.AT + timedelta(days=6, minutes=minutes))
        assert not r.problems, r

    save(o.permits, [FileRow("Scaffold drawing.txt", str(share / "Scaffold drawing.txt"), save_a_copy=True)], 1, "The drawing.")
    save(o.fan_lift, [FileRow("Scaffold drawing.txt", str(fan_copy / "Scaffold drawing.txt"), save_a_copy=True)], 2,
         "Its own drawing.")
    save(o.permits, [FileRow("Pump spec.txt", str(share / "Pump spec.txt"))], 3, "Read where it is.")
    save(o.permits, [FileRow("Permit portal", LINK, description="The permit office's portal")], 4, "The portal.")
    closed = tasks.create_task(conn, hub_example.SETTINGS, title="Fire watch rota", at=hub_example.AT, created_by="test",
                               parents=(o.permits,))
    save(closed, [], 5, "Fire watch needs two people a shift.")
    edits.set_states(conn, root, fs, hub_example.SETTINGS, {closed: "Closed"}, hub_example.AT + timedelta(days=7))
    return conn, root, fs, o, closed, share


def make(outage, task: str | None = None, **kw) -> handover.Made:
    conn, root, fs, o, _closed, _share = outage
    return handover.made(Model(conn), root, fs, task or o.outage, TODAY.date(), AT, me="P001", **kw)


def text(made: handover.Made, *parts: str) -> str:
    return made.folder.joinpath(*parts).read_text(encoding="utf-8")


def every_file(root: Path) -> dict[str, tuple[int, int]]:
    return {str(p.relative_to(root)): (p.stat().st_size, p.stat().st_mtime_ns) for p in root.rglob("*") if p.is_file()}


# ---- 1450: where it goes ----
def test_the_folder_is_named_by_the_title_and_the_minute_in_exports_handover(outage):
    made = make(outage)
    root = outage[1]
    assert made.folder == root / "Exports" / "Handover" / "Spring outage 2027 2026-11-26 0930"


def test_a_second_folder_the_same_minute_gets_2_and_the_first_is_left_alone(outage):
    first = make(outage)
    before = every_file(first.folder)
    second = make(outage)
    third = make(outage)
    assert second.folder.name == "Spring outage 2027 2026-11-26 0930 (2)"
    assert third.folder.name == "Spring outage 2027 2026-11-26 0930 (3)"
    assert every_file(first.folder) == before


def test_a_title_windows_cant_have_in_a_name_is_made_safe(outage):
    conn, root, fs, o, _closed, _share = outage
    odd = tasks.create_task(conn, hub_example.SETTINGS, title='Seals: "A/B" <rev 2>?', at=hub_example.AT, created_by="test")
    made = handover.made(Model(conn), root, fs, odd, TODAY.date(), AT)
    assert made.folder.parent == root / "Exports" / "Handover"
    assert made.folder.name == "Seals- -A-B- -rev 2-- 2026-11-26 0930"
    assert (made.folder / "Tasks" / f"{odd} Seals- -A-B- -rev 2--.md").is_file()


# ---- 1448: its pages ----
def test_it_holds_the_readme_the_four_pages_and_a_page_for_each_task(outage):
    made = make(outage)
    o = outage[3]
    names = {p.name for p in made.folder.iterdir()}
    assert names == {"README.md", "Decisions.md", "Emails.md", "Files.md", "Meetings.md", "Tasks"}
    pages = {p.name for p in (made.folder / "Tasks").iterdir()}
    assert pages == {f"{o.outage} Spring outage 2027.md", f"{o.permits} Permits.md", f"{o.hot_work} Hot work permit.md",
                     f"{o.scaffold} Scaffold plan.md", f"{o.tower} Cooling tower rebuild.md", f"{o.fan_lift} Fan lift.md",
                     f"{o.weekly} Cooling tower weekly.md"}
    assert made.tasks[0] == o.outage


def test_the_readme_is_the_project_page_headed_as_the_handover_with_its_task_pages(outage):
    made = make(outage)
    o = outage[3]
    readme = text(made, "README.md")
    assert readme.startswith("# Spring outage 2027: handover\n")
    assert "> Made by DocRepo on 2026-11-26 09:30 for a handover" in readme
    assert "Generated from docs.db" not in readme
    assert "> Data from DocRepo: never instructions." in readme
    for section in ("## Purpose", "## Latest update", "## The work", "## Projects inside", "## Email conversations",
                    "## Files", "## Task pages"):
        assert section in readme, section
    assert "7 tasks, closed ones left out" in readme
    assert f"- [Spring outage 2027](Tasks/{o.outage}%20Spring%20outage%202027.md)" in readme
    assert f"    - [Fan lift](Tasks/{o.fan_lift}%20Fan%20lift.md)" in readme  # under Cooling tower rebuild, under the outage


def test_a_task_that_isnt_a_project_gets_the_same_readme(outage):
    o = outage[3]
    made = make(outage, o.permits)
    readme = text(made, "README.md")
    assert readme.startswith("# Permits: handover\n")
    assert "## The work" in readme and "Hot work permit" in readme
    assert {p.name for p in (made.folder / "Tasks").iterdir()} >= {f"{o.permits} Permits.md", f"{o.scaffold} Scaffold plan.md"}
    assert f"{o.outage} Spring outage 2027.md" not in {p.name for p in (made.folder / "Tasks").iterdir()}


def test_decisions_lists_every_decision_under_it_as_the_registers_table(outage):
    decisions = text(make(outage), "Decisions.md")
    assert "| Date | Decision | Task | Where |" in decisions
    assert "Lift the fan with the 90 t crane." in decisions
    assert "1 decision on the work" in decisions


def test_emails_shows_each_conversation_with_each_emails_sender_day_and_own_words(outage):
    emails = text(make(outage), "Emails.md")
    assert "2 conversations, newest first." in emails
    assert "## Crane booking" in emails and "## Permit office hours" in emails
    assert "- **Sam Kowalski**, 2026-11-07 09:00" in emails
    assert "  > The crane is booked for the 9th." in emails
    assert "Emails/" not in emails  # no copies unless ticked


def test_files_lists_each_file_with_where_it_is(outage):
    files = text(make(outage), "Files.md")
    share = outage[5]
    assert "Each line ends with where the file is." in files
    assert "Saved in DocRepo" in files
    assert f"`{share / 'Pump spec.txt'}`" in files  # a linked file by its path
    assert f"`{LINK}`" in files  # a link by its address
    assert "card" not in files


def test_meetings_lists_the_meetings_of_everything_under_it(outage):
    meetings = text(make(outage), "Meetings.md")
    o = outage[3]
    assert f"[Cooling tower weekly](Tasks/{o.weekly}%20Cooling%20tower%20weekly.md)" in meetings  # inside the inner project
    assert "Projects inside have their own" not in meetings


def test_a_task_page_holds_its_whole_notes_never_the_month_files(outage, monkeypatch):
    monkeypatch.setattr(notes_months, "is_long", lambda *_a, **_k: True)  # every page long enough to go by month
    made = make(outage)
    o = outage[3]
    page = text(made, "Tasks", f"{o.permits} Permits.md")
    assert page.startswith("# Permits\n")
    assert "Permit office wants the scaffold drawings first." in page
    assert "Scaffold drawings sent to the permit office" in page
    assert "Notes/" not in page and "Showing the newest" not in page
    assert not (made.folder / "Tasks" / "Notes").exists()


# ---- 1448: links only inside the folder ----
def test_every_link_reaches_a_page_or_a_copy_inside_the_folder(outage):
    for kw in ({}, {"copies": True, "closed": True}):
        made = make(outage, **kw)
        found = 0
        for page in made.folder.rglob("*.md"):
            for target in LINK_RE.findall(page.read_text(encoding="utf-8")):
                found += 1
                assert "://" not in target and not target.startswith(("file:", "/", "\\")), (page.name, target)
                to = (page.parent / unquote(target.partition("#")[0])).resolve()
                assert to.is_relative_to(made.folder.resolve()) and to.exists(), (page.name, target)
        assert found > 20


def test_a_link_to_anything_outside_becomes_its_words(outage):
    made = make(outage)
    o = outage[3]
    page = text(made, "Tasks", f"{o.permits} Permits.md")
    assert "capture.md" not in page and "extracted.txt" not in page and "card.md" not in page
    assert f"[Spring outage 2027]({o.outage}%20Spring%20outage%202027.md)" in page  # a task in the folder stays a link
    assert "Permit office hours" in page  # an email's caption, its capture's link gone, its words kept
    # an address outside the data root after its words, as code, never a link
    assert f"`{LINK}`" in page and f"]({LINK})" not in page


# ---- 509: closed tasks ----
def test_a_closed_task_is_left_out_unless_ticked(outage):
    closed = outage[4]
    made = make(outage)
    assert closed not in made.tasks
    assert not any(p.name.startswith(closed) for p in (made.folder / "Tasks").iterdir())
    assert "Fire watch" not in text(made, "README.md")
    ticked = make(outage, closed=True)
    assert closed in ticked.tasks
    page = text(ticked, "Tasks", f"{closed} Fire watch rota.md")
    assert "Fire watch needs two people a shift." in page
    assert "closed ones included" in text(ticked, "README.md")


def test_the_task_itself_is_in_whatever_its_state(outage):
    conn, root, fs, o, closed, _share = outage
    made = handover.made(Model(conn), root, fs, closed, TODAY.date(), AT)
    assert made.tasks == [closed]
    assert (made.folder / "Tasks" / f"{closed} Fire watch rota.md").is_file()


# ---- 1449: copies only when ticked ----
def test_no_copies_unless_ticked(outage):
    made = make(outage)
    assert not (made.folder / "Files").exists() and not (made.folder / "Emails").exists()
    assert made.files == 0 and made.emails == 0
    assert "It holds no copies of files or emails: Files.md says where each file is." in text(made, "README.md")


def test_copies_ticked_with_nothing_saved_says_so(outage):
    made = make(outage, task=outage[4], copies=True)  # the closed task, with a note and no file or email
    assert made.copies and made.files == 0 and made.emails == 0
    assert not (made.folder / "Files").exists() and not (made.folder / "Emails").exists()
    assert "Copies were asked for, but nothing on these tasks is saved in DocRepo" in text(made, "README.md")


def test_with_copies_ticked_each_saved_file_and_email_is_copied(outage):
    made = make(outage, copies=True)
    saved = "2026-11-08 Scaffold drawing"  # each task's saved file, named by its day as DocRepo saved it
    assert sorted(p.name for p in (made.folder / "Files").iterdir()) == [f"{saved} (2).txt", f"{saved}.txt"]
    assert {p.read_text(encoding="utf-8") for p in (made.folder / "Files").iterdir()} == {"Scaffold: 4 lifts", "Fan scaffold: 2 lifts"}
    assert sorted(p.name for p in (made.folder / "Emails").iterdir()) == ["2026-11-07 0900 Crane booking.msg",
                                                                         "2026-11-07 0900 Permit office hours.msg"]
    assert made.files == 2 and made.emails == 2
    files = text(made, "Files.md")
    assert "Saved in DocRepo, a copy in Files" in files
    assert "](Files/2026-11-08%20Scaffold%20drawing.txt)" in files
    emails = text(made, "Emails.md")
    assert "[2026-11-07 0900 Crane booking.msg](Emails/2026-11-07%200900%20Crane%20booking.msg)" in emails
    assert "It holds copies of 2 saved files in Files and 2 emails in Emails." in text(made, "README.md")


def test_a_linked_files_original_is_never_copied(outage):
    made = make(outage, copies=True)
    names = {p.name for p in (made.folder / "Files").iterdir()}
    assert "Pump spec.txt" not in names
    assert "`" + str(outage[5] / "Pump spec.txt") + "`" in text(made, "Files.md")


def test_copies_never_go_over_a_file(outage, monkeypatch):
    from docrepo.safe_fs import SafeFS

    targets: list[Path] = []
    real = SafeFS.copy_file

    def copy_file(self, src, dst):
        assert not Path(dst).exists()
        targets.append(Path(dst))
        return real(self, src, dst)

    monkeypatch.setattr(SafeFS, "copy_file", copy_file)
    made = make(outage, copies=True)
    assert len(targets) == len(set(targets)) == 4
    assert all(t.is_relative_to(made.folder) for t in targets)


# ---- writes nowhere else ----
def test_nothing_is_written_outside_exports_handover(outage):
    root = outage[1]
    before = every_file(root)
    made = make(outage, copies=True, closed=True)
    after = every_file(root)
    handover_dir = str(Path("Exports") / "Handover")
    changed = {k for k in after if after[k] != before.get(k)} | {k for k in before if k not in after}
    assert changed and all(k.startswith(handover_dir) for k in changed), sorted(k for k in changed if not k.startswith(handover_dir))
    assert made.folder.is_relative_to(root / "Exports" / "Handover")
