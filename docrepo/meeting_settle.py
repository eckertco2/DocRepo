"""The Settle proposals window's rules, without Qt (release 5.289, stage H's part 1 of meeting processing; the design
workspace's ``docs/mods/meeting-settle-plan.md``, drawn on boards 6, 7 and 9 of ``docs/ui-design/meeting-processing-mock/``).

The window (part 2) shows a meeting's proposals (``meeting_record.check_proposals``) in parts, as ``parts`` gives them:
the follow-ups to judge (a conflict, or one the notes don't back: decision 1283), those the notes back, then the
decisions, the questions, the spellings and, last, what the check stopped, by their IDs and codes only (1281). Several
follow-ups may be made one task (``make_one``, decisions 1386 to 1389) and split back (``split``, 1390); a merge counts as
one follow-up (``counts``, 1391). ``footer_words`` and ``settled_words`` are the window's sentences (1278, 1285, 1294),
and ``WORDS`` says each of the check's codes in words. What Settle makes is ``meeting_file.settle``'s; nothing here
writes anything.

Since release 5.290 (stage H's part 2) ``turn_tip`` gives a cited turn's words for a hover, in the window and on a From
the meeting block (decisions 1273 and 1396), and ``spelling_goes`` says where a spelling goes (1293).

Since release 5.299 (PO7, decision 1480) the follow-ups the owner adds are a part of their own, **Added by you**, after
the follow-ups the notes back, each counted as a follow-up.
"""
from __future__ import annotations

import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import datetime

from docrepo import meeting_record, tagged, vocabulary
from docrepo.meeting_file import Choice, Merge, Settled, _starts, spelling_place
from docrepo.meeting_record import Proposal, ProposalsReport
from docrepo.model import Model, Person
from docrepo.turns import Turn
from docrepo.sort_apply import _listed, _n, day_words

#: The parts, in the window's order: their keys and their heads.
TO_JUDGE, IN_NOTES, DECISIONS, QUESTIONS, SPELLINGS, STOPPED = "to judge", "in your notes", "decisions", "questions", "spellings", "stopped"
#: The owner's own follow-ups (release 5.299, PO7).
ADDED = "added"
HEADS = {TO_JUDGE: "To judge", IN_NOTES: "In your notes too", ADDED: "Added by you", DECISIONS: "Decisions",
         QUESTIONS: "Questions", SPELLINGS: "Spellings", STOPPED: "Stopped"}
#: The parts whose rows are follow-ups.
FOLLOW_UP_PARTS = (TO_JUDGE, IN_NOTES, ADDED)
#: Each kind's name in the footer, and the part each is in.
KINDS = {"follow-up": ("follow-up", "Follow-ups"), "decision": ("decision", "Decisions"), "question": ("agenda item", "Questions"),
         "spelling": ("spelling", "Spellings")}
_PARTS = {"decision": DECISIONS, "question": QUESTIONS, "spelling": SPELLINGS}
_MERGE_ID = re.compile(r"M(\d{1,4})")

#: The proposals check's codes in words (its problems stop a row or the file; its warnings stand under a row).
WORDS = {
    meeting_record.NOT_JSON: "The file isn't JSON DocRepo can read.",
    meeting_record.WRONG_FORMAT: "The file doesn't say it's meeting proposals in the format DocRepo reads.",
    meeting_record.WRONG_MEETING: "The file is for another meeting.",
    meeting_record.MISSING_FIELD: "A field it needs is missing.",
    meeting_record.UNKNOWN_FIELD: "It has a field the format hasn't got.",
    meeting_record.BAD_FIELD: "A field holds something the format doesn't allow.",
    meeting_record.ADDRESS: "It holds a web address or a path, which proposals never may.",
    meeting_record.DUPLICATE: "Its ID is used twice.",
    meeting_record.UNKNOWN_PERSON: "It names a People ID that isn't in People.",
    meeting_record.NO_SUCH_TURN: "It cites a turn the transcript hasn't got.",
    meeting_record.NO_CITATION: "It cites nothing.",
    meeting_record.NO_NOTES: "It cites the notes, and the meeting has none.",
    meeting_record.OWNER_NOT_IN_PEOPLE: "Its owner isn't someone People has once: pick who, or leave it with no one yet.",
    meeting_record.PERSON_NOT_IN_PEOPLE: "Who it's for isn't someone People has once: pick who, or it can't be accepted.",
    meeting_record.UNKNOWN_TASK: "The task it names isn't open, so it goes under the meeting's home task.",
    meeting_record.NOT_IN_RECORD: "The record has no item with its ID.",
    meeting_record.ALREADY_KNOWN: "Everything in it is known already.",
}


