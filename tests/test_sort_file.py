"""The sort file's check, and ``sort-check`` (release 5.263, the sorter's side; the design workspace's
``docs/mods/email-intake-plan.md``, decisions 1202 and 1203): the file's format, each email's place, each decision and
task, every record checked against DocRepo's records and the email's own words, and a record that fails dropped and
counted by reason while the rest are kept. Nothing in the file is acted on, and the command prints counts only. Since
release 5.281 (the sorter in batches; ``docs/mods/memos-2026-12-16-plan.md``, decisions 1353, 1355 and 1356) the format
``docrepo-sort-2``, with ``docrepo-sort-1`` read alike: an email the sorter couldn't place, a closed task by the day the
email was sent, and old email placed only. Since release 5.285 (the same plan's section 3.9, decisions 1373 and 1374): a
capture's newest email decides a closed task and Old, and a decision may name a closed task by the same date. Every
email, name and ID here is made up."""
from __future__ import annotations

import copy
import json
import re
from datetime import date, datetime

import pytest

from docrepo import follow, sort_file, unfiled_page
from docrepo.cli import main
from docrepo.model import Model
from docrepo.pages import Pages
from unfiled_emails import INSTALLATION, REACTOR, RIGGING, SEAL_ORDER, SETTINGS, capture, email, make


@pytest.fixture
def made(sample_root):
    return make(sample_root)


def valid(made) -> dict:
    """A sort file that passes whole: each of the three unfiled emails placed (a task, a new task, not work), one
    decision and two tasks."""
    return {
        "format": "docrepo-sort-2",
        "sorted_at": "2026-10-08T07:42",
        "emails": [
            {"capture": made.crane, "task": RIGGING, "confidence": "sure", "reason": "A reply in the crane booking thread",
             "quote": "the crane is booked for Tuesday"},
            {"capture": made.seals, "project": REACTOR, "new_task": "Pump trial on the old seals", "confidence": "likely",
             "reason": "Seals for the pump trial", "quote": "keep running on the old seals until Thursday"},
            {"capture": made.news, "not_work": True, "confidence": "sure", "reason": "Site newsletter",
             "quote": "the canteen menu"},
        ],
        "decisions": [
            {"capture": made.seals, "task": REACTOR, "decision": "Run on the old seals until Thursday", "by": "Priya",
             "quote": "Let's keep running on the old seals until Thursday."},
        ],
        "tasks": [
            {"capture": made.crane, "task": RIGGING, "title": "Check the sling ratings", "who": "Mike Ortiz", "due": "2026-10-09",
             "kind": "task", "quote": "Can someone check the sling ratings by Friday?"},
            {"capture": made.seals, "task": REACTOR, "title": "Confirm the pump trial date", "who": "", "due": "", "kind": "wait",
             "quote": "confirm the pump trial date"},
        ],
    }


def run(sample_root, data: dict | str) -> sort_file.SortCheck:
    """The check, the file taken as sorting one batch that holds every unfiled email."""
    conn, root, _fs = sample_root
    text = data if isinstance(data, str) else json.dumps(data)
    m = Model(conn)
    return sort_file.check(m, root, text, batch=[c.id for c in unfiled_page.unfiled_emails(m)])


def test_a_valid_file_is_kept_whole(sample_root, made):
    result = run(sample_root, valid(made))
    assert result.ok and result.dropped == [] and result.unplaced == 0
    assert result.sorted_at == "2026-10-08T07:42"
    crane, seals, news = result.emails
    assert (crane.kind, crane.task, crane.confidence) == ("task", RIGGING, "sure")
    assert (seals.kind, seals.project, seals.new_task, seals.task) == ("new task", REACTOR, "Pump trial on the old seals", None)
    assert (news.kind, news.not_work) == ("not work", True)
    [decision] = result.decisions
    assert (decision.task, decision.by, decision.by_person) == (REACTOR, "Priya", "P002")
    sling, trial = result.tasks
    assert (sling.task, sling.who_person, sling.due, sling.kind) == (RIGGING, "P004", "2026-10-09", "task")
    assert (trial.who_person, trial.due, trial.kind) == (None, "", "wait")


def test_ids_cases_and_blank_optional_fields_are_read_kindly(sample_root, made):
    data = valid(made)
    data["emails"][0].update(capture=made.crane.lower(), task=RIGGING.lower(), confidence="Sure", project=None, new_task="")
    data["emails"][2]["task"] = None
    data["tasks"][1].update(kind="WAIT", who=None, due=None)
    result = run(sample_root, data)
    assert result.dropped == [] and result.emails[0].capture == made.crane and result.emails[0].confidence == "sure"


