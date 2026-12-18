"""Release 5.293 (task lines on the notes page; the design workspace's ``docs/mods/task-lines-plan.md``, decisions 1411 to
1419): in All notes, with Show what DocRepo added off, a follow-up's own line is one line, its circle, its words in a faint
blue as its task's link and the rest as typed, the people taken off, its sub-bullets under it; with it on, as before. No Qt:
``Pages`` makes the HTML. Over the notes example's project (``notes_example``, its meetings in the project) and a project
whose follow-ups were made in a meeting outside it, as the task lines survey's root has it. Every name and line is made up."""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, datetime

import pytest

from docrepo import all_notes, colours, detail, edits, notes_page
from docrepo.captures import read_content
from docrepo.detail import Pages, PageState
from docrepo.model import Model
from docrepo.save import CaptureDraft, NewTaskFields, save_capture
from notes_example import SETTINGS
from notes_example import build as notes_build

TODAY = date(2026, 11, 12)
BY_DAY = PageState(notes_group="day", notes_weeks=0)
ONE_TO_ONE = "\n".join([
    "Priya is back from the plant visit.",
    "#Line 2 coating trial",
    "@Priya Shah Book the trial slot with planning. Target 13 Oct.",
    "@Priya Shah Schedule a walkthrough with Tom and Mike, Target EOW. Do this after your meeting with the vendor, see if "
    "Mike can join the walkthrough.",
    "@Priya Shah @Tom Becker Send out the change request form. Target 20 Oct.",
    "",
    "- @Tom Becker Order the sample panels from the vendor. Target 16 Oct.",
    "  - two at the slow line speed, two at the usual one",
    "  - ask for the gloss readings to come with them",
])


@dataclass
class Trial:
    project: str
    meeting: str
    slot: str
    walk: str
    form: str
    panels: str


@pytest.fixture
def trial(sample_root) -> Trial:
    """A project, and a one-to-one outside it whose notes make four follow-ups under it by a #task heading; the change
    request form already sent (Closed)."""
    conn, root, fs = sample_root

    def save(draft: CaptureDraft, at: datetime):
        return save_capture(conn, root, fs, SETTINGS, draft, at)

    project = save(CaptureDraft(content="Line 2 coating trial", types={"new_task"}, new_task=NewTaskFields(title="Line 2 coating trial")),
                   datetime(2026, 9, 28, 8, 0)).created_task
    conn.execute("UPDATE tasks SET project = 1 WHERE id = ?", (project,))
    ones = save(CaptureDraft(content="One-to-ones", types={"new_task"}, new_task=NewTaskFields(title="One-to-ones")),
                datetime(2026, 9, 28, 8, 5)).created_task
    meet = save(CaptureDraft(content=ONE_TO_ONE, task=ones, meeting=True, meeting_name="Weekly with Priya",
                             refs={"#line 2 coating trial": project}), datetime(2026, 11, 9, 10, 0))
    m = Model(conn)
    made = {m.tasks[t].title: t for c in meet.items if (t := m.captures[c].created_task)}
    form = made["Send out the change request form"]
    edits.set_states(conn, root, fs, SETTINGS, {form: "Closed"}, datetime(2026, 11, 10, 16, 0))
    return Trial(project, meet.meeting, made["Book the trial slot with planning"], made["Schedule a walkthrough with Tom and Mike"],
                 form, made["Order the sample panels from the vendor"])


def pages_of(sample_root, quiet: bool = True) -> Pages:
    conn, root, _fs = sample_root
    m = Model(conn)
    return Pages(m, TODAY, lambda cid: (read_content(root, m.captures[cid]) or "") if cid in m.captures else "", SETTINGS.me, conn,
                 hints=False, quiet=quiet)


def shown(html: str) -> str:
    return " ".join(re.sub(r"<[^>]+>", " ", html).replace("&nbsp;", " ").replace("&#x27;", "'").split())


def line_of(html: str, task_id: str) -> str:
    """The paragraph holding a task's link."""
    return next(p for p in re.findall(r"<p [^>]*>.*?</p>", html) if f'href="task:{task_id}"' in p)


def task_words(title: str) -> str:
    return f'<span class="{detail.TASK_WORDS}">{title}</span>'


def test_a_follow_up_is_one_line_by_day_quiet(sample_root, trial):
    html, _an = pages_of(sample_root).all_notes(trial.project, BY_DAY)
    for task_id, rest in [(trial.slot, ". Target 13 Oct."), (trial.form, ". Target 20 Oct."), (trial.panels, ". Target 16 Oct."),
                          (trial.walk, ", Target EOW. Do this after your meeting with the vendor, see if Mike can join the walkthrough.")]:
        p = line_of(html, task_id)
        title = Model(sample_root[0]).task(task_id).title
        assert p.startswith('<p class="nl"') and f'href="state:{task_id}"' in p and 'src="mark:' in p and 'width="12"' in p
        assert f"{task_words(title)}</a>{rest}</p>" in p  # the rest as typed, its full stop or comma too (1413)
        assert "Priya Shah" not in p and "Tom Becker" not in p and "@" not in p  # the people off (1414)
        assert f'class="multi">&nbsp;{title}' not in html  # no page chip before it (1412)
    assert "follow-up, on its page" not in html and "New task from the notes of" not in html
    assert f'name="block:{trial.slot}:' in html  # a double-click still finds its page (decision 605)


