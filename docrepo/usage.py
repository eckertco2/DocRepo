"""What's used, read back. Release 5.322 (the design workspace's ``docs/mods/email-notes-2026-12-28-plan.md``, decision 1589):
which features, from ``System\\logs\\feature-usage.csv`` (``usage_count``), for What you use (``ui/usage_page.py``), its Copy as
Markdown and the ``usage`` command.

And what the ``usage`` command had before it (release 5.96, the review of 2026-11-06, F15): the ``usage`` command reads the wheels' usage log and the
Activity view's lines, and says how often each command and each kind of thing was used in the last 7 and 30 days, so the
owner can see what's used before the next thing is built. It reads only, and writes nothing.

The usage log is ``System\\logs\\wheel-usage.csv`` (release 5.41): a row per slot picked, with no content. The Activity
view's lines are worked out from docs.db, as the view does (``activity.Activity``): each thing made, changed or noted,
by its chip (New task, Update, Note and the rest).
"""
from __future__ import annotations

import csv
import sqlite3
from collections import Counter
from datetime import date, timedelta
from dataclasses import dataclass, field
from pathlib import Path

from docrepo import usage_count, usage_names
from docrepo.activity import Activity
from docrepo.model import Model
from docrepo.wheels_config import RENAMED

#: The wheels' usage log, in the data root (``ui.wheels.USAGE_LOG``, named here so this needs no Qt).
USAGE_LOG = Path("System") / "logs" / "wheel-usage.csv"
SPANS = (7, 30)
#: The spans of what features are used, in days up to today.
FEATURE_SPANS = (7, 30, 90)
#: What Copy as Markdown says it holds, first.
KEEPS = "DocRepo's own names for its features and windows, and numbers. Nothing you wrote, searched for or opened."


@dataclass
class Used:
    """What's used, over each of ``FEATURE_SPANS``: the features used in the longest, the most used first; those that
    weren't, by workflow; and the minutes each kind of window was in front, the longest first."""

    today: date
    #: The first day counted, or None when nothing is yet: a span that starts before it holds less than it says.
    since: date | None = None
    features: list[tuple[str, list[int]]] = field(default_factory=list)
    #: How each feature was reached in the longest span: (way, times), the most first.
    hows: dict[str, list[tuple[str, int]]] = field(default_factory=dict)
    never: dict[str, list[str]] = field(default_factory=dict)
    windows: list[tuple[str, list[float]]] = field(default_factory=list)
    #: How many of the file's lines couldn't be read, and so aren't in any of it.
    unread: int = 0


def used(data_root: Path, today: date) -> Used:
    """What's used, from the file. A name that isn't on the lists is "other" (``usage_count.read``)."""
    found = usage_count.read(data_root)
    rows = [r for r in found.rows if r.day <= today]
    out = Used(today, min((r.day for r in rows), default=None), unread=found.unread)
    starts = [today - timedelta(days=n - 1) for n in FEATURE_SPANS]
    features: dict[str, list[int]] = {}
    hows: dict[str, Counter[str]] = {}
    windows: dict[str, list[float]] = {}
    for r in rows:
        if r.day < starts[-1]:
            continue
        inside = [i for i, start in enumerate(starts) if r.day >= start]
        if r.feature:
            counts = features.setdefault(r.feature, [0] * len(starts))
            hows.setdefault(r.feature, Counter())[r.how] += r.count
            for i in inside:
                counts[i] += r.count
        else:
            minutes = windows.setdefault(r.window, [0.0] * len(starts))
            for i in inside:
                minutes[i] += r.minutes
    out.features = sorted(features.items(), key=lambda kv: ([-n for n in reversed(kv[1])], usage_names.FEATURES[kv[0]]))
    out.hows = {f: sorted(c.items(), key=lambda kv: (-kv[1], kv[0])) for f, c in hows.items()}
    out.never = {flow: missing for flow, names in usage_names.WORKFLOWS.items()
                 if (missing := [f for f in names if f not in features and f != usage_names.OTHER])}
    out.windows = sorted(windows.items(), key=lambda kv: ([-n for n in reversed(kv[1])], usage_names.WINDOWS[kv[0]]))
    return out


def how_words(ways: list[tuple[str, int]]) -> str:
    """"key 12, wheel 3"."""
    return ", ".join(f"{usage_names.HOWS[h]} {n:,}" for h, n in ways)


def minutes_words(minutes: float) -> str:
    """Minutes as "3 h 5 min", "12 min", or "under 1 min"."""
    if minutes < 0.5:
        return "under 1 min" if minutes else "0"
    whole = round(minutes)
    return f"{whole // 60:,} h {whole % 60} min" if whole >= 60 else f"{whole} min"