# ---- the whole file ----
@pytest.mark.parametrize("change, code", [
    (lambda d: "not json at all", "not-json"),
    (lambda d: "[1, 2]", "not-json"),
    (lambda d: d | {"format": "docrepo-sort-3"}, "wrong-format"),
    (lambda d: {k: v for k, v in d.items() if k != "format"}, "wrong-format"),
    (lambda d: d | {"sorted_at": "yesterday"}, "bad-sorted-at"),
    (lambda d: d | {"sorted_at": None}, "bad-sorted-at"),
    (lambda d: d | {"note": "extra"}, "unknown-field"),
    (lambda d: {k: v for k, v in d.items() if k != "tasks"}, "missing-list"),
    (lambda d: d | {"emails": {}}, "missing-list"),
])
def test_a_fault_in_the_files_own_fields_fails_it_whole(sample_root, made, change, code):
    data = change(copy.deepcopy(valid(made)))
    result = run(sample_root, data)
    assert result.failed == code and not result.ok
    assert result.emails == [] and result.decisions == [] and result.tasks == []
    assert sort_file.report_lines(result) == [f"The file can't be used: {code}.", "Nothing in it was acted on."]


def test_an_empty_file_with_its_lists_is_fine(sample_root, made):
    result = run(sample_root, {"format": "docrepo-sort-1", "sorted_at": "2026-10-08", "emails": [], "decisions": [], "tasks": []})
    assert result.ok and result.unplaced == 3


# ---- each record ----
def dropped(sample_root, data) -> list[tuple[str, int, str]]:
    return [(d.part, d.index, d.reason) for d in run(sample_root, data).dropped]


@pytest.mark.parametrize("change, reason", [
    (lambda e, m: "C000001", "not-an-object"),
    (lambda e, m: e | {"folder": "Inbox"}, "unknown-key"),
    (lambda e, m: {k: v for k, v in e.items() if k != "reason"}, "missing-field"),
    (lambda e, m: e | {"quote": "  "}, "missing-field"),
    (lambda e, m: e | {"confidence": 3}, "bad-field"),
    (lambda e, m: e | {"not_work": "yes"}, "bad-field"),
    (lambda e, m: e | {"reason": "See https://example.com/crane"}, "address"),
    (lambda e, m: e | {"reason": "Saved in C:\\Sample\\crane.msg"}, "address"),
    (lambda e, m: e | {"capture": m.filed}, "not-unfiled"),  # filed already
    (lambda e, m: e | {"capture": "C000022"}, "not-unfiled"),  # unfiled, but a note, not an email
    (lambda e, m: e | {"capture": "C999999"}, "not-unfiled"),
    (lambda e, m: e | {"project": REACTOR}, "bad-place"),  # a task and a project
    (lambda e, m: e | {"not_work": True}, "bad-place"),  # a task and not work
    (lambda e, m: {k: v for k, v in e.items() if k != "task"}, "bad-place"),  # no place
    (lambda e, m: {k: v for k, v in e.items() if k != "task"} | {"project": REACTOR}, "bad-place"),  # a project, no title
    (lambda e, m: {k: v for k, v in e.items() if k != "task"} | {"new_task": "Crane"}, "bad-place"),  # a title, no project
    (lambda e, m: e | {"task": "T999999"}, "unknown-task"),
    (lambda e, m: e | {"task": SEAL_ORDER}, "not-open"),  # closed
    (lambda e, m: {k: v for k, v in e.items() if k != "task"} | {"project": INSTALLATION, "new_task": "Crane"}, "not-a-project"),
    (lambda e, m: {k: v for k, v in e.items() if k != "task"} | {"project": "T000005", "new_task": "Crane"}, "not-open"),
    (lambda e, m: e | {"confidence": "certain"}, "bad-confidence"),
    (lambda e, m: e | {"reason": "x" * 201}, "too-long"),
    (lambda e, m: e | {"quote": "the crane " * 31}, "too-long"),
    (lambda e, m: e | {"quote": "the crane is booked for Wednesday"}, "quote-not-found"),
    (lambda e, m: e | {"quote": "We agreed to use the old slings"}, "quote-not-found"),  # its quoted history
    (lambda e, m: e | {"quote": "RE: Crane booking"}, "quote-not-found"),  # its subject
    (lambda e, m: e | {"quote": "Thanks, the crane is book"}, "quote-not-found"),  # only whole words
])
def test_an_email_that_fails_is_dropped_and_the_rest_kept(sample_root, made, change, reason):
    data = valid(made)
    data["emails"][0] = change(data["emails"][0], made)
    data["decisions"], data["tasks"] = [], []
    assert dropped(sample_root, data) == [("emails", 0, reason)]
    result = run(sample_root, data)
    assert [e.capture for e in result.emails] == [made.seals, made.news] and result.unplaced == 1


