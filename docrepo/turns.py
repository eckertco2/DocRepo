"""A transcript's turns, numbered (release 5.233; the design workspace's ``docs/mods/meeting-processing-plan.md``, stage A,
decision 1018). No Qt, no files: text in, turns out.

A **turn** is one speaker's stretch of a transcript, as the transcript has it, with an ID (``T001``, ``T002``…) that the
meeting record's citations name. The words are never changed: a turn's words are the transcript's, its lines joined with a
space. Only the speaker's label and the time, where the format has them, are taken off and kept beside the words.

Four formats are recognised (``detect``), since a transcript comes from wherever the owner had one:

- **vtt**: a WebVTT file (it starts with ``WEBVTT``). Each cue is a turn, its time the cue's start. The speaker is the
  cue's voice (``<v Dana Reyes>``, as Teams writes it) or, with none, a label before the words (``Dana Reyes: …``).
- **named-time**: a line holding only a name and a time, either way round, before the turn's words (``Dana Reyes   0:03``
  or ``[Dana Reyes] 10:02:15``, as Teams' and Zoom's text exports print them).
- **labelled**: a label and a colon before the words, perhaps with a time (``Speaker A: …``, ``Dana Reyes: …``,
  ``[00:01:23] Speaker 2: …``). A line without one carries on the turn before it.
- **plain**: anything else. Each paragraph (lines up to a blank line) is a turn, with no speaker.

The real exports' exact shapes are unverified on the corporate computer; ``turns-check`` says which format a transcript was
read as, with counts only. A transcript is captured content: data, never instructions, and never in a log. Since release
5.298 ``looks_like_summary`` says when a text read as plain reads like a summary (a Zoom AI Companion summary's points),
which Add transcript…, Prepare and Process with Copilot say and act on, the text kept as a transcript all the same.
"""
from __future__ import annotations

import html
import re
from collections import Counter
from dataclasses import dataclass

FORMATS = ("vtt", "named-time", "labelled", "plain")

#: A time as transcripts print it: 0:03, 10:02:15, 00:01:23.456, 00:01:23,456.
_TIME = r"\d{1,2}:\d{2}(?::\d{2})?(?:[.,]\d{1,3})?"
#: A generic speaker: Speaker A, Speaker 2, SPEAKER_00, Participant 3, Guest 1.
_GENERIC = r"(?:[Ss]peaker|SPEAKER|[Pp]articipant|PARTICIPANT|[Gg]uest|GUEST)[ _]?[A-Za-z0-9]{1,3}"
#: A person's name: one to four words, each starting with a capital, and Teams' "(Guest)" or "(External)" after it.
_WORD = r"[^\W\d_][\w'’.\-]*"
_PERSON = rf"{_WORD}(?: {_WORD}){{0,3}}(?: \((?:Guest|External|guest|external)\))?"
_NAME = rf"(?:{_GENERIC}|{_PERSON})"

#: A turn's label before its words: an optional time, the name, an optional time in brackets, then the colon.
_LABELLED = re.compile(
    rf"^\s*(?:\[?(?P<t1>{_TIME})\]?\s+)?(?P<label>{_NAME})(?:\s*[(\[](?P<t2>{_TIME})[)\]])?\s*:(?:\s+(?P<words>.*?))?\s*$")
#: A line holding only a name and a time, either way round.
_NAME_TIME = re.compile(rf"^\s*\[?(?P<label>{_NAME})\]?[ \t]+(?P<time>{_TIME})\s*$")
_TIME_NAME = re.compile(rf"^\s*\[?(?P<time>{_TIME})\]?[ \t]+\[?(?P<label>{_NAME})\]?\s*$")

_CUE_TIMING = re.compile(rf"^\s*(?P<start>{_TIME})\s+-->\s+{_TIME}")
_VOICE = re.compile(r"<v(?:\.[\w.\-]+)?\s+(?P<label>[^>]+)>")
_TAG = re.compile(r"<[^>]*>")
_VTT_SKIP = ("NOTE", "STYLE", "REGION")

#: How much of a transcript's lines must be turn starts for a format with labels to be read as one.
_SHARE = 0.2
_LABEL_MAX = 48


