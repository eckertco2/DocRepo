"""The generated pages' indexes and reach (release 5.305, the design workspace's ``docs/mods/speed-plan.md``, decision
1487): a task's tagged labels, decisions and meetings looked up in indexes built once per Model rather than worked out
by a pass over everything for each task, equal to what that pass gave; and a change writing only the pages every write
makes that it can reach. Over a made-up project (``notes_example``) with lines moved, a document held and tagged labels."""
from __future__ import annotations

from collections import Counter
from datetime import datetime, timedelta

import pytest

from docrepo import decisions, edits, meeting_rows, notes_page, pages, project_page, tagged, unfiled_page
from docrepo.model import Model
from docrepo.tagged import natural, task_text
from notes_example import SETTINGS, build

AT = datetime(2026, 11, 13, 9, 15)


# ---- the per-task passes as they were before release 5.305, kept here only to compare with ----
def _old_task_tags(model, task_id):
    tg = model.tagged
    if not tg:
        return []
    counts: Counter[int] = Counter()
    for h in tg.finder().find(task_text(model.task(task_id), model)):
        counts[h.label] += 1
    items = [("page", task_id)]
    for c in model.notes_of(task_id):
        items.append(("capture", c.id))
        items += [("document", d) for d in c.document_ids]
    items += [("document", d) for d in model.documents if task_id in model.document_holders(d)]
    items = list(dict.fromkeys(items))
    tg.read_items(items)
    for kind, item_id in items:
        for lb, m in tg.item(kind, item_id):
            counts[lb.id] += m.n if m else 1
    return sorted(((tg.labels[i], n) for i, n in counts.items() if i in tg.labels), key=lambda x: (-x[1], natural(x[0].label)))


def _old_of_tasks(model, task_ids, content_of=None):
    order = {t: i for i, t in enumerate(dict.fromkeys(task_ids)) if t in model.tasks and not model.tasks[t].discarded}
    out = []
    for c in model.captures.values():
        if decisions.is_decision(c):
            here = sorted((t for t in decisions._live_tasks(model, c) if t in order), key=order.__getitem__)
            if here:
                out.append(decisions.decision(model, c, here[0], content_of))
    return decisions._newest_first(out)


def _old_every(model, content_of=None):
    out = []
    for c in model.captures.values():
        if decisions.is_decision(c):
            ts = decisions._live_tasks(model, c)
            if ts:
                out.append(decisions.decision(model, c, ts[0], content_of))
    return decisions._newest_first(out)


def _old_rows(model, task_id, stop_at_projects=False):
    MeetingRow, Touch = meeting_rows.MeetingRow, meeting_rows.Touch
    scope = [x for x in model.scope_ids(task_id, "descendants", stop_at_projects) if x in model.tasks and not model.tasks[x].discarded]
    in_scope = set(scope)
    found = {}

    def row(meeting):
        if meeting not in found:
            found[meeting] = MeetingRow(meeting, "")
        return found[meeting]

    for x in scope:
        if x != task_id and model.tasks[x].meeting:
            row(x).under = True
    for c in model.captures.values():
        if c.discarded or not c.from_notes or c.item not in ("task", "note", "update", "decision"):
            continue
        target = meeting_rows.item_task(c)
        if target not in in_scope:
            continue
        meeting = meeting_rows.meeting_of(model, c.from_notes)
        if meeting is None or meeting == task_id or (target == meeting and c.item == "task"):
            continue
        row(meeting).touches.append(Touch(target, "made" if c.item == "task" else c.item, c.id))
    for meeting, body in model.pages.items():
        t = model.tasks.get(meeting)
        if t is None or not t.meeting or t.discarded or meeting == task_id:
            continue
        for x in notes_page.lines_of(body):
            pair = notes_page.pair_of(x.ref) if x.kind == "pointer" else None
            if pair and pair[0] in in_scope and pair[1].startswith("M"):
                span = notes_page.moved_block(model.pages.get(pair[0], ""), pair[1])
                lines = model.pages.get(pair[0], "").split("\n")[span[0] + 1:span[1]] if span else []
                row(meeting).touches.append(Touch(pair[0], "moved", "", sum(1 for y in lines if y.strip())))
    for c in model.captures.values():
        if c.item == "notes" and not c.discarded and c.task in found:
            found[c.task].notes.append(c.id)
    for r in found.values():
        r.notes.sort(key=lambda n: model.captures[n].saved)
        t = model.tasks[r.meeting]
        r.day = (model.captures[r.notes[0]].saved[:10] if r.notes else (t.start or t.due or t.created or "")[:10])
        r.touches.sort(key=lambda x: (meeting_rows.KINDS.index(x.kind), model.captures[x.capture].saved if x.capture in model.captures else ""))
    return sorted(found.values(), key=lambda r: (r.day, model.tasks[r.meeting].title.lower()), reverse=True)