def code_words(code: str) -> str:
    """A code in words; a code with none, as it is."""
    return WORDS.get(code, code)


# ---- the parts ----
@dataclass
class Part:
    """One part of the window: its key, its head, its note and its rows' IDs in order (a merge's in its first row's
    place; a stopped row's as the check names it)."""

    key: str
    head: str
    note: str
    rows: list[str] = field(default_factory=list)


def _merged_ids(merges: Iterable[Merge]) -> tuple[dict[str, Merge], dict[str, Merge]]:
    """Each row taken into a merge, and each merge's first row, to its merge."""
    taken: dict[str, Merge] = {}
    heads: dict[str, Merge] = {}
    for g in merges:
        heads.setdefault(g.rows[0], g)
        for x in g.rows:
            taken.setdefault(x, g)
    return taken, heads


def parts(report: ProposalsReport, merges: Sequence[Merge] = (), added: Sequence[Choice] = ()) -> list[Part]:
    """The window's parts with rows in them, in order (decisions 1267, 1281, 1283): the follow-ups to judge first (a
    conflict, or one the notes don't back, which starts with no choice: ``meeting_file._starts``), then the follow-ups the
    notes back, accepted to start with; since release 5.299 the owner's own (``added``, PO7); the decisions, questions and
    spellings; then what the check stopped."""
    taken, heads = _merged_ids(merges)
    out = {k: Part(k, HEADS[k], "") for k in HEADS}
    for p in report.offered():
        if p.kind == "follow-up":
            if p.id in taken and p.id not in heads:
                continue
            row = heads[p.id].id if p.id in heads else p.id
            out[TO_JUDGE if _starts(p) is None else IN_NOTES].rows.append(row)
        else:
            out[_PARTS[p.kind]].rows.append(p.id)
    items = report.proposals.items if report.proposals else []
    out[ADDED].rows = [c.id for c in added]
    out[STOPPED].rows = [p.id or f"items[{i}]" for i, p in enumerate(items) if not p.ok]
    out[TO_JUDGE].note = f"{len(out[TO_JUDGE].rows):,} from the transcript alone, or at odds with your notes"
    out[IN_NOTES].note = f"{len(out[IN_NOTES].rows):,} accepted to start with"
    out[ADDED].note = "typed here: no citations"
    out[DECISIONS].note = "decided and agreed go to the decision register"
    out[QUESTIONS].note = "each goes on its person's agenda"
    out[SPELLINGS].note = "each goes where the vocabulary is read from"
    out[STOPPED].note = "the check stopped them, so they aren't offered and their words aren't shown"
    return [x for x in out.values() if x.rows]


# ---- one task from several ----
def _next_id(merges: Iterable[Merge]) -> str:
    numbers = [int(m.group(1)) for g in merges if (m := _MERGE_ID.fullmatch(g.id))]
    return f"M{max(numbers, default=0) + 1}"


def make_one(rows: Sequence[str], choices: Mapping[str, Choice], report: ProposalsReport,
             merges: Sequence[Merge] = ()) -> Merge:
    """Several follow-ups made one task (decisions 1386 to 1389): two or more offered follow-ups, none rejected (1384)
    and none in a merge already, in the window's order, the first its title row. Its rows' choices are kept as they were
    (``before``), for Split back (1390) and the settled file (1392); its own choice is accepted whatever theirs were
    (1389), and leaves every value to Settle, which takes the first row's words, owner, due and Under, every row's
    people and their backgrounds joined (1387, ``meeting_file._merged``). Raises ``ValueError`` naming what's wrong."""
    rows = list(dict.fromkeys(rows))
    offered = {p.id: p for p in report.offered("follow-up")}
    taken, _ = _merged_ids(merges)
    wrong = [x for x in rows if x not in offered]
    if wrong:
        raise ValueError(f"Only follow-ups offered can be one task: {', '.join(wrong)}.")
    if len(rows) < 2:
        raise ValueError("One task needs two or more follow-ups.")
    held = [x for x in rows if x in taken]
    if held:
        raise ValueError(f"{', '.join(held)} {'is' if len(held) == 1 else 'are'} in one task already.")
    rejected = [x for x in rows if (choices.get(x) or Choice(x)).accepted is False]
    if rejected:
        raise ValueError(f"A rejected follow-up can't be picked: {', '.join(rejected)}.")
    mid = _next_id(merges)
    return Merge(mid, rows, {x: replace(choices.get(x) or Choice(x)) for x in rows}, Choice(mid, True))


def split(merge: Merge) -> dict[str, Choice]:
    """Split back (decision 1390): each row's choice as it was before the merge; the merged row's edits are dropped."""
    return {x: replace(merge.before.get(x) or Choice(x)) for x in merge.rows}