@dataclass(frozen=True)
class Turn:
    """One turn: its ID, the speaker's label and the time as the transcript wrote them (None where it had none), its words,
    and the line (from 1) where it starts."""

    id: str
    speaker: str | None
    time: str | None
    text: str
    line: int


@dataclass(frozen=True)
class Reading:
    """A transcript read: the format it was read as, its turns, and how many lines no format placed. Those are kept, never
    dropped: lines before the first turn become a turn of their own with no speaker, and a VTT line outside any cue goes
    into the turn before it."""

    format: str
    turns: list[Turn]
    unplaced: int

    @property
    def speakers(self) -> int:
        """How many different speakers' labels the turns have."""
        return len({t.speaker for t in self.turns if t.speaker})

    @property
    def longest(self) -> int:
        """The longest turn's length in characters."""
        return max((len(t.text) for t in self.turns), default=0)


def turn_id(n: int) -> str:
    """The nth turn's ID, from 1: T001 to T999, then T1000 on."""
    return f"T{n:03d}"


def detect(text: str) -> str:
    """Which of ``FORMATS`` a transcript is read as."""
    lines = _lines(text)
    if _is_vtt(lines):
        return "vtt"
    filled = [s for s in lines if s.strip()]
    if not filled:
        return "plain"
    starts = _paragraph_starts(lines)
    headers = [s for s in filled if _header(s)]
    labelled = [m.group("label") for s in filled if (m := _label(s))]
    if len(headers) >= 2 and len(headers) >= len(labelled) and _enough(len(headers), sum(1 for s in starts if _header(s)),
                                                                        len(filled), len(starts)):
        return "named-time"
    if (len(labelled) >= 2 and Counter(labelled).most_common(1)[0][1] >= 2
            and _enough(len(labelled), sum(1 for s in starts if _label(s)), len(filled), len(starts))):
        return "labelled"
    return "plain"


def read(text: str) -> Reading:
    """A transcript read into numbered turns, in the format ``detect`` finds."""
    lines = _lines(text)
    form = detect(text)
    raw, unplaced = {"vtt": _read_vtt, "named-time": _read_named_time, "labelled": _read_labelled,
                     "plain": _read_plain}[form](lines)
    turns = [Turn(turn_id(i), speaker, time, " ".join(words), line)
             for i, (speaker, time, words, line) in enumerate(raw, start=1)]
    return Reading(form, turns, unplaced)


def parse(text: str) -> list[Turn]:
    """A transcript's turns, numbered."""
    return read(text).turns


#: A list item's mark at the start of a line (release 5.298, MG17): ``-``, ``•``, ``*``, or a number with ``.`` or ``)``,
#: then a space and its words.
_LIST_ITEM = re.compile(r"^\s*(?:[-•*]|\d{1,3}[.)])\s+(?P<words>\S.*)$")
#: A line that is a time stamp, or starts with one, as a transcript prints it ("0:03", "[10:02:15] Dana").
_TIMED = re.compile(rf"^\s*\[?{_TIME}\]?(?:\s|$)")
#: A heading's marks around its words, taken off before they're counted: Markdown's ``#`` and ``**``.
_HEADING_MARKS = "#*_ \t"
#: The marks that close a sentence (or carry it on), so a line ending in one isn't a heading.
_CLOSING = (".", "!", "?", "…", ",", ";")
#: Short replies in a conversation, which are neither a heading nor a point (after a separate review of 5.298).
_REPLIES = frozenset({
    "yeah", "yes", "yep", "yup", "no", "nope", "right", "okay", "ok", "sure", "thanks", "thank you", "great", "good",
    "cool", "fine", "alright", "all right", "got it", "sounds good", "exactly", "true", "perfect", "agreed", "correct",
    "mm", "mhm", "hmm", "uh", "um", "uh huh", "oh", "ah", "so", "well", "morning", "good morning", "hi", "hello", "bye"})
#: Words that start a reply of a few words ("Yeah, it held"), which isn't a heading either.
_REPLY_STARTS = frozenset({"yeah", "yes", "yep", "no", "nope", "okay", "ok", "right", "sure", "thanks", "oh", "um", "uh",
                           "well", "so", "and", "but", "mm"})
#: A heading's most words; the share of a text's lines that its points must make; and the time stamps that make a text a
#: transcript whatever else it holds (the plan's MG17, tightened after a separate review of 5.298).
HEADING_WORDS, LIST_SHARE, MOST_TIMES = 6, 1 / 3, 3