@pytest.fixture
def ex(sample_root):
    conn, root, fs = sample_root
    out = build(conn, root, fs)
    raw = notes_page.get(conn, out.kickoff).split("\n")
    start = next(i for i, x in enumerate(raw) if x.startswith("Shutdown window"))
    edits.move_lines(conn, root, fs, out.kickoff, start, start + 2, out.fill, AT, expect=raw[start:start + 2])  # a pointer line
    tagged.add_label(conn, "TIC-2216", AT, "Jacket temperature")
    return out


def test_each_index_gives_what_the_pass_over_everything_gave_for_every_task(sample_root, ex):
    m = Model(sample_root[0])
    assert any(m.document_holders(d) for d in m.documents) and any(decisions.is_decision(c) for c in m.captures.values())
    moved = [r for t in m.tasks for r in _old_rows(m, t) if any(x.kind == "moved" for x in r.touches)]
    assert moved, "the example has lines moved from a meeting's page"
    for t in m.tasks:
        assert tagged.task_tags(m, t) == _old_task_tags(m, t), t
        assert decisions.of_tasks(m, [t, *m.descendants_of(t)]) == _old_of_tasks(m, [t, *m.descendants_of(t)]), t
        for stop in (False, True):
            assert meeting_rows.rows(m, t, stop) == _old_rows(m, t, stop), (t, stop)
    every = list(m.tasks)
    assert decisions.of_tasks(m, every) == _old_of_tasks(m, every)
    assert decisions.of_tasks(m, list(reversed(every))) == _old_of_tasks(m, list(reversed(every)))  # named by the first given
    assert decisions.every(m) == _old_every(m)


def test_each_index_is_built_once_per_model_and_not_shared_with_another(sample_root, ex, monkeypatch):
    m = Model(sample_root[0])
    passes = Counter()
    real = notes_page.lines_of
    monkeypatch.setattr(notes_page, "lines_of", lambda body: passes.update(["page"]) or real(body))
    for t in m.tasks:
        meeting_rows.rows(m, t)
    first = passes["page"]
    for t in m.tasks:
        meeting_rows.rows(m, t)
    assert first and passes["page"] == first  # the second round read no page again
    assert Model(sample_root[0]).__dict__.get("_memo") is None  # a new Model starts with none


def test_a_model_brought_up_to_date_works_its_indexes_out_again(sample_root, ex):
    conn = sample_root[0]
    before = Model(conn)
    meeting_rows.rows(before, ex.fill)
    assert "meeting_rows.index" in before.__dict__["_memo"]
    after = edits.model_after(before, conn, pages={ex.fill: before.pages[ex.fill]})
    assert "_memo" not in after.__dict__ and "meeting_rows.index" in before.__dict__["_memo"]


def test_a_save_builds_the_tag_finder_once_with_no_glossary_version(sample_root, ex, monkeypatch):
    conn, root, fs = sample_root
    conn.execute("DELETE FROM app_state WHERE key = ?", (tagged.VERSION_KEY,))  # labels with no version, as the scale root has
    conn.commit()
    built = []
    real = tagged.Finder.__init__
    monkeypatch.setattr(tagged.Finder, "__init__", lambda self, *a, **k: built.append(1) or real(self, *a, **k))
    m = Model(conn)
    body = m.pages.get(ex.fill, "") + "\nTIC-2216 is reading high"
    edits.save_page(conn, root, fs, ex.fill, body, AT, m)
    assert len(built) == 1
    after = Model(conn)
    assert tagged.task_tags(after, ex.fill) == _old_task_tags(after, ex.fill)


