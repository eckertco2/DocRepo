"""The registry of what a wheel's slot may name (releases 5.41 to 5.43; ``docs/ui-design/wheel-design.md``, decision 174).

One table: an ID, a title, typed arguments with their choices and defaults, and what it runs. A slot can name nothing else,
so a config can't start a program, and captured content can never become a command. It also feeds the Ctrl+K palette.
A command runs on the app (``docrepo.app.CaptureApp``). The agent window, when it comes, is one more row here, as the quick
summary (release 5.131) was.
"""
from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any

from docrepo.views import RETIRED_VIEWS, VIEWS
from docrepo.wheels_config import Arg, CommandSpec

if TYPE_CHECKING:
    from docrepo.app import CaptureApp

ICON_DIR = Path(__file__).resolve().parent / "icons"


def icon_names() -> set[str]:
    """The icons a slot may name: DocRepo's own."""
    return {p.stem for p in ICON_DIR.glob("*.svg")}


@dataclass(frozen=True)
class Registered:
    """A command: what a slot may say about it, and what it runs. ``gives_back``: it opens no window of its own, so the
    keyboard goes back to the window you were in."""

    spec: CommandSpec
    run: Callable[[CaptureApp, Mapping[str, Any]], None]
    gives_back: bool = False


def _capture_new(app: CaptureApp, args: Mapping[str, Any]) -> None:
    """An empty capture window (release 5.77, decision 337): since release 5.253 (decision 1156) another one beside a
    capture window holding words, up to four, and at four the last-used one, its capture to Drafts first. With "blank"
    false, the last-used capture window as it is, with that type checked."""
    if args["blank"]:
        app.host.blank(args["mode"])
    else:
        app.host.open(mode=args["mode"], keep=True)


def _capture_pin(app: CaptureApp, _args: Mapping[str, Any]) -> None:
    app.host.last.pin()  # the last-used capture window (release 5.253, decision 1157)


def _capture_selection(app: CaptureApp, _args: Mapping[str, Any]) -> None:
    app.wheels.capture_selection()


def _capture_meeting(app: CaptureApp, _args: Mapping[str, Any]) -> None:
    app.host.open(meeting=True)  # a command: another window beside one holding words (release 5.253, decision 1156)


def _capture_recent(app: CaptureApp, _args: Mapping[str, Any]) -> None:
    """Recent captures (release 5.158, the recent captures plan's decision 723): the last captures saved, and Enter opens one
    at its block on its notes page, where its words are worked on (decision 722)."""
    app.wheels.recent_captures()


def _today_new_item(app: CaptureApp, _args: Mapping[str, Any]) -> None:
    """Ctrl+Shift+D's command, not a way of its own (release 5.99, the consolidation plan's decision 393), on the last-used
    capture window (release 5.253)."""
    app.host.quick_task()


def _today_panel(app: CaptureApp, args: Mapping[str, Any]) -> None:
    app.wheels.today_panel(args["do"])


def _browse_view(app: CaptureApp, args: Mapping[str, Any]) -> None:
    app.show_browse(args["view"])


def _search_tasks(app: CaptureApp, args: Mapping[str, Any]) -> None:
    app.wheels.task_search(args["then"])


def _search_files(app: CaptureApp, _args: Mapping[str, Any]) -> None:
    app.wheels.file_search()


def _search_everything(app: CaptureApp, _args: Mapping[str, Any]) -> None:
    from docrepo.ui.search_scope import open_search  # Qt's, so imported when it's run

    app.show_browse()
    open_search(app.browse.search_box)  # clean each time (release 5.165, decision 769)


def _summary_open(app: CaptureApp, args: Mapping[str, Any]) -> None:
    """The quick summary (release 5.131, the quick summary plan's decision 517): its window, with the cursor in its box; with
    "set", the saved set of that name (release 5.149, decision 651)."""
    name = args.get("set", "")
    if name:
        app.wheels.quick_summary(set_name=name)
    else:
        app.wheels.quick_summary()


def _current_open(app: CaptureApp, _args: Mapping[str, Any]) -> None:
    """Back to the task you're working on (release 5.177, the current task plan's decision 829): its workspace, in front."""
    from docrepo.ui import current_ui

    current_ui.back_to_it(app.browse)


def _progress_log(app: CaptureApp, _args: Mapping[str, Any]) -> None:
    """Log progress (release 5.139, decision 583): its window, on a task, with no email. Since release 5.332 (decision 1631)
    the email being written in Outlook is its hotkey's alone."""
    app.wheels.log_progress(with_email=False)