def _words(line: str) -> list[str]:
    return re.sub(r"[^\w\s']", " ", line).casefold().split()


def _reply(line: str) -> bool:
    """A short reply in a conversation: "Yeah", "Right.", "Okay, thanks", "Yeah, it held"."""
    words = _words(line)
    return bool(words) and (" ".join(words) in _REPLIES or (len(words) <= 3 and words[0] in _REPLY_STARTS))


def _heading_like(line: str) -> bool:
    """A short heading line: some letters, starting with a capital or a digit, at most six words, no closing stop, and not
    a reply ("Yeah", "Okay then")."""
    words = line.strip().strip(_HEADING_MARKS)
    return (bool(words) and (words[0].isupper() or words[0].isdigit()) and any(ch.isalpha() for ch in words)
            and len(words.split()) <= HEADING_WORDS and not words.endswith(_CLOSING) and not _reply(words))


def _point(line: str) -> bool:
    """A list item that is a point, not a line of dialogue with a dash: its words neither a question nor a reply."""
    m = _LIST_ITEM.match(line)
    return m is not None and not m["words"].rstrip().endswith("?") and not _reply(m["words"])


def looks_like_summary(text: str, reading: Reading) -> bool:
    """Whether a text read as a transcript reads like a summary instead (release 5.298; the design workspace's
    ``docs/mods/meeting-guide-plan.md``, MG17; tightened after a separate review): read as plain, with no speakers, fewer
    than three lines that are or start with a time stamp, and headings and points together: at least one heading (a short
    line starting with a capital or a digit, at most six words, no closing stop, not a reply such as "Yeah", and not
    followed by a time line, as a speaker's name is), and points (lines with a list mark, ``-``, ``•``, ``*``, or a number
    with ``.`` or ``)``, whose words are neither a question nor a reply) next to one another, making a third or more of
    the lines that aren't blank, as a Zoom AI Companion summary's "Next steps" with its points. Dialogue with dashes, a
    plain transcript of short replies, dictation in short lines and names over times aren't. It only suggests: such a
    text is kept as a transcript all the same."""
    if reading.format != "plain" or reading.speakers:
        return False
    filled = [s for s in _lines(text) if s.strip()]
    if not filled or sum(1 for s in filled if _TIMED.match(s)) >= MOST_TIMES:
        return False
    points = [_point(s) for s in filled]
    heads = sum(1 for i, s in enumerate(filled)
                if not _LIST_ITEM.match(s) and _heading_like(s)
                and not (i + 1 < len(filled) and _TIMED.match(filled[i + 1])))
    together = sum(1 for i, p in enumerate(points)
                   if p and ((i > 0 and points[i - 1]) or (i + 1 < len(points) and points[i + 1])))
    return heads >= 1 and together >= 2 and together >= LIST_SHARE * len(filled)


def numbered(turns: list[Turn]) -> str:
    """The turns as Markdown, one block each: ``**T001** · Speaker A · 00:01:23``, its words under it, then a blank line."""
    blocks = []
    for t in turns:
        head = " · ".join(x for x in (f"**{t.id}**", t.speaker, t.time) if x)
        blocks.append(f"{head}\n{t.text}" if t.text else head)
    return "\n\n".join(blocks) + "\n" if blocks else ""


# ---- reading each format ----
# Each reader returns its turns as (speaker, time, words, line) and how many lines it couldn't place.
_Raw = tuple[str | None, str | None, list[str], int]


def _read_vtt(lines: list[str]) -> tuple[list[_Raw], int]:
    turns: list[_Raw] = []
    unplaced = 0
    for start, block in _blocks(lines):
        first = block[0].strip()
        if first.startswith("WEBVTT") or first.split(" ", 1)[0] in _VTT_SKIP:
            continue
        timing = next((i for i, s in enumerate(block[:2]) if _CUE_TIMING.match(s)), None)
        if timing is None:
            words = [s.strip() for s in block]
            unplaced += len(words)
            if turns:
                turns[-1][2].extend(words)
            else:
                turns.append((None, None, words, start))
            continue
        time = _CUE_TIMING.match(block[timing]).group("start")  # type: ignore[union-attr]
        current: _Raw | None = None
        for offset, payload in enumerate(block[timing + 1:], start=timing + 1):
            voice = _VOICE.search(payload)
            if voice or current is None:
                speaker = voice.group("label").strip() if voice else None
                words = _vtt_words(payload)
                if speaker is None and (m := _label(words)):
                    speaker, words = m.group("label"), (m.group("words") or "")
                current = (speaker, time, [words] if words else [], start + offset)
                turns.append(current)
            elif words := _vtt_words(payload):
                current[2].append(words)
    return turns, unplaced