def test_a_quote_differing_from_the_email_only_in_marks_is_kept(sample_root, made):
    """Release 5.276 (decision 1358): curly marks, a dash for a comma, a full stop the email hasn't got."""
    data = valid(made)
    data["decisions"][0]["quote"] = "Let\u2019s keep running \u2014 on the old seals until Thursday"
    data["tasks"][0]["quote"] = "\u201cCan someone check the sling ratings by Friday.\u201d"
    assert dropped(sample_root, data) == []


def test_a_parked_task_is_open_and_a_discarded_one_isnt(sample_root, made):
    conn = sample_root[0]
    data = valid(made)
    data["emails"][0]["task"] = "T000003"  # a parked project
    assert dropped(sample_root, data) == []
    conn.execute("UPDATE tasks SET discarded = '2026-10-08 09:00:00' WHERE id = ?", (RIGGING,))
    conn.commit()
    data["emails"][0]["task"] = RIGGING
    assert ("emails", 0, "not-open") in dropped(sample_root, data)


def test_an_email_twice_keeps_the_first(sample_root, made):
    data = valid(made)
    data["emails"].append(dict(data["emails"][0], task=INSTALLATION))
    result = run(sample_root, data)
    assert [(d.part, d.index, d.reason) for d in result.dropped] == [("emails", 3, "duplicate")]
    assert result.emails[0].task == RIGGING


def test_the_quote_is_found_across_line_breaks_and_spacing_and_case(sample_root, made):
    data = valid(made)
    for quote in ("the crane is booked for Tuesday", "THE CRANE   is booked\nfor tuesday.", "Thanks, the crane"):
        data["emails"][0]["quote"] = quote
        assert dropped(sample_root, data) == [], quote


@pytest.mark.parametrize("change, reason", [
    (lambda d, m: d | {"capture": m.filed}, "not-in-file"),
    (lambda d, m: d | {"by": "Dana"}, "unknown-person"),
    (lambda d, m: d | {"task": SEAL_ORDER}, "not-open"),
    (lambda d, m: d | {"task": "T999999"}, "unknown-task"),
    (lambda d, m: d | {"decision": "y" * 201}, "too-long"),
    (lambda d, m: d | {"quote": "keep running on the new seals"}, "quote-not-found"),
    (lambda d, m: d | {"quote": "the crane is booked for Tuesday"}, "quote-not-found"),  # another email's words
    (lambda d, m: d | {"who": "Priya"}, "unknown-key"),
    (lambda d, m: d | {"decision": "See www.example.com"}, "address"),
])
def test_a_decision_that_fails_is_dropped(sample_root, made, change, reason):
    data = valid(made)
    data["decisions"][0] = change(data["decisions"][0], made)
    assert dropped(sample_root, data) == [("decisions", 0, reason)]


def test_a_decision_on_an_email_the_file_dropped_is_dropped(sample_root, made):
    data = valid(made)
    data["emails"][1]["confidence"] = "maybe"
    assert dropped(sample_root, data) == [("emails", 1, "bad-confidence"), ("decisions", 0, "not-in-file"),
                                          ("tasks", 1, "not-in-file")]


def test_a_decision_by_nobody_or_by_an_alias(sample_root, made):
    data = valid(made)
    for by, person in (("", None), ("  priya   shah ", "P002"), ("PS", "P002")):
        data["decisions"][0]["by"] = by
        assert run(sample_root, data).decisions[0].by_person == person


@pytest.mark.parametrize("change, reason", [
    (lambda t, m: t | {"capture": "C999999"}, "not-in-file"),
    (lambda t, m: t | {"task": "T000005"}, "not-open"),
    (lambda t, m: t | {"title": ""}, "missing-field"),
    (lambda t, m: t | {"title": "z" * 201}, "too-long"),
    (lambda t, m: t | {"who": "Dana"}, "unknown-person"),
    (lambda t, m: t | {"due": "Friday"}, "bad-date"),
    (lambda t, m: t | {"due": "2026-02-30"}, "bad-date"),
    (lambda t, m: t | {"due": "2026-10-09T12:00"}, "bad-date"),
    (lambda t, m: t | {"kind": "reminder"}, "bad-kind"),
    (lambda t, m: t | {"quote": "Can someone check the crane"}, "quote-not-found"),
    (lambda t, m: t | {"confidence": "sure"}, "unknown-key"),
    (lambda t, m: t | {"title": "Read file:sample"}, "address"),
])
def test_a_task_that_fails_is_dropped(sample_root, made, change, reason):
    data = valid(made)
    data["tasks"][0] = change(data["tasks"][0], made)
    assert dropped(sample_root, data) == [("tasks", 0, reason)]
    assert len(run(sample_root, data).tasks) == 1