# ---- the counts and the footer ----
@dataclass
class Counts:
    accepted: int = 0
    rejected: int = 0
    undecided: int = 0


def _choice(choices: Mapping[str, Choice], row: str) -> bool | None:
    c = choices.get(row)
    return c.accepted if c is not None else None


def counts(report: ProposalsReport, choices: Mapping[str, Choice], merges: Sequence[Merge] = (),
           added: Sequence[Choice] = ()) -> dict[str, Counts]:
    """Each kind's rows accepted, rejected and with no choice yet, a merge counted once, by its own choice (1391); an
    owner's follow-up (PO7) by its own."""
    taken, _ = _merged_ids(merges)
    out = {k: Counts() for k in KINDS}

    def add(kind: str, accepted: bool | None) -> None:
        c = out[kind]
        if accepted is None:
            c.undecided += 1
        elif accepted:
            c.accepted += 1
        else:
            c.rejected += 1

    for p in report.offered():
        if p.id not in taken:
            add(p.kind, _choice(choices, p.id))
    for g in merges:
        add("follow-up", g.choice.accepted)
    for c in added:
        add("follow-up", c.accepted)
    return out


def _owner(p: Proposal, c: Choice | None) -> str | None:
    """A follow-up's owner as it stands: the owner's edit over the proposal's ("" for no one)."""
    if c is not None and c.owner is not None:
        return c.owner or None
    return p.owner_id


def footer_words(report: ProposalsReport, choices: Mapping[str, Choice], merges: Sequence[Merge] = (),
                 picked: Sequence[str] = (), people: Mapping[str, Person] | None = None,
                 added: Sequence[Choice] = ()) -> str:
    """The footer's sentence (decisions 1278, 1285, 1385, board 6, 7 and 9). With two or more follow-ups picked, the
    pick's: "3 follow-ups picked, all Tyler Nguyen's. One task takes their place; Split puts them back." With a row with
    no choice yet, the first part holding one, counted (call H10): "Follow-ups: 9 accepted, 1 rejected, 1 with no choice
    yet. Settle needs a choice on every row." Else what Settle makes, a merge one follow-up (1391): "Every row has a
    choice. Settle makes 8 follow-ups, 2 decisions, 2 agenda items and 3 spellings, and keeps 1 rejection with its
    reason." """
    people = people or {}
    if len(picked) >= 2:
        offered = {p.id: p for p in report.offered("follow-up")}
        owners = list(dict.fromkeys(_owner(offered[x], choices.get(x)) for x in picked if x in offered))
        named = [x for x in owners if x]
        if len(owners) == 1 and owners[0]:
            name = people[owners[0]].name if owners[0] in people else owners[0]
            whose = f"all {name}'s"
        elif not named:
            whose = "with no one yet"
        else:
            whose = f"for {_n(len(named), 'person', 'people')}" + (", some with no one yet" if None in owners else "")
        return f"{len(picked):,} follow-ups picked, {whose}. One task takes their place; Split puts them back."
    by_kind = counts(report, choices, merges, added)
    for part in parts(report, merges, added):
        if part.key == STOPPED:
            continue
        kind = "follow-up" if part.key in FOLLOW_UP_PARTS else next(k for k, v in _PARTS.items() if v == part.key)
        if by_kind[kind].undecided:
            c = by_kind[kind]
            said = ", ".join(x for x in (f"{c.accepted:,} accepted" if c.accepted else "", f"{c.rejected:,} rejected" if c.rejected else "",
                                         f"{c.undecided:,} with no choice yet") if x)  # as board 6 says it
            return f"{KINDS[kind][1]}: {said}. Settle needs a choice on every row."
    made = _listed([_n(by_kind[k].accepted, KINDS[k][0]) for k in KINDS if by_kind[k].accepted])
    rejected = sum(c.rejected for c in by_kind.values())
    kept = (f"keeps {_n(rejected, 'rejection')} with {'its reason' if rejected == 1 else 'their reasons'}" if rejected else "")
    if made and kept:
        return f"Every row has a choice. Settle makes {made}, and {kept}."
    if made:
        return f"Every row has a choice. Settle makes {made}."
    return f"Every row has a choice. Settle makes nothing, and {kept}." if kept else "Every row has a choice."