def test_the_unversioned_glossary_is_read_again_after_any_write(sample_root):
    conn = sample_root[0]
    tagged.add_label(conn, "PT-101", AT, "Suction pressure")
    conn.execute("DELETE FROM app_state WHERE key = ?", (tagged.VERSION_KEY,))
    conn.commit()
    first = tagged.load(conn)
    assert tagged.load(conn)._kept is first._kept  # nothing written between: read once
    conn.execute("INSERT INTO tagged_labels (label, key, status, came, added) VALUES ('PT-102', 'PT102', 'glossary', 'hand', ?)",
                 (AT.isoformat(),))
    conn.commit()
    again = tagged.load(conn)
    assert again._kept is not first._kept and "PT-102" in {lb.label for lb in again.labels.values()}
    conn.execute("BEGIN")
    conn.execute("INSERT INTO tagged_labels (label, key, status, came, added) VALUES ('PT-103', 'PT103', 'glossary', 'hand', ?)",
                 (AT.isoformat(),))
    inside = tagged.load(conn)
    conn.execute("ROLLBACK")
    assert "PT-103" in {lb.label for lb in inside.labels.values()}
    assert "PT-103" not in {lb.label for lb in tagged.load(conn).labels.values()}  # what a rollback took back isn't kept


# ---- what a change reaches of the pages every write makes ----
@pytest.fixture
def built(sample_root, ex, monkeypatch):
    """The pages every write makes, counted as each is made."""
    made = Counter()
    for mod, name in ((project_page, "projects_page"), (unfiled_page, "write"), (pages, "write_tagged_page"),
                      (pages, "write_stock_page")):
        real = getattr(mod, name)
        monkeypatch.setattr(mod, name, lambda *a, _real=real, _name=name, **k: made.update([_name]) or _real(*a, **k))
    from docrepo import file_cards, meeting_page
    for mod, name in ((meeting_page, "write_more"), (file_cards, "write_cards")):
        real = getattr(mod, name)
        monkeypatch.setattr(mod, name, lambda *a, _real=real, _name=name, **k: made.update([_name]) or _real(*a, **k))
    contents = Counter()
    real_contents = pages.Pages.contents_page
    monkeypatch.setattr(pages.Pages, "contents_page", lambda self: contents.update(["Contents.md"]) or real_contents(self))
    return made, contents


def test_a_today_change_with_no_task_makes_only_contents(sample_root, ex, built):
    conn, root, fs = sample_root
    made, contents = built
    out = edits.add_to_today(conn, root, fs, None, "Ring the vendor", AT)
    assert not made and contents["Contents.md"] == 1
    assert "Ring the vendor" in (root / "Contents.md").read_text(encoding="utf-8")
    note = next(a for a in out.model.today_items() if not a.subject)
    edits.close_today_item(conn, root, fs, note.id, "Done", AT + timedelta(minutes=1), out.model)
    assert not made and contents["Contents.md"] == 2


def test_a_today_change_on_a_task_in_a_project_makes_the_projects_page_too(sample_root, ex, built):
    conn, root, fs = sample_root
    made, _contents = built
    m = Model(conn)
    assert m.projects_of(ex.fill)
    edits.add_to_today(conn, root, fs, ex.fill, "", AT, m)
    assert made == Counter(projects_page=1, write_more=1)  # its meetings' pages, but no unfiled list, card, tag or stock page


def test_a_today_change_outside_any_project_leaves_the_projects_page(sample_root, ex, built):
    conn, root, fs = sample_root
    made, _contents = built
    m = Model(conn)
    alone = next(t.id for t in m.tasks.values() if not m.projects_of(t.id) and not m.is_project(t.id) and not t.discarded
                 and not t.collection and t.state != "Closed" and not any(m.projects_of(x) for x in m.descendants_of(t.id))
                 and not any(m.is_project(x) for x in m.descendants_of(t.id)))
    edits.add_to_today(conn, root, fs, alone, "", AT, m)
    assert "projects_page" not in made and "write" not in made and "write_tagged_page" not in made


def test_any_other_change_makes_every_page_but_the_projects_page_it_can_t_reach(sample_root, ex, built):
    conn, root, fs = sample_root
    made, _contents = built
    m = Model(conn)
    edits.set_states(conn, root, fs, SETTINGS, {ex.fill: "In progress"}, AT, m)
    assert made == Counter(projects_page=1, write=1, write_more=1, write_cards=1, write_tagged_page=1, write_stock_page=1)
    made.clear()
    alone = next(t.id for t in m.tasks.values() if not m.projects_of(t.id) and not m.is_project(t.id) and not t.discarded
                 and not t.collection and t.state in ("Not started", "In progress") and not any(m.is_project(x) for x in m.descendants_of(t.id)))
    state = "In progress" if m.task(alone).state == "Not started" else "Not started"
    edits.set_states(conn, root, fs, SETTINGS, {alone: state}, AT, Model(conn))
    assert "projects_page" not in made and made["write"] == 1 and made["write_stock_page"] == 1