def test_nothing_is_written_and_nothing_acted_on(sample_root, made):
    conn, root, _fs = sample_root
    before = {p: p.stat().st_mtime_ns for p in root.rglob("*") if p.is_file()}
    counts = "SELECT (SELECT COUNT(*) FROM tasks), (SELECT COUNT(*) FROM captures), (SELECT COUNT(*) FROM waits), "              "(SELECT COUNT(*) FROM task_pages)"
    rows = conn.execute(counts).fetchone()
    run(sample_root, valid(made))
    assert {p: p.stat().st_mtime_ns for p in root.rglob("*") if p.is_file()} == before
    assert conn.execute(counts).fetchone() == rows
    assert Model(conn).is_unfiled(Model(conn).captures[made.crane])


def test_the_report_is_counts_and_codes_only(sample_root, made):
    data = valid(made)
    data["tasks"][0]["due"] = "soon"
    lines = sort_file.report_lines(run(sample_root, data))
    assert lines == ["Emails kept: 3.",
                     "  To a task: 1 sure, 0 likely, 0 unsure.",
                     "  A new task: 0 sure, 1 likely, 0 unsure.",
                     "  Not work: 1 sure, 0 likely, 0 unsure.",
                     "  Not placed: 0.",
                     "Decisions kept: 1.",
                     "Tasks kept: 1 (0 tasks, 1 wait).",
                     "Dropped: 1 (1 task): bad-date 1.",
                     "Unfiled emails of its batch the file doesn't place: 0.",
                     "Nothing in the file was acted on."]


# ---- sort-check ----
@pytest.fixture
def set_up(sample_root):
    """The sample root with its settings saved, as ``init`` leaves one: what a command that reads docs.db needs."""
    _conn, root, fs = sample_root
    SETTINGS.save(fs, root)
    return root


def written(tmp_path, data: dict | str):
    """The file, as the sorter would write it in Copilot's folder (made up, outside the data root)."""
    path = tmp_path / "email-sort-2026-10-08-0742.json"
    path.write_text(data if isinstance(data, str) else json.dumps(data), encoding="utf-8")
    return path


def test_sort_check_prints_numbers_and_codes_only(set_up, made, tmp_path, capsys):
    root = set_up
    data = valid(made)
    data["emails"][0]["quote"] = "the crane is booked for Monday"
    code = main(["--data-root", str(root), "sort-check", str(written(tmp_path, data))])
    out = capsys.readouterr().out
    assert code == 0
    assert out.splitlines()[0] == "Emails kept: 2."
    assert "Dropped: 2 (1 email and 1 task): quote-not-found 1, not-in-file 1." in out
    said = ("capture", "task", "project", "new_task", "reason", "quote", "decision", "by", "title", "who", "due")
    words = {r[k] for r in data["emails"] + data["decisions"] + data["tasks"] for k in said if r.get(k)}
    assert not any(w in out for w in words)  # no ID, title, name, reason, quote or day
    assert not re.search(r"[CT]\d{6}", out) and "Priya" not in out and "crane" not in out.lower()
    assert set(re.sub(r"[\d,.():]", " ", out).split()) <= {
        "Emails", "kept", "To", "a", "task", "sure", "likely", "unsure", "A", "new", "Not", "work", "Decisions", "Tasks",
        "tasks", "wait", "waits", "Dropped", "email", "emails", "and", "decision", "decisions", "quote-not-found",
        "not-in-file", "Unfiled", "the", "file", "doesn't", "place", "placed", "Nothing", "in", "was", "acted", "on"}


def test_sort_check_fails_on_a_file_it_cant_use(set_up, made, tmp_path, capsys):
    root = set_up
    assert main(["--data-root", str(root), "sort-check", str(written(tmp_path, "{oops"))]) == 1
    assert capsys.readouterr().out == "The file can't be used: not-json.\nNothing in it was acted on.\n"
    assert main(["--data-root", str(root), "sort-check", str(tmp_path / "missing.json")]) == 1
    err = capsys.readouterr().err
    assert "Can't read" in err