def settled_words(settled: Settled, message: str, model: Model, me: str, at: datetime) -> list[str]:
    """The Settled panel's three sentences (decision 1294, board 7): when, what Settle said, and whose the follow-ups
    are and what's kept: "6 follow-ups yours, 3 on Waiting on others, 1 with no one yet. The settled file and the
    rejection's reason are kept in Imports." Yours are the owner's (Settings' ``me``), Waiting on others another's."""
    when = f"Settled, {day_words(at.date())}, {at:%H:%M}"
    yours = waiting = no_one = 0
    for task_id, _ in settled.follow_ups:
        t = model.tasks.get(task_id)
        who = t.assignees if t is not None else []
        if not who:
            no_one += 1
        elif me in who:
            yours += 1
        else:
            waiting += 1
    said = [(n, words) for n, words in ((yours, "yours"), (waiting, "on Waiting on others"), (no_one, "with no one yet")) if n]
    whose = ", ".join(f"{_n(n, 'follow-up') if i == 0 else f'{n:,}'} {words}" for i, (n, words) in enumerate(said))
    merged = {x for g in settled.merges for x in g.rows}
    rejected = (sum(1 for c in settled.choices if c.accepted is False and c.id not in merged)
                + sum(1 for g in settled.merges if g.choice.accepted is False)
                + sum(1 for c in settled.added if c.accepted is False))
    kept = ("The settled file and the rejection's reason are kept in Imports." if rejected == 1
            else "The settled file and the rejections' reasons are kept in Imports." if rejected else "The settled file is kept in Imports.")
    return [when, message, f"{whose}. {kept}" if whose else kept]


# ---- a cited turn's words (decisions 1273 and 1396) ----
@dataclass(frozen=True)
class TurnTip:
    """A turn's hover: "T030 · Tyler Nguyen · 00:02:26 · as confirmed", its words, and the turn before when it's someone
    else's (E's rule, decision 1273): "Before, T029 (Speaker 5): When is the next outage?"."""

    head: str
    words: str
    before: str = ""


def _cut(text: str, limit: int) -> str:
    text = " ".join(text.split())
    return text if len(text) <= limit else text[:limit].rstrip() + "…"


def shown_time(time: str | None) -> str:
    """A turn's time as the transcript wrote it, its fraction of a second aside: "00:02:26"."""
    return re.sub(r"[.,]\d+$", "", time or "")


def turn_tip(turn_list: Sequence[Turn], turn_id: str, confirmed: bool, limit: int = 400) -> TurnTip | None:
    """A turn's words for its hover, from the turns given (the clean ones when ``confirmed``); None when there's no such
    turn. The time as the transcript wrote it, its fraction of a second aside."""
    ids = [t.id.upper() for t in turn_list]
    key = turn_id.strip().upper()
    if key not in ids:
        return None
    i = ids.index(key)
    t = turn_list[i]
    head = " · ".join(x for x in (t.id, t.speaker or "no speaker", shown_time(t.time), "as confirmed" if confirmed else "as transcribed") if x)
    before = ""
    if i > 0 and turn_list[i - 1].speaker != t.speaker:
        b = turn_list[i - 1]
        before = f"Before, {b.id} ({b.speaker or 'no speaker'}): {_cut(b.text, limit)}"
    return TurnTip(head, _cut(t.text, limit), before)


# ---- where a spelling goes (decisions 1256 and 1293) ----
def spelling_goes(p: Proposal, c: Choice | None, people: Mapping[str, Person], labels: Sequence[tagged.Label]) -> list[str]:
    """Where an accepted spelling's words go, as Settle files them (``meeting_file.spelling_place``, the same decision):
    another way of writing a person's to their aliases in People, a glossary tag's to its aliases in the tag list, and
    anything else (a term, an acronym, a tag not on the list, a name two people share or People hasn't got, another
    person's name, an alias the tag list refuses) to the vocabulary file; one it has already, nowhere; a mis-hearing
    only ever to the vocabulary file, as a heard as. "“V110” → V-110's aliases in the tag list"."""
    term = " ".join(((c.term if c and c.term is not None else p.term) or "").split())
    kind = (c.term_kind if c and c.term_kind is not None else p.term_kind) or ""
    written = c.also_written if c and c.also_written is not None else p.also_written
    heard = c.heard_as if c and c.heard_as is not None else p.heard_as
    out: list[str] = []

    def said(xs: Sequence[str]) -> str:
        return _listed([f"“{x}”" for x in xs])

    if written:
        place = spelling_place(people, labels, term, kind, written)
        owner = (place.person.name if place.person is not None else place.label.label if place.label is not None else "")
        if place.new:
            where = "aliases in People" if place.person is not None else "aliases in the tag list"
            out.append(f"{said(place.new)} → {owner}'s {where}")
        if place.had:
            out.append(f"{said(place.had)} {'is' if len(place.had) == 1 else 'are'} {owner}'s already")
        if place.left:
            out.append(f"{said(place.left)} → {vocabulary.SHOWN}, another way of writing {owner or term}")
    if heard:
        out.append(f"heard as {_listed([f'“{x}”' for x in heard])} → {vocabulary.SHOWN}, never an alias")
    return out