def test_a_project_unmarked_still_reaches_the_projects_page(sample_root, ex):
    m = Model(sample_root[0])
    reach = pages.reach_of([ex.project], None, m)
    assert reach.projects and not reach.today_only
    assert not pages.reach_of([], m, m).projects


def test_a_write_with_no_reach_makes_every_page_as_before(sample_root, ex, built):
    conn, root, fs = sample_root
    made, _contents = built
    m = Model(conn)
    pages.write_pages(m, root, fs, AT.date(), AT, [], reach=None)
    assert made == Counter(projects_page=1, write=1, write_more=1, write_cards=1, write_tagged_page=1, write_stock_page=1)
    made.clear()
    pages.write_pages(m, root, fs, AT.date(), AT, None, reach=pages.Reach(projects=False, today_only=True))  # a whole write makes all
    assert made["projects_page"] == 1 and made["write"] == 1


# ---- a file's write: fewer calls to the file system, every refusal as it was (release 5.305) ----
def _count_calls(monkeypatch) -> Counter:
    import ntpath
    import os

    calls: Counter[str] = Counter()
    for mod, name in ((os, "stat"), (os, "lstat"), (os, "mkdir"), (os, "open"), (os, "replace"), (os, "readlink"),
                      (ntpath, "_getfinalpathname")):
        if hasattr(mod, name):
            real = getattr(mod, name)
            monkeypatch.setattr(mod, name, lambda *a, _real=real, _name=name, **k: calls.update([_name]) or _real(*a, **k))
    return calls


def test_a_page_rewritten_costs_four_calls_to_the_file_system(data_root, monkeypatch):
    from docrepo.safe_fs import SafeFS

    fs = SafeFS([data_root])
    target = data_root / "Tasks" / "T000001" / "Task.md"
    fs.write_text(target, "first")
    calls = _count_calls(monkeypatch)
    fs.write_text(target, "second")
    # its real path (one look), the temporary file opened, and the replace; the folder and the root not resolved or made again
    assert sum(calls.values()) <= 4, calls
    assert calls["mkdir"] == 0 and calls["replace"] == 1
    assert target.read_text(encoding="utf-8") == "second"


def test_a_folder_taken_away_outside_docrepo_is_made_again(data_root):
    import shutil

    from docrepo.safe_fs import SafeFS

    fs = SafeFS([data_root])
    fs.write_text(data_root / "Views" / "a.md", "x")
    fs.append_text(data_root / "Logs" / "a.log", "x\n")
    shutil.rmtree(data_root / "Views")
    shutil.rmtree(data_root / "Logs")
    assert fs.write_text(data_root / "Views" / "b.md", "y").read_text(encoding="utf-8") == "y"
    assert fs.append_text(data_root / "Logs" / "a.log", "y\n").read_text(encoding="utf-8") == "y\n"
    shutil.rmtree(data_root / "Views")
    assert fs.write_picture(data_root / "Views" / "p.png", b"png").read_bytes() == b"png"


def test_a_folder_made_before_and_swapped_for_a_junction_outside_is_still_refused(data_root, tmp_path):
    import os

    from docrepo.safe_fs import SafeFS, WriteRefused

    winapi = pytest.importorskip("_winapi")
    fs = SafeFS([data_root])
    fs.write_text(data_root / "sneaky" / "a.md", "x")
    os.unlink(data_root / "sneaky" / "a.md")
    os.rmdir(data_root / "sneaky")
    outside = tmp_path / "outside"
    outside.mkdir()
    winapi.CreateJunction(str(outside), str(data_root / "sneaky"))
    for write in (lambda: fs.write_text(data_root / "sneaky" / "b.md", "x"), lambda: fs.append_text(data_root / "sneaky" / "b.log", "x"),
                  lambda: fs.write_copy(data_root / "sneaky" / "b.msg", b"x")):
        with pytest.raises(WriteRefused):
            write()
    assert not any(outside.iterdir())


def test_a_root_made_after_its_safe_fs_is_resolved_once_it_s_there(tmp_path):
    from docrepo.safe_fs import SafeFS, WriteRefused

    root = tmp_path / "Later"
    fs = SafeFS([root])
    with pytest.raises(WriteRefused):
        fs.write_text(tmp_path / "elsewhere.md", "x")
    assert fs.write_text(root / "a.md", "x").read_text(encoding="utf-8") == "x"
    assert fs.write_text(root / "Sub" / "b.md", "y").read_text(encoding="utf-8") == "y"