def test_sort_check_leaves_docs_db_as_it_was(set_up, made, tmp_path):
    root = set_up
    db = root / "System" / "docs.db"
    stamp = db.stat().st_mtime_ns
    assert main(["--data-root", str(root), "sort-check", str(written(tmp_path, valid(made)))]) == 0
    assert db.stat().st_mtime_ns == stamp


def test_sort_check_counts_only_the_emails_of_the_batch_its_name_says(set_up, sample_root, made, tmp_path, capsys, monkeypatch):
    """Release 5.281's fixes: the emails left unplaced are counted in the file's batch only (its name's ``-b<NN>``, by the
    batches kept in docs.db), and the line is left out for a name that says no batch."""
    conn, root, fs = sample_root
    monkeypatch.setattr(unfiled_page, "BATCH_SIZE", 2)
    unfiled_page.write(Pages(Model(conn), date(2026, 10, 8), datetime(2026, 10, 8, 7, 30)), root, fs)
    first = unfiled_page.batch_captures(conn, 1)
    assert len(first) == 2 and len(unfiled_page.batch_captures(conn, 2) or []) == 1
    data = valid(made)
    for part in ("emails", "decisions", "tasks"):
        data[part] = [r for r in data[part] if r["capture"] == first[0]]
    path = tmp_path / "email-sort-2026-10-08-0742-b01.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    assert main(["--data-root", str(root), "sort-check", str(path)]) == 0
    assert "Unfiled emails of its batch the file doesn't place: 1." in capsys.readouterr().out
    assert main(["--data-root", str(root), "sort-check", str(written(tmp_path, data))]) == 0
    assert "doesn't place" not in capsys.readouterr().out
    assert sort_file.batch_number("email-sort-2026-10-08-0742-b07.json") == 7
    assert sort_file.batch_number("email-sort-2026-10-08-0742.json") is None


# ---- docrepo-sort-2 (release 5.281) ----
def test_the_first_format_is_still_read_alike(sample_root, made):
    """Decision 1353: the check takes docrepo-sort-1 too, as it was."""
    two = run(sample_root, valid(made))
    one = run(sample_root, valid(made) | {"format": "docrepo-sort-1"})
    assert sort_file.FORMAT == "docrepo-sort-2" and sort_file.FORMATS == ("docrepo-sort-1", "docrepo-sort-2")
    assert one.ok and one == two


def test_an_email_the_sorter_couldnt_place_is_said(sample_root, made):
    """Decision 1353: ``{"capture": …, "unplaced": true, "reason": …}`` is kept, as not placed, with no confidence or quote."""
    data = valid(made)
    data["emails"][2] = {"capture": made.news, "unplaced": True, "reason": "No thread or task it fits"}
    result = run(sample_root, data)
    assert result.dropped == [] and result.unplaced == 0  # it's named, so it isn't counted as left out
    news = result.emails[2]
    assert (news.kind, news.unplaced, news.reason, news.confidence, news.quote, news.task) == (
        "not placed", True, "No thread or task it fits", "", "", None)
    assert "  Not placed: 1." in sort_file.report_lines(result)


@pytest.mark.parametrize("change, reason", [
    (lambda e: e | {"task": RIGGING}, "bad-place"),
    (lambda e: e | {"not_work": True}, "bad-place"),
    (lambda e: e | {"project": REACTOR, "new_task": "Crane"}, "bad-place"),
    (lambda e: e | {"confidence": "unsure"}, "bad-field"),
    (lambda e: e | {"quote": "the canteen menu"}, "bad-field"),
    (lambda e: {k: v for k, v in e.items() if k != "reason"}, "missing-field"),
    (lambda e: e | {"reason": "x" * 201}, "too-long"),
    (lambda e: e | {"reason": "Kept at C:\\Sample\\news.msg"}, "address"),
    (lambda e: e | {"unplaced": "yes"}, "bad-field"),
])
def test_a_not_placed_line_with_more_or_less_is_dropped(sample_root, made, change, reason):
    data = valid(made)
    data["emails"][2] = change({"capture": made.news, "unplaced": True, "reason": "No thread or task it fits"})
    assert dropped(sample_root, data) == [("emails", 2, reason)]


def test_a_decision_from_an_email_not_placed_is_kept(sample_root, made):
    data = valid(made)
    data["emails"][1] = {"capture": made.seals, "unplaced": True, "reason": "Seals, but no task fits"}
    data["tasks"] = []
    result = run(sample_root, data)
    assert result.dropped == [] and [d.capture for d in result.decisions] == [made.seals]


