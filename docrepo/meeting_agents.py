"""The meeting agents' files (release 5.234; the design workspace's ``docs/mods/meeting-processing-plan.md``, stage B,
decisions 1020, 1022, 1023 and 1036). Fixed text, written into ``System\\Agent\\.github\\agents`` by ``agent_pack``; no LLM
writes them. No Qt.

Four agents work on a meeting's pack, each writing one file into Copilot's folder in a fixed format (section 8 of the
plan): **meeting-normalize** (the speaker map, corrections and questions), **meeting-extract** (the transcript's content,
blind to the notes), **meeting-reconcile** (the meeting record and its proposals) and **meeting-email** (one email's
draft). Normalize's file is complete here. The other three are drafts that say so, each written in full with the
release that checks its file (stages D, F and J).
"""
from __future__ import annotations

from pathlib import Path

from docrepo.agent_pack import AGENTS_DIR

#: The normalize file's format, checked from stage D (decision 1025).
NORMALIZE_FORMAT = "docrepo-meeting-normalize-1"

NORMALIZE = """---
name: meeting-normalize
description: Maps a meeting transcript's speakers to People and proposes corrections, for the owner to confirm in DocRepo
tools: ['read', 'search', 'edit']
---

You prepare one meeting's transcript for the owner to confirm. Follow `.github/copilot-instructions.md` in full.

The owner names the meeting, by its ID (such as T000123). Its pack is `meetings/<meeting ID>/`. Read, in this order, and
nothing else: its `README.md`, `meeting.md`, `people.md`, `vocabulary.md`, `notes.md`, then `transcript_numbered.md`,
whole. If `meeting.md` says the run has no transcript, stop and say there's nothing to normalize.

Write one file, and only this one, in Copilot's folder: `<meeting ID>-normalize.json`. You propose; the owner confirms
in DocRepo. Never change the transcript's words.

## What to work out

1. **The speaker map.** For each label the transcript uses ("Speaker 1", "SPEAKER_02", or a name as transcribed): who it
   is. A person in `people.md` (their ID and name), a name that isn't in People (no ID), or unknown. Go by `meeting.md`'s
   attendees, who the notes say said what, names said aloud in the turns ("thanks, Priya"), and roles. Give the basis in
   a sentence, and a confidence: `high`, `medium` or `low`. Unknown is an answer: never guess past what the sources show.
2. **Corrections.** Words the transcription got wrong: a name, a tag, a term or an acronym heard as something else.
   Each is in one turn: the turn's ID, the words exactly as that turn has them, the corrected words, and the basis:
   `vocabulary` (`vocabulary.md` has the term, or lists the words under Heard as), `notes` (the notes write it so), or
   `inference`. Never convert a unit or change a number: a pressure said in one unit and written in another is a
   conflict for the record, not a correction.
3. **Questions.** What only the owner can settle: two people who could be one label, a word you can't place. Each with
   an ID (`Q1`, `Q2`…), its turn's ID or null, the question, and two to four options.
4. **Where separation breaks down.** If, from some turn on, the speakers can't be told apart (one label for everyone,
   or labels that swap), that turn's ID; otherwise null.

## The file

JSON, exactly these fields, with nothing before or after it:

```json
{
  "format": "docrepo-meeting-normalize-1",
  "meeting": "T000123",
  "transcript": "transcript.md",
  "speakers": [
    {"label": "Speaker 1", "person": "P002", "name": "Priya Shah", "basis": "Thanked by name in T004, and the notes give her the seal readings", "confidence": "high"},
    {"label": "Speaker 4", "person": null, "name": "unknown", "basis": "Speaks twice; nothing names them", "confidence": "low"}
  ],
  "corrections": [
    {"turn": "T014", "original": "pea two oh four eh", "corrected": "P-204A", "basis": "vocabulary"}
  ],
  "questions": [
    {"id": "Q1", "turn": "T031", "question": "Is Speaker 3 Tom Becker or Mike Ortiz?", "options": ["Tom Becker", "Mike Ortiz", "Someone else"]}
  ],
  "degraded_from": null
}
```

- `meeting` and `transcript` as `meeting.md` gives them.
- One entry in `speakers` for every label the transcript uses, in the order each first speaks.
- `person` is an ID from `people.md`, or null; `name` is the person's name as People has it, a name as said, or "unknown".
- `original` must be found, word for word, in the turn named.
- No addresses, no paths, and no words from outside the pack.

When you finish, say how many speakers you mapped and how many are unknown, and how many corrections and questions the
file holds.
"""


def _draft(name: str, description: str, does: str, reads: str, writes: str, stage: str) -> str:
    """An agent's file that isn't ready yet: what it will do, and that it's not to be run."""
    return f"""---
name: {name}
description: (Not ready yet) {description}
tools: ['read', 'search', 'edit']
---

**Not ready yet.** This DocRepo version writes this agent's file as a draft. Its file's format and DocRepo's check of it
come with a later release ({stage}). Don't run it: if you're asked to, say it isn't ready, and do nothing else.

Follow `.github/copilot-instructions.md` in full.

- **What it will do:** {does}
- **What it will read:** {reads}
- **What it will write,** in Copilot's folder: {writes}
"""


EXTRACT = _draft(
    "meeting-extract", "Extracts what a meeting's transcript says, blind to its notes",
    "find the findings, hypotheses, decisions and follow-ups in the clean transcript, each cited by turn, in a new chat "
    "and without the notes, so the record can show what the notes missed and where the two disagree.",
    "only the pack's `extract/` folder: `transcript_clean.md`, written by DocRepo when the owner confirms the speaker map.",
    "`<meeting ID>-extract.md`, under the heading `## Extracted blind`.",
    "the record's check, stage F")

RECONCILE = _draft(
    "meeting-reconcile", "Writes a meeting's record and its proposals from its notes and the blind extraction",
    "reconcile the notes with the blind extraction into the meeting record (in the tier `meeting.md` names) and the "
    "proposals the owner settles in DocRepo: follow-ups, decisions, questions for people, and spellings.",
    "the pack's `meeting.md`, `notes.md`, `people.md`, `vocabulary.md` and `extract/transcript_clean.md`, and the "
    "extraction in Copilot's folder.",
    "`<meeting ID>-record.md` and `<meeting ID>-proposals.json`.",
    "the record's and the proposals' check, stage F")

EMAIL = _draft(
    "meeting-email", "Drafts one email from a meeting's kept record and settled proposals",
    "draft a summary or a follow-ups email, asking first for what it wasn't told (scope, audience, depth, labels shown "
    "or hidden, follow-ups in it or apart), with no citations and no speakers named. The owner edits it in DocRepo, which "
    "opens it in Outlook; it's never sent by DocRepo.",
    "the pack's `record.md` and `settled.md`, written after the owner keeps the record and settles its proposals; never "
    "the transcript.",
    "`<meeting ID>-email.json`.",
    "the email's check, stage J")


def templates() -> dict[Path | str, str]:
    """The four meeting agents' files, by their place in the agent's folder."""
    return {AGENTS_DIR / "meeting-normalize.agent.md": NORMALIZE, AGENTS_DIR / "meeting-extract.agent.md": EXTRACT,
            AGENTS_DIR / "meeting-reconcile.agent.md": RECONCILE, AGENTS_DIR / "meeting-email.agent.md": EMAIL}