def _glossary_lookup(app: CaptureApp, _args: Mapping[str, Any]) -> None:
    """The glossary lookup (release 5.172, the glossaries plan's decisions 807 and 808): a glossary's rows narrowed as
    they're typed; Enter copies a row's tag."""
    app.wheels.glossary_lookup()


def _mail_new(app: CaptureApp, _args: Mapping[str, Any]) -> None:
    """A new email (release 5.252, the group C plan's decisions 1146 to 1148): a task picked, Now's first, then a T-mail
    for it in Outlook; No task, a plain email."""
    app.wheels.compose("email")


def _meeting_invite(app: CaptureApp, _args: Mapping[str, Any]) -> None:
    """A meeting invite (release 5.252, decisions 1146, 1147, 1149 and 1150): a task picked, Now's first, then a new Outlook
    meeting request with its title as the subject; No task, a plain one."""
    app.wheels.compose("invite")


def _sort_review(app: CaptureApp, _args: Mapping[str, Any]) -> None:
    """Review the sort (release 5.264, the email intake's decision 1222): the latest sort's review, its Done screen once
    nothing waits, or "No sort yet"."""
    from docrepo.ui import sort_review

    sort_review.open_review(app.browse)


def _find_files_current(app: CaptureApp, _args: Mapping[str, Any]) -> None:
    """Find files for the task selected in the browse tool, or else the last one opened; with neither, task search, and
    picking a task opens its Find files. Its old name, task_view.current, still works (``wheels_config.RENAMED``)."""
    task = app.browse.current_task_for_view()
    if task:
        app.browse.open_task_view(task)
    else:
        app.wheels.task_search("find_files")


_ROWS = (
    Registered(CommandSpec("capture.new", "The capture window, blank", (Arg("mode", None, ("note", "new_task", "update")), Arg("blank", True, kind="bool"))), _capture_new),
    Registered(CommandSpec("capture.pin", "The pinned window"), _capture_pin),
    Registered(CommandSpec("capture.selection", "The pinned window with the current email or file"), _capture_selection),
    Registered(CommandSpec("capture.meeting", "Discussion or meeting"), _capture_meeting),
    Registered(CommandSpec("capture.recent", "Recent captures: Enter opens one on its notes page"), _capture_recent),
    Registered(CommandSpec("today.new_item", "A quick task on Today (Ctrl+Shift+D's command)"), _today_new_item),
    Registered(CommandSpec("today.panel", "The Today side panel", (Arg("do", "toggle", ("toggle", "open", "close")),)), _today_panel, gives_back=True),
    # A view that's gone (release 5.97: urgent) is still allowed, and leads where it went: the task tree, Urgent only.
    Registered(CommandSpec("browse.view", "The browse tool on a view", (Arg("view", "tasks", (*(v.id for v in VIEWS), *RETIRED_VIEWS)),)), _browse_view),
    # Task search's Enter opens the task, as Settings' Open a task in says, and Ctrl+Enter its Find files (release 5.258,
    # decision 1163, which supersedes 213 as release 5.43.1 changed it); "page", its old name, opened the task that way too.
    Registered(CommandSpec("search.tasks", "Task search", (Arg("then", "task", ("task", "find_files"),
                                                               renamed=(("task_view", "find_files"), ("page", "task"))),)),
               _search_tasks),
    Registered(CommandSpec("search.files", "File search"), _search_files),
    Registered(CommandSpec("search.everything", "Search everything"), _search_everything),
    Registered(CommandSpec("glossary.lookup", "Glossary lookup: Enter copies a row's tag"), _glossary_lookup),
    Registered(CommandSpec("find_files.current", "Find files for the current task"), _find_files_current),
    Registered(CommandSpec("summary.open", "The quick summary",(Arg("set", "", kind="text"),)), _summary_open),
    Registered(CommandSpec("progress.log", "Log progress on a task, with no email"), _progress_log),
    Registered(CommandSpec("current.open", "Back to the task you're working on"), _current_open),  # release 5.177, decision 829
    Registered(CommandSpec("mail.new", "A new email", ()), _mail_new),  # release 5.252, decision 1146
    Registered(CommandSpec("meeting.invite", "A meeting invite", ()), _meeting_invite),
    Registered(CommandSpec("sort.review", "Review the sort: the latest sort's emails, decisions and tasks"), _sort_review),  # release 5.264
)
REGISTRY: dict[str, Registered] = {r.spec.id: r for r in _ROWS}
SPECS: dict[str, CommandSpec] = {r.spec.id: r.spec for r in _ROWS}