@pytest.fixture
def before_closing(sample_root, made):
    """An unfiled email sent before the spare seal order closed (2026-09-28), one sent on that day, and the crane reply
    (sent 2026-10-07, after)."""
    early = capture(sample_root, email("Seal PO", "Tyler Nguyen", "The spare seal PO is placed today.", sent=datetime(2026, 9, 25, 10, 0)))
    same_day = capture(sample_root, email("Seal received", "Tyler Nguyen", "The spare seal came in this morning.",
                                          sent=datetime(2026, 9, 28, 8, 0)))
    return early, same_day


def placed_on(made, capture_id: str, task: str, quote: str) -> dict:
    return {"format": "docrepo-sort-2", "sorted_at": "2026-10-08T07:42",
            "emails": [{"capture": capture_id, "task": task, "confidence": "sure", "reason": "The seal order", "quote": quote}],
            "decisions": [], "tasks": []}


def test_a_closed_task_takes_an_email_sent_on_or_before_the_day_it_closed(sample_root, made, before_closing):
    """Decision 1355: an email's place may be a closed task when its email was sent on or before the day the task
    closed; one sent after is not-open, its words saying so."""
    early, same_day = before_closing
    m = Model(sample_root[0])
    assert m.task(SEAL_ORDER).state == "Closed" and m.task(SEAL_ORDER).closed[:10] == "2026-09-28"
    assert run(sample_root, placed_on(made, early, SEAL_ORDER, "the spare seal PO is placed")).dropped == []
    assert run(sample_root, placed_on(made, same_day, SEAL_ORDER, "the spare seal came in")).dropped == []
    late = run(sample_root, placed_on(made, made.crane, SEAL_ORDER, "the crane is booked"))
    assert [(d.reason, d.task) for d in late.dropped] == [("not-open", SEAL_ORDER)]
    assert sort_file.takes(m, SEAL_ORDER, early) and not sort_file.takes(m, SEAL_ORDER, made.crane)
    assert sort_file.reason_words("not-open", m, SEAL_ORDER, capture_id=made.crane) == (
        f"The task it named, {m.task(SEAL_ORDER).title}, closed before the email was sent.")
    # Sent on or before the day it closed (a new task under it, say, which needs it open): only "is closed".
    assert sort_file.reason_words("not-open", m, SEAL_ORDER, capture_id=early) == (
        f"The task it named, {m.task(SEAL_ORDER).title}, is closed.")
    assert sort_file.reason_words("not-open", None, SEAL_ORDER, capture_id=made.crane) == "The task it named is closed."
    assert sort_file.reason_words("not-open", m, SEAL_ORDER) == f"The task it named, {m.task(SEAL_ORDER).title}, is closed."


def test_the_newest_email_decides_a_closed_task(sample_root, made, before_closing):
    """Release 5.285 (decision 1373): a capture of two emails, the first sent before the spare seal order closed
    (2026-09-28) and the newest after it, is no longer taken onto it, its words saying the task closed before the email
    was sent; with both sent on or before that day, it is."""
    after = capture(sample_root, email("Seal PO", "Tyler Nguyen", "The spare seal PO is placed today.", sent=datetime(2026, 9, 25, 10, 0)),
                    email("RE: Seal PO", "Tyler Nguyen", "The spare seal invoice is paid.", sent=datetime(2026, 10, 1, 9, 0)))
    both = capture(sample_root, email("Seal PO", "Tyler Nguyen", "The spare seal PO is placed today.", sent=datetime(2026, 9, 25, 10, 0)),
                   email("RE: Seal PO", "Tyler Nguyen", "The spare seal came in this morning.", sent=datetime(2026, 9, 28, 8, 0)))
    m = Model(sample_root[0])
    assert follow.newest_sent(m.captures[after])[:10] == "2026-10-01" and follow.newest_sent(m.captures[both])[:10] == "2026-09-28"
    assert unfiled_page.sent_of(m.captures[after])[:10] == "2026-09-25"  # what the list shows stays the first email's
    late = run(sample_root, placed_on(made, after, SEAL_ORDER, "the spare seal PO is placed"))
    assert [(d.reason, d.task, d.capture) for d in late.dropped] == [("not-open", SEAL_ORDER, after)]
    assert sort_file.reason_words("not-open", m, SEAL_ORDER, capture_id=after) == (
        f"The task it named, {m.task(SEAL_ORDER).title}, closed before the email was sent.")
    assert run(sample_root, placed_on(made, both, SEAL_ORDER, "the spare seal came in")).dropped == []
    assert not sort_file.takes(m, SEAL_ORDER, after) and sort_file.takes(m, SEAL_ORDER, both)
    assert sort_file.takes(m, REACTOR, after)  # an open task takes it whatever its date


