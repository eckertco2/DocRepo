"""What a meeting's proposals are said as, without Qt (release 5.289, stage H's part 1 of meeting processing; the design
workspace's ``docs/mods/meeting-settle-plan.md``): ``WORDS`` says each of the check's codes in words (decision 1280),
``turn_tip`` gives a cited turn's words for a hover, in the meeting workspace and on a From the meeting block (1273 and
1396), and ``spelling_goes`` says where a spelling goes (1293). Nothing here writes anything.

Until release 5.314 this held the Settle proposals window's parts, merges, counts and sentences too; the meeting workspace's
are ``docrepo.meeting_groups``.
"""
from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from docrepo import meeting_record, tagged, vocabulary
from docrepo.meeting_file import Choice, spelling_place
from docrepo.meeting_record import Proposal
from docrepo.model import Person
from docrepo.turns import Turn
from docrepo.sort_apply import _listed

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
    meeting_record.NOTE_NOT_FOUND: "The line it quotes from your notes isn't in them, so it isn't shown.",
}


def code_words(code: str) -> str:
    """A code in words; a code with none, as it is."""
    return WORDS.get(code, code)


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