def since_words(u: Used) -> str:
    """How long it's been counted, when that's less than the longest span."""
    if u.since is None:
        return "Nothing is counted yet. DocRepo counts while it runs, and writes it down every 10 minutes and as it quits."
    if (u.today - u.since).days + 1 < FEATURE_SPANS[-1]:
        return f"Counted since {u.since.isoformat()}, so the longer spans aren't full yet."
    return ""


def unread_words(u: Used) -> str:
    """What's left out, when a line of the file couldn't be read."""
    if not u.unread:
        return ""
    return (f"{u.unread:,} line{'s' if u.unread != 1 else ''} of the file couldn't be read, so what {'they say' if u.unread != 1 else 'it says'} "
            "isn't counted here.")


def features_markdown(u: Used) -> str:
    """Copy as Markdown (decision 1589): only the lists' names, dates and numbers."""
    spans = " | ".join(f"{n} days" for n in FEATURE_SPANS)
    out = [f"# What I use in DocRepo, as of {u.today.isoformat()}", "", KEEPS]
    for words in (since_words(u), unread_words(u)):
        if words:
            out += ["", words]
    if u.features:
        out += ["", "## Features, the most used first", "", f"| Feature | Workflow | {spans} | Reached by |", "|---|---|---:|---:|---:|---|"]
        out += [f"| {usage_names.FEATURES[f]} | {WORKFLOW_OF[f]} | {' | '.join(str(n) for n in counts)} | {how_words(u.hows[f])} |"
                for f, counts in u.features]
    if u.windows:
        out += ["", "## Minutes in front, by window", "", f"| Window | {spans} |", "|---|---:|---:|---:|"]
        out += [f"| {usage_names.WINDOWS[w]} | {' | '.join(f'{m:.0f}' for m in minutes)} |" for w, minutes in u.windows]
    if u.since is not None:
        out += ["", f"## Not used in the last {FEATURE_SPANS[-1]} days", ""]
        out += [f"- **{flow}:** {', '.join(usage_names.FEATURES[f] for f in missing)}" for flow, missing in u.never.items()] or ["Everything was used."]
    return "\n".join(out) + "\n"


WORKFLOW_OF = {f: flow for flow, names in usage_names.WORKFLOWS.items() for f in names}


def wheel_counts(data_root: Path, today: date) -> dict[str, list[int]]:
    """Each wheel command picked, with how many times in each of ``SPANS`` days up to ``today``."""
    out: dict[str, list[int]] = {}
    try:
        with (data_root / USAGE_LOG).open(encoding="utf-8", newline="") as f:
            rows = list(csv.DictReader(f))
    except (OSError, UnicodeDecodeError, csv.Error):
        return out
    for row in rows:
        try:
            day = date.fromisoformat(str(row.get("time") or "")[:10])
        except ValueError:
            continue
        command = str(row.get("command") or "").strip()
        command = RENAMED.get(command, command)  # a command since renamed counts under its new name (release 5.98)
        if command not in usage_names.WHEEL:  # only a wheel's own command is shown (release 5.322)
            command = usage_names.OTHER
        counts = out.setdefault(command, [0] * len(SPANS))
        for i, n in enumerate(SPANS):
            if today - timedelta(days=n - 1) <= day <= today:
                counts[i] += 1
    return out


def activity_counts(conn: sqlite3.Connection, today: date) -> dict[str, list[int]]:
    """Each kind of Activity line (its chip), with how many in each of ``SPANS`` days up to ``today``."""
    lines = Activity(Model(conn), today).lines(today - timedelta(days=max(SPANS) - 1), today)
    out: dict[str, list[int]] = {}
    for n_i, n in enumerate(SPANS):
        start = today - timedelta(days=n - 1)
        for kind, k in Counter(x.chip for x in lines if start <= x.day <= today).items():
            out.setdefault(kind, [0] * len(SPANS))[n_i] = k
    return out


def report(conn: sqlite3.Connection, data_root: Path, today: date) -> str:
    """The usage summary as Markdown: the features (release 5.322), the wheels' commands, then the Activity view's kinds, the
    most used first."""
    def table(title: str, counts: dict[str, list[int]], empty: str) -> list[str]:
        out = [f"## {title}", ""]
        if not counts:
            return out + [empty, ""]
        out += ["| | Last 7 days | Last 30 days |", "|---|---:|---:|"]
        for name, (week, month) in sorted(counts.items(), key=lambda kv: (-kv[1][1], -kv[1][0], kv[0])):
            out.append(f"| {name} | {week} | {month} |")
        return out + [""]

    out = [features_markdown(used(data_root, today)), f"# What's used, as of {today.isoformat()}", "",
           "Counts from the wheels' usage log and the Activity view, for the last 7 and 30 days. Nothing here was changed.", ""]
    out += table("The wheels' commands", wheel_counts(data_root, today), "No wheel was used in the last 30 days, or none is set up.")
    out += table("What was done (the Activity view)", activity_counts(conn, today), "Nothing in the last 30 days.")
    return "\n".join(out)