def test_a_decision_may_name_a_closed_task_by_its_emails_date_and_a_task_still_needs_it_open(sample_root, made, before_closing):
    """Release 5.285 (decision 1374, amending 1355): a decision may name a closed task when its email was sent on or
    before the day the task closed, as the email's place may; a task (and a new task's project) still needs it open."""
    early, same_day = before_closing
    data = placed_on(made, early, SEAL_ORDER, "the spare seal PO is placed")
    data["decisions"] = [{"capture": early, "task": SEAL_ORDER, "decision": "PO placed", "by": "", "quote": "PO is placed"}]
    data["tasks"] = [{"capture": early, "task": SEAL_ORDER, "title": "Follow up the PO", "who": "", "due": "", "kind": "task",
                      "quote": "PO is placed"}]
    result = run(sample_root, data)
    assert [(d.part, d.index, d.reason) for d in result.dropped] == [("tasks", 0, "not-open")]
    assert [(d.capture, d.task, d.decision) for d in result.decisions] == [(early, SEAL_ORDER, "PO placed")]
    data = placed_on(made, same_day, SEAL_ORDER, "the spare seal came in")
    data["decisions"] = [{"capture": same_day, "task": SEAL_ORDER, "decision": "Seal received", "by": "", "quote": "came in this morning"}]
    assert run(sample_root, data).dropped == []  # the closing day itself


def test_a_decision_on_a_task_closed_before_its_email_was_sent_is_dropped(sample_root, made):
    """Decision 1374: the crane reply (sent 2026-10-07) came after the spare seal order closed (2026-09-28), so a decision
    from it naming that task is not-open, and its words say the task closed before the email was sent."""
    data = valid(made)
    data["decisions"] = [{"capture": made.crane, "task": SEAL_ORDER, "decision": "Crane booked for Tuesday", "by": "",
                          "quote": "the crane is booked for Tuesday"}]
    result = run(sample_root, data)
    assert [(d.part, d.index, d.reason, d.capture, d.task) for d in result.dropped] == [("decisions", 0, "not-open", made.crane, SEAL_ORDER)]
    m = Model(sample_root[0])
    assert sort_file.reason_words("not-open", m, SEAL_ORDER, capture_id=made.crane) == (
        f"The task it named, {m.task(SEAL_ORDER).title}, closed before the email was sent.")


def test_a_discarded_task_never_takes_an_email(sample_root, made, before_closing):
    conn = sample_root[0]
    early, _ = before_closing
    conn.execute("UPDATE tasks SET discarded = '2026-10-08 09:00:00' WHERE id = ?", (SEAL_ORDER,))
    conn.commit()
    assert dropped(sample_root, placed_on(made, early, SEAL_ORDER, "the spare seal PO is placed")) == [("emails", 0, "not-open")]


@pytest.fixture
def old(sample_root, made):
    """An unfiled email sent 2026-09-07, 31 days before the file's sorted_at (2026-10-08): old; and one sent 2026-09-08,
    30 days before: not old."""
    old_one = capture(sample_root, email("Rigging quote", "Mike Ortiz", "Please book the rigging crew for the lift.",
                                         sent=datetime(2026, 9, 7, 9, 0)))
    edge = capture(sample_root, email("Rigging crew", "Mike Ortiz", "Please confirm the rigging crew for the lift.",
                                      sent=datetime(2026, 9, 8, 9, 0)))
    return old_one, edge


def test_old_email_is_placed_and_its_decisions_kept_but_no_task_from_it(sample_root, made, old):
    """Decision 1356: more than 30 days before sorted_at, a new task, a task or a wait from it is too-old."""
    old_one, edge = old
    m = Model(sample_root[0])
    assert sort_file.is_old(m.captures[old_one], "2026-10-08T07:42") and not sort_file.is_old(m.captures[edge], "2026-10-08T07:42")
    data = {"format": "docrepo-sort-2", "sorted_at": "2026-10-08T07:42",
            "emails": [{"capture": old_one, "task": RIGGING, "confidence": "likely", "reason": "The lift", "quote": "book the rigging crew"},
                       {"capture": edge, "project": REACTOR, "new_task": "Rigging crew", "confidence": "likely", "reason": "The lift",
                        "quote": "confirm the rigging crew"}],
            "decisions": [{"capture": old_one, "task": RIGGING, "decision": "Book the crew", "by": "", "quote": "book the rigging crew"}],
            "tasks": [{"capture": old_one, "task": RIGGING, "title": "Book the crew", "who": "", "due": "", "kind": "task",
                       "quote": "book the rigging crew"},
                      {"capture": old_one, "task": RIGGING, "title": "Mike to book the crew", "who": "Mike Ortiz", "due": "", "kind": "wait",
                       "quote": "book the rigging crew"},
                      {"capture": edge, "task": RIGGING, "title": "Confirm the crew", "who": "", "due": "", "kind": "task",
                       "quote": "confirm the rigging crew"}]}
    result = run(sample_root, data)
    assert [(d.part, d.index, d.reason) for d in result.dropped] == [("tasks", 0, "too-old"), ("tasks", 1, "too-old")]
    assert [e.capture for e in result.emails] == [old_one, edge] and len(result.decisions) == 1
    assert [t.capture for t in result.tasks] == [edge]
    data["emails"][0] = {"capture": old_one, "project": REACTOR, "new_task": "Rigging crew", "confidence": "likely", "reason": "The lift",
                         "quote": "book the rigging crew"}
    assert ("emails", 0, "too-old") in dropped(sample_root, data)
    assert sort_file.reason_words("too-old").startswith("Its email is more than 30 days old")