def test_with_everything_shown_it_is_as_before(sample_root, trial):
    html, _an = pages_of(sample_root, quiet=False).all_notes(trial.project, BY_DAY)
    assert f'class="{detail.TASK_WORDS}"' not in html and 'width="12"' not in html
    assert 'class="multi">&nbsp;Book the trial slot with planning' in html
    assert "Priya Shah Book the trial slot with planning. Target 13 Oct." in shown(html)  # the line as kept


def test_its_sub_bullets_stay_under_it(sample_root, trial):
    html, _an = pages_of(sample_root).all_notes(trial.project, BY_DAY)
    after = html[html.index(line_of(html, trial.panels)):]
    rows = re.findall(r"<p [^>]*>.*?</p>", after)
    assert "two at the slow line speed" in rows[1] and "ask for the gloss readings" in rows[2]
    assert all("margin-left: 12px" in r for r in rows[1:3])  # indented as they are


def test_a_line_under_it_with_no_list_mark_reads_as_a_sub_bullet(sample_root, trial):
    p = pages_of(sample_root)
    under = p.lines_under([notes_page.Line("text", "Planning wants it by Friday."), notes_page.Line("text", "  - as typed")], trial.slot)
    first, second = re.findall(r"<p [^>]*>.*?</p>", under)
    assert "•" in first and "margin-left: 12px" in first and "Planning wants it by Friday." in first
    assert "as typed" in second and "margin-left: 12px" in second


def test_a_closed_tasks_circle_is_ticked_and_its_words_left_alone(sample_root, trial):
    p = line_of(pages_of(sample_root).all_notes(trial.project, BY_DAY)[0], trial.form)
    assert 'src="mark:cl"' in p and task_words("Send out the change request form") in p
    assert "line-through" not in p and "<s>" not in p and 'class="faint"' not in p and 'class="tq"' not in p


def test_by_topic_and_by_meeting_too(sample_root, trial):
    p = pages_of(sample_root)
    for group in ("topic", "meeting"):
        html, _g = p.grouped_notes(trial.project, PageState(notes_group=group))
        assert f"{task_words('Book the trial slot with planning')}</a>. Target 13 Oct.</p>" in html, group
        assert "Priya Shah Book" not in html and "two at the slow line speed" in html, group
    loud, _g = pages_of(sample_root, quiet=False).grouped_notes(trial.project, PageState(notes_group="topic"))
    assert f'class="{detail.TASK_WORDS}"' not in loud and "Priya Shah Book the trial slot with planning" in shown(loud)


def test_a_meeting_in_view_opens_its_task_line_into_the_one_line(sample_root):
    conn, root, fs = sample_root
    ex = notes_build(conn, root, fs)
    html, _an = pages_of(sample_root).all_notes(ex.project, BY_DAY)
    survey = line_of(html, ex.survey)
    assert task_words("Structural survey of the fan deck") in survey and f'href="state:{ex.survey}"' in survey
    assert "Priya Shah" not in survey and "follow-up, on its page" not in html  # no head (1417)
    assert colours.colour("nest_bar") not in html  # and no bar
    rows = re.findall(r"<p [^>]*>.*?</p>", html[html.index(survey):])
    assert "get the 2019 drawings from the archive" in rows[1] and "check the cracked panels" in rows[2]  # its sub-bullets
    assert task_words("rig the east cell first") in line_of(html, ex.rig)  # the words as typed on the line
    loud, _an = pages_of(sample_root, quiet=False).all_notes(ex.project, BY_DAY)
    assert "Structural survey of the fan deck follow-up, on its page" in shown(loud)  # Show what DocRepo added: as before


def test_the_acting_tasks_follow_up_keeps_its_soft_edge(sample_root):
    conn, root, fs = sample_root
    ex = notes_build(conn, root, fs)
    html, _an = pages_of(sample_root).all_notes(ex.project, PageState(notes_group="day", notes_weeks=0, notes_acting=ex.survey))
    edge = html.index(f'class="{detail.OWN_EDGE}"')
    assert task_words("Structural survey of the fan deck") in html[edge:]
    assert f'name="block:{ex.survey}:' in html[edge:]


def test_a_follow_ups_own_block_is_known(sample_root, trial):
    m = Model(sample_root[0])
    blocks = all_notes.blocks_of(m, trial.slot)
    assert all_notes.is_follow_up(m, blocks[0])
    assert not any(all_notes.is_follow_up(m, b) for b in all_notes.blocks_of(m, trial.meeting))  # a meeting's notes aren't
    assert not any(all_notes.is_follow_up(m, b) for b in all_notes.blocks_of(m, trial.project))