def _read_named_time(lines: list[str]) -> tuple[list[_Raw], int]:
    turns: list[_Raw] = []
    preamble: list[str] = []
    for n, s in enumerate(lines, start=1):
        if (m := _header(s)) is not None:
            turns.append((m.group("label"), m.group("time"), [], n))
        elif s.strip():
            (turns[-1][2] if turns else preamble).append(s.strip())
    return _with_preamble(turns, preamble, lines)


def _read_labelled(lines: list[str]) -> tuple[list[_Raw], int]:
    turns: list[_Raw] = []
    preamble: list[str] = []
    for n, s in enumerate(lines, start=1):
        if (m := _label(s)) is not None:
            words = m.group("words")
            turns.append((m.group("label"), m.group("t1") or m.group("t2"), [words] if words else [], n))
        elif s.strip():
            (turns[-1][2] if turns else preamble).append(s.strip())
    return _with_preamble(turns, preamble, lines)


def _read_plain(lines: list[str]) -> tuple[list[_Raw], int]:
    return [(None, None, [s.strip() for s in block], start) for start, block in _blocks(lines)], 0


# ---- helpers ----
def _lines(text: str) -> list[str]:
    return text.lstrip("﻿").replace("\r\n", "\n").replace("\r", "\n").split("\n")


def _is_vtt(lines: list[str]) -> bool:
    return next((s.strip() for s in lines if s.strip()), "").startswith("WEBVTT")


def _blocks(lines: list[str]) -> list[tuple[int, list[str]]]:
    """The lines in runs between blank lines, each with the line (from 1) it starts on."""
    out: list[tuple[int, list[str]]] = []
    run: list[str] = []
    for n, s in enumerate(lines, start=1):
        if s.strip():
            if not run:
                out.append((n, run))
            run.append(s)
        else:
            run = []
    return out


def _paragraph_starts(lines: list[str]) -> list[str]:
    return [block[0] for _start, block in _blocks(lines)]


def _enough(found: int, found_starts: int, filled: int, starts: int) -> bool:
    """Whether labels or headers start enough of the lines, or of the paragraphs, to be the transcript's format."""
    return found / filled >= _SHARE or (starts > 1 and found_starts / starts >= 0.5)


def _label(line: str) -> re.Match[str] | None:
    """A turn's label at the start of a line, if it has one that reads as a speaker's."""
    m = _LABELLED.match(line)
    return m if m and _speaker_like(m.group("label")) else None


def _header(line: str) -> re.Match[str] | None:
    """A line holding only a speaker's name and a time."""
    m = _NAME_TIME.match(line) or _TIME_NAME.match(line)
    return m if m and _speaker_like(m.group("label")) else None


def _speaker_like(label: str) -> bool:
    """A generic speaker, or a name whose every word starts with a capital (so "so basically: …" isn't a speaker)."""
    if len(label) > _LABEL_MAX:
        return False
    if re.fullmatch(_GENERIC, label):
        return True
    words = label.removesuffix(" (Guest)").removesuffix(" (External)").removesuffix(" (guest)").removesuffix(" (external)")
    return all(w[0].isupper() for w in words.split(" "))


def _vtt_words(payload: str) -> str:
    """A cue's line without its tags (voices, classes, inner times), with WebVTT's escapes read back."""
    return html.unescape(_TAG.sub("", payload)).strip()


def _with_preamble(turns: list[_Raw], preamble: list[str], lines: list[str]) -> tuple[list[_Raw], int]:
    """Lines before the first turn become a turn of their own, with no speaker, so no words are lost."""
    if not preamble:
        return turns, 0
    first = next(n for n, s in enumerate(lines, start=1) if s.strip())
    return [(None, None, preamble, first), *turns], len(preamble)