def test_the_newest_email_decides_old_and_a_closed_tasks_decision_is_kept_for_old_email(sample_root, made):
    """Release 5.285 (decision 1373): a capture whose first email was sent 40 days before sorted_at and its newest 5 days
    before isn't old, so a task from it is kept; an old email's decision on a closed task it was sent before is kept too
    (decision 1374, old or not)."""
    thread = capture(sample_root, email("Rigging quote", "Mike Ortiz", "Please book the rigging crew for the lift.",
                                        sent=datetime(2026, 8, 29, 9, 0)),
                     email("RE: Rigging quote", "Mike Ortiz", "Please confirm the rigging crew for the lift.",
                           sent=datetime(2026, 10, 3, 9, 0)))
    seal = capture(sample_root, email("Seal PO", "Tyler Nguyen", "The spare seal PO is placed today.", sent=datetime(2026, 8, 20, 10, 0)))
    m = Model(sample_root[0])
    assert unfiled_page.sent_of(m.captures[thread])[:10] == "2026-08-29" and unfiled_page.age_of(m.captures[thread])[:10] == "2026-10-03"
    assert not sort_file.is_old(m.captures[thread], "2026-10-08T07:42") and sort_file.is_old(m.captures[seal], "2026-10-08T07:42")
    data = {"format": "docrepo-sort-2", "sorted_at": "2026-10-08T07:42",
            "emails": [{"capture": thread, "task": RIGGING, "confidence": "likely", "reason": "The lift", "quote": "confirm the rigging crew"},
                       {"capture": seal, "task": SEAL_ORDER, "confidence": "sure", "reason": "The seal order", "quote": "the spare seal PO"}],
            "decisions": [{"capture": seal, "task": SEAL_ORDER, "decision": "Spare seal ordered", "by": "", "quote": "PO is placed"}],
            "tasks": [{"capture": thread, "task": RIGGING, "title": "Confirm the crew", "who": "", "due": "", "kind": "task",
                       "quote": "confirm the rigging crew"}]}
    result = run(sample_root, data)
    assert result.dropped == []
    assert [t.capture for t in result.tasks] == [thread] and [(d.capture, d.task) for d in result.decisions] == [(seal, SEAL_ORDER)]


def test_old_is_counted_to_docrepos_own_time_when_the_file_says_a_later_day(sample_root, made, old):
    """Release 5.281's fixes: an email's age is counted to the earlier of the file's sorted_at and DocRepo's own time when
    it found the file, so a sorted_at the sorter copied from a later day can't make every email old."""
    _old_one, edge = old
    conn, root, _fs = sample_root
    data = {"format": "docrepo-sort-2", "sorted_at": "2027-03-01T07:42",
            "emails": [{"capture": edge, "project": REACTOR, "new_task": "Rigging crew", "confidence": "likely", "reason": "The lift",
                        "quote": "confirm the rigging crew"}],
            "decisions": [], "tasks": []}
    m = Model(conn)
    assert [d.reason for d in sort_file.check(m, root, json.dumps(data)).dropped] == ["too-old"]  # sorted_at alone
    assert sort_file.check(m, root, json.dumps(data), found_at=datetime(2026, 10, 8, 7, 45)).dropped == []
    assert sort_file.old_from("2027-03-01T07:42", datetime(2026, 10, 8, 7, 45)) == date(2026, 10, 8)
    assert sort_file.old_from("2026-10-01T07:42", datetime(2026, 10, 8, 7, 45)) == date(2026, 10, 1)  # the earlier
    assert sort_file.old_from("2026-10-01T07:42", None) == date(2026, 10, 1)
