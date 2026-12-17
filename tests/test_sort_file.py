"""The sort file's check, and ``sort-check`` (release 5.263, the sorter's side; the design workspace's
``docs/mods/email-intake-plan.md``, decisions 1202 and 1203): the file's format, each email's place, each decision and
task, every record checked against DocRepo's records and the email's own words, and a record that fails dropped and
counted by reason while the rest are kept. Nothing in the file is acted on, and the command prints counts only. Every
email, name and ID here is made up."""
from __future__ import annotations

import copy
import json
import re

import pytest

from docrepo import sort_file
from docrepo.cli import main
from docrepo.model import Model
from unfiled_emails import INSTALLATION, REACTOR, RIGGING, SEAL_ORDER, SETTINGS, make


@pytest.fixture
def made(sample_root):
    return make(sample_root)


def valid(made) -> dict:
    """A sort file that passes whole: each of the three unfiled emails placed (a task, a new task, not work), one
    decision and two tasks."""
    return {
        "format": "docrepo-sort-1",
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
    conn, root, _fs = sample_root
    text = data if isinstance(data, str) else json.dumps(data)
    return sort_file.check(Model(conn), root, text)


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
    (lambda d: d | {"format": "docrepo-sort-2"}, "wrong-format"),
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
                     "Decisions kept: 1.",
                     "Tasks kept: 1 (0 tasks, 1 wait).",
                     "Dropped: 1 (1 task): bad-date 1.",
                     "Unfiled emails the file doesn't place: 0.",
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
        "not-in-file", "Unfiled", "the", "file", "doesn't", "place", "Nothing", "in", "was", "acted", "on"}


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
