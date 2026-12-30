"""DocRepo's command line: ``python -m docrepo [--data-root PATH] COMMAND``."""
from __future__ import annotations

import argparse
import logging
import os
import sqlite3
import sys
from collections.abc import Callable
from contextlib import closing
from datetime import date, datetime, timedelta
from pathlib import Path
from time import perf_counter
from typing import TYPE_CHECKING

from docrepo import (__version__, backup, capacity, db, diagnose, hotkey, intake_try, outlook, prompts, search, sort_file,
                     tagged, tree_files, turns, unfiled_page)
from docrepo.config import (
    SETTINGS_FILE,
    Settings,
    SettingsError,
    app_dir,
    data_root_problem,
    init_data_root,
    location_file,
    make_safe_fs,
    read_location,
    resolve_data_root,
    save_location,
)
from docrepo.dates import monday_of
from docrepo.log_setup import setup_logging
from docrepo.model import Model
from docrepo.pages import write_pages
from docrepo.report import build_report
from docrepo.safe_fs import SafeFS, WriteRefused
from docrepo.sample import SAMPLE_AS_OF, SampleError, load_sample, read_sample, write_sample_files
from docrepo.sample_large import add_large_project, add_pins_and_uses
from docrepo.sample_scale import add_scale_extras, add_years

if TYPE_CHECKING:
    from docrepo.meeting_check import Report as NormalizeReport
    from docrepo.meeting_pack import Pack

log = logging.getLogger(__name__)

#: How many weeks the report's capacity table shows.
REPORT_WEEKS = 9


def as_of(value: str) -> datetime:
    """``YYYY-MM-DD`` or ``YYYY-MM-DD HH:MM``, for --as-of."""
    try:
        return datetime.strptime(value, "%Y-%m-%d %H:%M") if " " in value.strip() else datetime.strptime(value, "%Y-%m-%d")
    except ValueError:
        raise argparse.ArgumentTypeError(f"{value!r} isn't YYYY-MM-DD or YYYY-MM-DD HH:MM") from None


def a_date(value: str) -> date:
    """``YYYY-MM-DD``, for --week."""
    try:
        return date.fromisoformat(value)
    except ValueError:
        raise argparse.ArgumentTypeError(f"{value!r} isn't YYYY-MM-DD") from None


def a_count(value: str) -> int:
    """A whole number from 1 to 10, for --years."""
    if not value.strip().isdigit() or not 1 <= int(value) <= 10:
        raise argparse.ArgumentTypeError(f"{value!r} isn't a whole number from 1 to 10")
    return int(value)


def some_check(text: str) -> int:
    """One of invite-try's checks, by its number; ``invite_try.refusal`` says which there are."""
    if text.isdecimal():
        return int(text)
    raise argparse.ArgumentTypeError("a check is a number")


def some_days(value: str) -> int:
    """A whole number of days from 1 to 60, for calendar-try's --days."""
    if not value.strip().isdigit() or not 1 <= int(value) <= 60:
        raise argparse.ArgumentTypeError(f"{value!r} isn't a whole number from 1 to 60")
    return int(value)


def some_items(value: str) -> int:
    """A whole number of items from 1 to ``intake_try.MOST``, for email-intake's --count."""
    if not value.strip().isdigit() or not 1 <= int(value) <= intake_try.MOST:
        raise argparse.ArgumentTypeError(f"{value!r} isn't a whole number from 1 to {intake_try.MOST}")
    return int(value)


def build_parser() -> argparse.ArgumentParser:
    """The command line's commands and their options."""
    parser = argparse.ArgumentParser(prog="docrepo", description="Capture and organize work notes, tasks and documents.")
    parser.add_argument("--version", action="version", version=f"DocRepo {__version__}")
    parser.add_argument("--data-root", metavar="PATH", help="use this data root instead of the recorded one (for development and testing)")
    commands = parser.add_subparsers(dest="command", required=True, metavar="COMMAND")
    commands.add_parser("where", help="show which data root DocRepo uses, and why")
    set_root = commands.add_parser("set-data-root", help="record where your data root is")
    set_root.add_argument("path")
    commands.add_parser("init", help="create the data root's folders, default settings and database")
    try_write = commands.add_parser("try-write", help="check whether DocRepo may write a test file at PATH")
    try_write.add_argument("path")
    as_of_help = "work as if it were this date (and time), YYYY-MM-DD or \"YYYY-MM-DD HH:MM\", for testing"
    sample = commands.add_parser("load-sample", help="fill a new, empty data root with the made-up sample data, for trying DocRepo")
    sample.add_argument("--as-of", type=as_of, metavar="WHEN", help=f"{as_of_help} (default: the sample's own date, 2026-10-08 07:58)")
    sample.add_argument("--large", action="store_true", help="add a large made-up project, Line 2 debottleneck, for trying Find files at scale")
    sample.add_argument("--years", type=a_count, metavar="N", help="add N years of a lead engineer's made-up work, ending on the sample's "
                                                                    "date, for timing DocRepo at scale (release 5.126): per year 500 tasks, "
                                                                    "5,000 captures, 2,500 documents and 30,000 status-log rows")
    demo = commands.add_parser("load-demo", help="fill a new, empty data root, named with --data-root, with made-up work for showing DocRepo")
    demo.add_argument("--set", default="plant", metavar="NAME", help="which made-up set (default: plant)")
    demo.add_argument("--as-of", type=as_of, metavar="WHEN", help=f"{as_of_help}: the day its dates are counted from (default: now)")
    demo.add_argument("--copilot-folder", metavar="PATH", help="record Copilot's folder in the demo's settings; nothing is written there")
    rebuild = commands.add_parser("rebuild", help="rebuild the capacity calendar, every generated page and the search index")
    rebuild.add_argument("--as-of", type=as_of, metavar="WHEN", help=as_of_help)
    report = commands.add_parser("report", help="print capacity, days until due, lists, labels, raw text logs and agendas")
    report.add_argument("--as-of", type=as_of, metavar="WHEN", help=as_of_help)
    report.add_argument("--week", type=a_date, metavar="DATE", help="break this week's hours down by task (default: this week)")
    commands.add_parser("app", help="start the capture app: the tray icon, the hotkey and the capture window (use pythonw for no console)")
    commands.add_parser("browse", help="open the browse tool, starting the app if it isn't running (use pythonw for no console)")
    commands.add_parser("backup", help="back up docs.db and the data root's files to the backup folder now")
    usage = commands.add_parser("usage", help="which features are used, how often and how they're reached, and the time in each kind of window, over 7, 30 and 90 days; "
                                             "then the wheels' commands and the Activity view's kinds. It changes nothing")
    usage.add_argument("--as-of", type=as_of, metavar="WHEN", help=as_of_help)
    commands.add_parser("check", help="check the data root against docs.db: missing capture.md files, extracted text and saved files, "
                                      "the search index and SQLite's quick check. It changes nothing, and writes its list to System\\check-<date>.md")
    commands.add_parser("dump", help="write every table of docs.db as JSON into System\\export\\<date>, for reading outside DocRepo. It reads docs.db "
                                     "and changes nothing in it")
    timings = commands.add_parser("timings", help="time loading, the view counts, search, a task page, a task's preview on hover (release 5.200), saving, a drop on a Today bin and a "
                                                  "move on the Priorities board (release 5.159), a state change (release 5.163), the task tree, the Timeline, "
                                                  "the daily work and rebuild against their budgets (release 5.126). It reads docs.db, changes "
                                                  "nothing, prints counts and times only, and keeps them in System\\diagnostics")
    timings.add_argument("--words", default=None, metavar="WORDS", help="the three words Search everything is timed with "
                                                                         "(default: \"pump seal drawing\"). They aren't printed")
    timings.add_argument("--as-of", type=as_of, metavar="WHEN", help=as_of_help)
    # Release 5.178 (the today docked plan's decision 836): for the corporate computer, never this one.
    try_bar = commands.add_parser("appbar-try", help="try docking at a screen edge (release 5.178): a plain strip, registered with Windows as "
                                                     "an app bar for a while and given back, with the screen's working area before, during "
                                                     "and after; kept in System\\diagnostics. It opens a window")
    try_bar.add_argument("--side", choices=("left", "right"), default="right", help="which edge of the main screen (default: right)")
    try_bar.add_argument("--width", type=int, default=240, help="the strip's width in pixels (default: 240)")
    try_bar.add_argument("--seconds", type=float, default=30, help="how long it's kept (default: 30)")
    try_bar.add_argument("--leave", action="store_true", help="end without giving it back, to see what Windows does with it")
    try_bar.add_argument("--check", action="store_true", help="only report the working area now: run it after --leave")
    # Release 5.198 (the fixes plan of 2026-11-20, decision 879): for the corporate computer, never this one.
    try_outlook = commands.add_parser("outlook-try", help="try Outlook's windows coming to the front (release 5.198): a click in a small "
                                                          "window of its own opens a blank draft, addressed to nobody and closed without "
                                                          "saving, and says whether it came to the front on the pointer's monitor; then, "
                                                          "with a reply to yourself in the reading pane, it asks before popping it out "
                                                          "and sending it, and sends nothing without your yes. Kept in System\\diagnostics. "
                                                          "It opens a window")
    try_outlook.add_argument("--seconds", type=float, default=3, help="how long the blank draft stays open before it's closed (default: 3)")
    # Release 5.224 (the calendar agendas plan, decisions 979 and 1000): for the corporate computer, with Outlook open.
    try_calendar = commands.add_parser("calendar-try", help="time reading your Outlook calendar ahead (release 5.224): each of the "
                                                            "next days in a Restrict of its own, then all of them in one, each "
                                                            "way twice. It never starts Outlook and writes nothing to it, prints "
                                                            "counts and times only, no subject, place or name, and keeps them in "
                                                            "System\\diagnostics")
    try_calendar.add_argument("--days", type=some_days, default=outlook.TRY_DAYS, metavar="N",
                              help=f"how many days from today (default: {outlook.TRY_DAYS})")
    # Release 5.310 (the meeting workspace's build plan, decision 1497): for the corporate computer, with Outlook open.
    commands.add_parser("email-try", help="try formatted words in Outlook (release 5.310): two new emails, addressed to nobody, with "
                                          "the same made-up words put in two ways above your signature, left open for you to look "
                                          "at and close. It never sends or saves one, and keeps in System\\diagnostics whether each "
                                          "way worked, how long it took and whether your signature is still there, never its words")
    # Release 5.332 (the Log progress over Outlook plan, decision 1633): for the corporate computer, with Outlook open.
    try_invite = commands.add_parser("invite-try", help="try what Outlook does with a meeting invite (release 5.332): the checks named, "
                                                        "run by number; with none, it lists them. It makes invites of its own, "
                                                        "made up, and sends one only to you alone, each at your typed yes. It "
                                                        "never saves one, and keeps in System\\diagnostics codes, counts and yes "
                                                        "or no only, no name, subject or address")
    try_invite.add_argument("checks", nargs="*", type=some_check, metavar="CHECK", help="the checks to run")
    # Release 5.250 (the agent window plan's release A, decisions 1121 and 1122): for the corporate computer, Copilot CLI signed in.
    commands.add_parser("agent-try", help="try Copilot CLI the way the agent window will drive it (release 5.250): nine steps in "
                                          "the data root, where the agents are, with fixed made-up prompts, each in a minute at most. "
                                          "It prints counts, times, names of kinds and versions only, no reply, path or name, "
                                          "and keeps them in System\\diagnostics")
    # Release 5.262 (the email intake plan's release A, decisions 1189 to 1193): for the corporate computer, with Outlook open.
    intake = commands.add_parser("email-intake", help="try pulling your email into DocRepo (release 5.262), with --try: the newest "
                                                      "items of the Inbox, Sent Items and each --folder, each email copied whole "
                                                      "to DocRepo's scratch file with Outlook's own copy and read back, each step "
                                                      "timed, then one email's save timed on a copy of docs.db in memory. It never "
                                                      "starts Outlook and changes nothing in it, prints counts, times and sizes "
                                                      "only, no folder's name, subject, sender or address, and keeps them in "
                                                      "System\\diagnostics")
    intake.add_argument("--try", dest="try_out", action="store_true", required=True,
                        help="run the try-out (release 5.262; the intake itself is a later release)")
    intake.add_argument("--folder", action="append", default=[], metavar="PATH",
                        help="also a folder of your default mailbox, by its path under the mailbox as Outlook's folder pane "
                             "shows it, such as \"Inbox\\Vendors\" or \"Projects/Alpha\" (any case); give it once for each "
                             "folder. The report calls them folder 1, folder 2 and so on, in this order, never by name")
    intake.add_argument("--count", type=some_items, default=intake_try.TRY_COUNT, metavar="N",
                        help=f"how many of each folder's newest items to read (default: {intake_try.TRY_COUNT}; at most "
                             f"{intake_try.MOST})")
    commands.add_parser("make-shortcut", help="make DocRepo.lnk, to move into your Startup folder so DocRepo starts when you sign in")
    set_hotkey = commands.add_parser("set-hotkey", help="choose the capture window's hotkey, such as \"Ctrl+Alt+Space\"")
    set_hotkey.add_argument("keys")
    check = commands.add_parser("outlook-check", aliases=["troubleshoot"],
                                help="check each step of reading the email selected in Outlook, and save a troubleshooting report to bring to the personal computer")
    check.add_argument("--try-category", action="store_true",
                       help="also add the category DocRepo test to the selected email, then put its categories back (release 5.33)")
    check.add_argument("--try-t-mail", action="store_true",
                       help="also make a new email and a reply, read their conversation index, and close them without saving (release 5.101); "
                            "since release 5.207, also a reply filled with three made-up lines, closed without saving")
    check.add_argument("--try-inbox", action="store_true",
                       help="also read the default Inbox's newest 500 emails' conversation index, time received and place, and nothing "
                            "else of them, and say how many share the selected email's conversation (release 5.207)")
    email_ids = commands.add_parser("email-ids", help="read each saved email's Outlook identifiers from its .msg file and record them, so its "
                                                      "conversation follows its capture's task. It never changes a .msg file")
    email_ids.add_argument("--dry-run", action="store_true", help="count what it would record, and record nothing; since release 5.207, "
                                                                  "also count what the saved emails hold (numbers only)")
    tree_check = commands.add_parser("tree-check", help="check a tree file or an edit file and print what's wrong with it. It changes nothing")
    tree_check.add_argument("file")
    tree_prompt = commands.add_parser("tree-prompt", help="print the prompt for an LLM to write a tree file, or with --edit, to change an exported tree. It changes nothing")
    tree_prompt.add_argument("--edit", metavar="ID", help="a task's ID, or a template's number: print the edit prompt for it, holding the tree as it stands")
    tree_export = commands.add_parser("tree-export", help="print a task tree or a template as a tree file. It changes nothing")
    tree_export.add_argument("id", metavar="ID", help="a task's ID, or a template's number")
    make = commands.add_parser("consultant-make", help="make a consultant from a task: the text of every document on it and the tasks under it, "
                                                       "by section, with an index and the files VS Code needs to offer it as an agent, in "
                                                       "Consultants\\<name>. Run again, it makes it again")
    make.add_argument("task", metavar="TASK", help="the task's ID, such as T000012")
    make.add_argument("--name", required=True, help="the consultant's name, such as \"Pump manuals consultant\"")
    make.add_argument("--pdf-layout", action="store_true", help="read each PDF page with its columns kept in place, which can keep a table's rows together")
    status = commands.add_parser("consultant-status", help="say what changed since a consultant was made (every consultant, with no name). It changes nothing")
    status.add_argument("name", nargs="?", help="the consultant's name")
    check = commands.add_parser("consultant-check", help="check the map an LLM wrote for a consultant in Copilot's folder (its catalogue, vocabulary, "
                                                         "topics and exam) against its documents. With --keep, the pages with no problems are kept in its map folder")
    check.add_argument("name", help="the consultant's name")
    check.add_argument("--keep", action="store_true", help="keep each page that has no problems")
    turns_check = commands.add_parser("turns-check", help="read a transcript into numbered turns and say which format it was read as, "
                                                          "with counts only (release 5.233). It needs no data root and changes nothing")
    turns_check.add_argument("file")
    # Release 5.263 (the sorter's side; the design workspace's docs/mods/email-intake-plan.md, decisions 1202 and 1203).
    sort_check = commands.add_parser("sort-check", help="check a sort file DocRepo sorter wrote (release 5.263) against DocRepo's "
                                                        "records and the emails' own words, and print counts only. It reads "
                                                        "docs.db without changing it, changes nothing, and acts on nothing in "
                                                        "the file")
    sort_check.add_argument("file", help="the sort file, such as email-sort-2026-12-10-0742.json in Copilot's folder")
    # Release 5.234 (the design workspace's docs/mods/meeting-processing-plan.md, stage B, decisions 1019 and 1020): the
    # knowledge base's commands for an agent. Each reads docs.db without changing it and writes its pack in System\Agent.
    kb = commands.add_parser("kb", help="the knowledge base's commands for an agent: each reads docs.db without changing it, writes "
                                        "its pack in System\\Agent in the data root, and changes nothing else but this: kb "
                                        "meeting writes the data root's agent files (since release 5.288) and retires the agent "
                                        "folder's old ones, makes Config\\vocabulary.md when it's missing, and "
                                        "--confirm-as-proposed keeps Imports\\<meeting ID>-confirmed.json. The owner keeps a "
                                        "meeting's record with meeting-keep, which isn't a kb command: it writes docs.db")
    kb_commands = kb.add_subparsers(dest="kb_command", required=True, metavar="KB_COMMAND")
    kb_meeting = kb_commands.add_parser("meeting", help="write a meeting's pack for Copilot's meeting agents (release 5.234): its "
                                                        "notes, its transcript in numbered turns, People and the vocabulary, in "
                                                        "System\\Agent\\meetings\\<meeting ID>. Run again, it writes it again. "
                                                        "It makes Config\\vocabulary.md, the owner's table of terms, when it's "
                                                        "missing (release 5.244), and never changes it")
    kb_meeting.add_argument("meeting", metavar="MEETING", help="the meeting's ID, such as T000123")
    kb_meeting.add_argument("--tier", choices=("light", "full"),
                            help="the record's tier (default: full with a transcript, light without)")
    kb_meeting.add_argument("--transcript", metavar="NAME", help="which of its transcripts, such as transcript-2.md (default: the one you confirmed, else the newest)")
    # Release 5.247 (stage D, decisions 1025 and 1032): the normalize file checked, and confirmed until the Confirm window.
    normalize = kb_meeting.add_mutually_exclusive_group()
    normalize.add_argument("--check", action="store_true",
                           help="check the meeting's files in Copilot's folder, in the steps' order: meeting-normalize's "
                                "against the transcript it names, People and the vocabulary (release 5.247), then "
                                "meeting-reconcile's record and proposals against the meeting, its turns, People and the "
                                "tag list (release 5.267); print counts and codes only. It writes nothing, the pack "
                                "included")
    normalize.add_argument("--confirm-as-proposed", action="store_true",
                           help="until the Confirm window: takes the speaker map and every correction as the agent "
                                "proposed them, after the check, keeps that in Imports\\<meeting ID>-confirmed.json and "
                                "writes the pack with its clean transcript (release 5.247). It adds no spelling anywhere")
    # Release 5.267 (stage F, decisions 1246 and 1247): Keep, the owner's command, never a kb flag.
    keep = commands.add_parser("meeting-keep", help="keep the meeting record meeting-reconcile wrote in Copilot's folder on the "
                                                    "meeting, after checking it (the owner's command: it writes docs.db). It "
                                                    "saves it as record.md (then record-2.md; never over a file) in the "
                                                    "meeting's Files folder, and makes its abstract the meeting's summary "
                                                    "when it has none (release 5.267)")
    keep.add_argument("meeting", metavar="MEETING", help="the meeting's ID, such as T000123")
    keep.add_argument("--summary", choices=("replace",),
                      help="replace: make the record's abstract the meeting's summary even when it has one")
    return parser


def main(argv: list[str] | None = None) -> int:
    """Run one command. Its exit code: 0 when it worked, 1 when it couldn't (said on stderr)."""
    args = build_parser().parse_args(argv)
    try:
        return COMMANDS[args.command](args)
    except (WriteRefused, SettingsError, db.DatabaseError, SampleError, sqlite3.Error) as e:
        print(e, file=sys.stderr)
        return 1


def _data_root(args: argparse.Namespace) -> Path | None:
    choice = resolve_data_root(args.data_root)
    if choice.path is None:
        print("No data root is set yet. Set one with: python -m docrepo set-data-root PATH", file=sys.stderr)
    return choice.path


def _open(args: argparse.Namespace) -> tuple[Path, Settings, SafeFS, sqlite3.Connection] | None:
    """The data root, its settings, a SafeFS and docs.db, with logging started. None if it isn't set up yet."""
    root = _data_root(args)
    if root is None:
        return None
    if not (root / SETTINGS_FILE).exists():
        print(f"{root} isn't set up yet. Run: python -m docrepo init", file=sys.stderr)
        return None
    settings = Settings.load(root)
    fs = make_safe_fs(root, settings)
    setup_logging(fs, root)
    return root, settings, fs, db.connect(fs, root)


def cmd_where(args: argparse.Namespace) -> int:
    """Say which data root DocRepo uses, what chose it, and whether it's set up."""
    choice = resolve_data_root(args.data_root)
    print(f"Location file: {location_file()}")
    if choice.path is None:
        print("Data root: not set yet. Set one with: python -m docrepo set-data-root PATH")
        return 1
    print(f"Data root: {choice.path}")
    print(f"Chosen by: {choice.source}")
    problem = data_root_problem(choice.path, allow_code_dir=True)
    if problem:
        print(f"Warning: {problem}.")
    ready = (choice.path / SETTINGS_FILE).exists()
    print("Status: ready" if ready else "Status: not set up yet. Run: python -m docrepo init")
    return 0


def cmd_set_data_root(args: argparse.Namespace) -> int:
    """Record where the data root is, after checking it isn't in OneDrive or the code folder."""
    path = Path(args.path)
    problem = data_root_problem(path)
    if problem:
        print(f"Can't use {path} as the data root: {problem}.", file=sys.stderr)
        return 1
    file = save_location(path)
    print(f"Data root set to {path}. Recorded in {file}.")
    if not (path / SETTINGS_FILE).exists():
        print("Next, create it with: python -m docrepo init")
    return 0


def cmd_init(args: argparse.Namespace) -> int:
    """Make the data root's folders, default settings and database."""
    root = _data_root(args)
    if root is None:
        return 1
    problem = data_root_problem(root, allow_code_dir=True)
    if problem:
        print(f"Can't use {root} as the data root: {problem}.", file=sys.stderr)
        return 1
    created = init_data_root(root)
    fs = make_safe_fs(root, Settings.load(root))
    setup_logging(fs, root)
    created += prompts.write_defaults(fs, root)
    if not db.db_path(root).exists():
        created.append(db.db_path(root))
    db.connect(fs, root).close()
    log.info("init: data root ready, %d folders or files created", len(created))
    print(f"Data root ready: {root}")
    for item in created:
        print(f"  created {item}")
    return 0


def cmd_try_write(args: argparse.Namespace) -> int:
    """Write a small test file at a path if DocRepo may, to check the guard."""
    root = _data_root(args)
    if root is None:
        return 1
    fs = make_safe_fs(root, Settings.load(root))
    if (root / SETTINGS_FILE).exists():
        setup_logging(fs, root)
    target = Path(args.path)
    try:
        fs.write_text(target, "DocRepo write test.\n")
    except WriteRefused as e:
        print(f"Refused. {e}")
        return 1
    print(f"Allowed. Wrote {target}")
    return 0


def _rebuild(conn: sqlite3.Connection, root: Path, settings: Settings, fs: SafeFS, when: datetime) -> tuple[int, int]:
    rows = capacity.rebuild_all(conn, when.date(), settings)
    pages = write_pages(Model(conn), root, fs, when.date(), when, all_cards=True)  # every file's card (release 5.254)
    tagged.use_settings(conn, settings, match=False)  # release 5.80: the tag patterns in settings.json; the rebuild matches them
    search.rebuild(conn, root)
    return rows, pages


def cmd_load_sample(args: argparse.Namespace) -> int:
    """Fill a new, empty data root with the made-up sample data."""
    opened = _open(args)
    if opened is None:
        return 1
    root, settings, fs, conn = opened
    with closing(conn):
        when = args.as_of or SAMPLE_AS_OF
        data = add_large_project(read_sample()) if args.large else None
        if args.years:  # release 5.126: years of made-up work, for the timing budgets
            data = add_years(data or read_sample(), args.years)
        load_sample(conn, data)
        if args.large:
            add_pins_and_uses(conn)
        if args.years:
            add_scale_extras(conn, data)
        if settings.me is None:
            settings.me = "P001"
            settings.save(fs, root)
        files = write_sample_files(conn, root, fs, data)
        rows, pages = _rebuild(conn, root, settings, fs, when)
    log.info("load-sample: sample data loaded as of %s, %d files, %d calendar rows, %d pages", when, files, rows, pages)
    print(f"Loaded the sample data into {root}, as of {when:%Y-%m-%d %H:%M}.")
    print(f"  {files} capture.md and extracted.txt files, {rows} capacity calendar rows, {pages} generated pages.")
    print("  The sample's emails, attachments and saved files aren't made, so links to them don't open.")
    return 0


def _demo_problem(args: argparse.Namespace) -> str | None:
    """Why ``load-demo`` can't fill the data root it's given (decision 1546), checked without writing anything."""
    from docrepo import sample_demo  # the meeting steps come with it, so it's read only here

    if not args.data_root:
        return "load-demo fills only a data root you name: python -m docrepo --data-root PATH load-demo"
    root = resolve_data_root(args.data_root).path
    recorded = read_location()
    if recorded is not None and os.path.normcase(os.path.abspath(recorded)) == os.path.normcase(root):
        return f"{root} is your own data root. Name another folder for the demo."
    problem = data_root_problem(root, allow_code_dir=True)
    if problem:
        return f"Can't use {root} as the data root: {problem}."
    if root.exists() and not (root / SETTINGS_FILE).exists() and (not root.is_dir() or any(root.iterdir())):
        return f"{root} has other files in it. Name a folder that's new or empty."
    if not sample_demo.is_blank(root):
        return f"{root} already holds data. Load the demo only into a new, empty data root."
    return None


def cmd_load_demo(args: argparse.Namespace) -> int:
    """Fill a new, empty data root with a made-up set, for showing DocRepo (release 5.317, decisions 1539 to 1547)."""
    from docrepo import sample_demo

    demo = sample_demo.read_set(args.set)
    problem = _demo_problem(args)
    if problem:
        print(problem, file=sys.stderr)
        return 1
    root = resolve_data_root(args.data_root).path
    init_data_root(root)
    prompts.write_defaults(make_safe_fs(root, Settings.load(root)), root)
    opened = _open(args)
    if opened is None:
        return 1
    root, settings, fs, conn = opened
    when = args.as_of or datetime.now().replace(second=0, microsecond=0)
    with closing(conn):
        sample_demo.quiet_settings(settings, demo, os.path.abspath(args.copilot_folder) if args.copilot_folder else None)
        settings.save(fs, root)
        made = sample_demo.load(conn, root, fs, settings, demo, when)
        _rebuild(conn, root, settings, fs, when)
        counts = {t: conn.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] for t in ("tasks", "people", "captures", "documents")}  # noqa: S608 - table names of DocRepo's own
    log.info("load-demo: %s loaded as of %s, %s", args.set, when, counts)
    print(f"Loaded {demo.data['title']} into {root}, as of {when:%Y-%m-%d %H:%M}. All of it is made up.")
    print(f"  {counts['tasks']} tasks, {counts['people']} people, {counts['captures']} captures, {counts['documents']} files and links.")
    for line in made.problems:
        print(f"  Problem: {line}")
    print(f"Files to drag onto the capture window: {demo.downloads}")
    for m in demo.meetings():
        if not m.get("process"):
            print(f"{m['name']} is {made.meetings[m['folder']]}. With no Copilot, its answers are in: {demo.answers(m)}")
            there = sorted(p.name for p in Path(settings.copilot_folder).glob(f"{m['id']}-*")) if settings.copilot_folder else []
            if there:  # another data root's, maybe the owner's own: its meeting would be read as the demo's
                print(f"  Careful: Copilot's folder already has files for {m['id']}: {', '.join(there)}. Give the demo an empty folder of its own.")
    print("Quit any DocRepo that's running, then start it on the demo:")
    print(f'  "{sys.executable}" -m docrepo --data-root "{root}" browse')
    return 0


def cmd_rebuild(args: argparse.Namespace) -> int:
    """Rebuild the capacity calendar, every generated page and the search index."""
    opened = _open(args)
    if opened is None:
        return 1
    root, settings, fs, conn = opened
    with closing(conn):
        when = args.as_of or datetime.now().replace(second=0, microsecond=0)
        rows, pages = _rebuild(conn, root, settings, fs, when)
    log.info("rebuild: %d calendar rows, %d pages written, as of %s", rows, pages, when)
    print(f"Rebuilt the capacity calendar ({rows} rows), wrote {pages} changed pages and rebuilt the search index, "
          f"as of {when:%Y-%m-%d %H:%M}.")
    return 0


def cmd_report(args: argparse.Namespace) -> int:
    """Print what DocRepo works out: capacity, days until due, lists, labels, raw text logs and agendas."""
    opened = _open(args)
    if opened is None:
        return 1
    _root, settings, _fs, conn = opened
    with closing(conn):
        today = (args.as_of or datetime.now()).date()
        first = monday_of(today)
        weeks = [first + timedelta(weeks=i) for i in range(REPORT_WEEKS)]
        text = build_report(conn, Model(conn), today, settings, weeks, monday_of(args.week) if args.week else first)
    _utf8_stdout()  # report > report.md is UTF-8
    print(text)
    return 0


def _utf8_stdout() -> None:
    """Saved to a file, output is UTF-8. A console that can't show "→" gets "?" rather than an error."""
    if hasattr(sys.stdout, "reconfigure"):
        if sys.stdout.isatty():
            sys.stdout.reconfigure(errors="replace")
        else:
            sys.stdout.reconfigure(encoding="utf-8")


def _tree_of(conn: sqlite3.Connection, ident: str, when: datetime) -> dict:
    """A task's or a template's tree file, by its ID or number."""
    return tree_files.export_template(conn, int(ident), when) if ident.isdigit() else tree_files.export_task(conn, ident, when)


def cmd_tree_check(args: argparse.Namespace) -> int:
    """Check a tree file or an edit file and print what's wrong with it. 1 when it has problems."""
    opened = _open(args)
    if opened is None:
        return 1
    _root, settings, _fs, conn = opened
    with closing(conn):
        try:
            text = tree_files.read_file(Path(args.file))
        except (OSError, ValueError) as e:
            print(f"Can't read {args.file}: {e}", file=sys.stderr)
            return 1
        problems, warnings, said = tree_files.check_text(conn, settings, text, datetime.now())
    _utf8_stdout()
    if said:
        print(said)
    for line in problems:
        print(f"Problem: {line}")
    for line in warnings:
        print(f"Warning: {line}")
    print(f"{len(problems)} problems, {len(warnings)} warnings." if problems or warnings else "No problems.")
    return 1 if problems else 0


def _open_read_only(args: argparse.Namespace) -> tuple[Path, Settings, SafeFS, sqlite3.Connection] | None:
    """The data root, its settings, a SafeFS and docs.db opened read-only, with logging started (the knowledge base's
    decision 109): what a ``kb`` command reads. None, said on stderr, when it isn't set up, or docs.db is at a schema this
    DocRepo doesn't read: a ``kb`` command never upgrades it."""
    root = _data_root(args)
    if root is None:
        return None
    if not (root / SETTINGS_FILE).exists():
        print(f"{root} isn't set up yet. Run: python -m docrepo init", file=sys.stderr)
        return None
    settings = Settings.load(root)
    fs = make_safe_fs(root, settings)
    setup_logging(fs, root)
    try:
        conn = db.connect_read_only(root)
        version = db.schema_version(conn)
    except sqlite3.OperationalError:
        print(f"{root} has no docs.db to read. Run: python -m docrepo init", file=sys.stderr)
        return None
    if version != db.SCHEMA_VERSION:
        conn.close()
        then = ("Start DocRepo once, so it brings docs.db up to date, then run this again." if version < db.SCHEMA_VERSION
                else "It was written by a newer DocRepo: bring this one up to date first.")
        print(f"docs.db is at schema {version}, and this DocRepo reads {db.SCHEMA_VERSION}. {then}", file=sys.stderr)
        return None
    conn.row_factory = sqlite3.Row
    return root, settings, fs, conn


def cmd_kb(args: argparse.Namespace) -> int:
    """The knowledge base's commands for an agent (release 5.234 on)."""
    return KB_COMMANDS[args.kb_command](args)


def cmd_kb_meeting(args: argparse.Namespace) -> int:
    """Write a meeting's pack (release 5.234): print where it is and its counts, at most ten lines, with no title, name
    or words of the meeting (decision 1020). 1 when it can't be made."""
    from docrepo import meeting_pack

    opened = _open_read_only(args)
    if opened is None:
        return 1
    root, settings, fs, conn = opened
    meeting_id = args.meeting.strip().upper()
    if args.check:
        with closing(conn):
            return _kb_meeting_check(args, root, settings, conn, meeting_id)
    if args.confirm_as_proposed:
        with closing(conn):
            return _kb_meeting_normalize(args, root, settings, fs, conn, meeting_id)
    with closing(conn):
        try:
            pack = meeting_pack.build(conn, root, settings, fs, meeting_id, args.tier, args.transcript)
        except meeting_pack.PackError as e:
            print(e, file=sys.stderr)
            return 1
    _utf8_stdout()
    print("\n".join(_within_ten(pack.lines(), _meeting_next(pack, settings))))
    return 0


def _within_ten(lines: list[str], next_line: str) -> list[str]:
    """At most ten lines (decision 1020), the next step always last (release 5.283, decision 1371). When there are more,
    the pack's counts give way first, its notes and attendees, then its people and vocabulary (unless the vocabulary
    file has rows that can't be read), then the lines before the last."""
    keep = list(lines)
    for gives_way in (lambda line: line.startswith("Notes: "),
                      lambda line: line.startswith("People: ") and "can't be read" not in line):
        if len(keep) < 10:
            break
        keep = [line for line in keep if not gives_way(line)]
    return [*keep[:9], next_line]


def _meeting_next(pack: Pack, settings: Settings) -> str:
    """The one next step for a meeting's run (release 5.283, decision 1371), from what's waiting: always the step that's
    needed, a command that checks before it acts rather than a check of its own, and a chat's prompt file
    (``/meeting-extract T000123``) with its agent named for when prompt files aren't offered. Prepare's result holds
    these same words (release 5.287, ``meeting_prepare.next_step``), which Process with Copilot shows as its own steps
    since release 5.297. The workspace to open is the data root's
    ``DocRepo.code-workspace`` since release 5.288 (decision 1406), where every agent is, named by
    ``agent_files.workspace_file``."""
    from docrepo import agent_files, agent_pack, meeting_pack

    m = pack.meeting
    if not settings.copilot_folder:
        return "Copilot's folder isn't set in Settings: set it, then run this again, so the agents have a place to write."
    if pack.record_waiting or pack.proposals_waiting:
        return f"Next: keep the record with meeting-keep {m}, which checks it first."
    if pack.normalize_waiting:
        return f"Next: confirm meeting-normalize's file with kb meeting {m} --confirm-as-proposed, which checks it first."
    if pack.confirmed_at and pack.extract_waiting:
        return f"Next: in a new chat, /meeting-reconcile {m} (or pick the meeting-reconcile agent)."
    if pack.confirmed_at:
        return (f"Next: in a new chat, /meeting-extract {m} (or pick the meeting-extract agent); then, in another, "
                f"/meeting-reconcile {m}.")
    data_root = pack.folder.parents[len(agent_pack.PACK_ROOT.parts) + 1]  # the pack: System\Agent\meetings\<meeting ID>
    workspace = agent_files.workspace_file(data_root)
    # Release 5.319 (a meeting processed in one run, decision 1567): meeting-process's command first, as the guide offers
    # it, then the step's own.
    agent = "meeting-reconcile" if pack.mode == meeting_pack.NOTES_ONLY else "meeting-normalize"
    return (f"Next: in VS Code, open {workspace}, and in a new chat, /meeting-process {m} (or pick the meeting-process "
            f"agent). Or step by step: /{agent} {m} first.")


def _kb_meeting_check(args: argparse.Namespace, root: Path, settings: Settings, conn: sqlite3.Connection,
                      meeting_id: str) -> int:
    """``kb meeting --check`` (releases 5.247 and 5.267; decision 1245): check each of the meeting's files in Copilot's
    folder, in the steps' order: meeting-normalize's (only when the meeting has a transcript), then meeting-reconcile's
    record and proposals, each under its own lines of counts and codes, at most ten each; one missing is one line. It
    writes nothing. 1 when there's nothing to check, or a file there can't be used (a normalize or proposals file
    stopped as a whole, or a record that can't be kept)."""
    from docrepo import meeting_check, meeting_clean, meeting_pack, meeting_record

    if not settings.copilot_folder:
        print("Copilot's folder isn't set in Settings: the meeting agents write their files there. Set it, then run this "
              "again.", file=sys.stderr)
        return 1
    model = Model(conn)
    t = model.tasks.get(meeting_id)
    if t is None or t.discarded:
        print(f"There's no task {meeting_id}.", file=sys.stderr)
        return 1
    lines: list[str] = []
    found = bad = False
    try:
        has_transcript = meeting_pack.choose_transcript(model, meeting_id) is not None
        if has_transcript:
            checked = _normalize_report(root, conn, model, settings, meeting_id)
            if checked is None:
                lines.append(f"No normalize file for {meeting_id} in Copilot's folder yet.")
            else:
                normalize, fingerprint = checked
                found, bad = True, normalize.stopped
                lines += meeting_check.report_lines(normalize, meeting_id)
                kept = meeting_clean.read_confirmed(root, meeting_id)
                if not normalize.stopped and (kept is None or kept.fingerprint != fingerprint):  # decision 1359
                    lines.append(f"To confirm it as proposed: kb meeting {meeting_id} --confirm-as-proposed.")
        record_text = meeting_record.read_record(settings.copilot_folder, meeting_id)
        proposals_text = meeting_record.read_proposals(settings.copilot_folder, meeting_id)
        if record_text is None and proposals_text is None and not found:
            if has_transcript:
                print(f"No normalize file for {meeting_id} in Copilot's folder yet: have meeting-normalize write it.",
                      file=sys.stderr)
            else:
                print(f"{meeting_id} has no transcript, and no record or proposals for it are in Copilot's folder yet: "
                      "have meeting-reconcile write them.", file=sys.stderr)
            return 1
        ctx = (meeting_record.context(conn, root, settings, meeting_id, args.transcript)
               if record_text is not None or proposals_text is not None else None)
    except meeting_pack.PackError as e:
        print(e, file=sys.stderr)
        return 1
    record_ids = None
    if record_text is None or ctx is None:
        lines.append(f"No record for {meeting_id} in Copilot's folder yet.")
    else:
        record = meeting_record.check_record(record_text, ctx)
        log.info("meeting record %s: %d problems, %d warnings", meeting_id, len(record.problems), len(record.warnings))
        bad = bad or not record.keepable
        record_ids = record.record.ids() if record.record is not None else None
        lines += meeting_record.record_lines(record, meeting_id)
    if proposals_text is None or ctx is None:
        lines.append(f"No proposals for {meeting_id} in Copilot's folder yet.")
    else:
        proposals = meeting_record.check_proposals(proposals_text, ctx, record_ids)
        log.info("meeting proposals %s: %d problems, %d warnings%s", meeting_id, len(proposals.problems),
                 len(proposals.warnings), ", stopped" if proposals.stopped else "")
        bad = bad or proposals.stopped
        lines += meeting_record.proposals_lines(proposals, meeting_id)
    _utf8_stdout()
    print("\n".join(lines))
    return 1 if bad else 0


def _normalize_report(root: Path, conn: sqlite3.Connection, model: Model, settings: Settings,
                      meeting_id: str) -> tuple[NormalizeReport, str] | None:
    """meeting-normalize's file checked against the transcript it names (among the meeting's; when it names none of
    them, the newest, and the check says the file was written for another), People and the pack's vocabulary, with that
    transcript's fingerprint. None when it isn't in Copilot's folder. ``meeting_pack.PackError`` when it or the
    transcript can't be read."""
    from docrepo import meeting_check, meeting_pack, transcripts, vocabulary

    text = meeting_check.read_normalize(settings.copilot_folder, meeting_id)
    if text is None:
        return None
    named = meeting_check.transcript_named(text)
    newest = meeting_pack.choose_transcript(model, meeting_id)
    doc = next((d for d in transcripts.meeting_transcripts(model, meeting_id)
                if named and d.name.casefold() == named.casefold()), newest)
    said = meeting_pack.read_transcript(root, meeting_id, doc)
    known = meeting_check.known_spellings(meeting_pack.vocabulary_rows(model, conn, vocabulary.read(root)))
    report = meeting_check.check_normalize(text, meeting_id, said.name, said.reading, model.people, known)
    log.info("normalize file %s: %d problems, %d warnings%s", meeting_id, len(report.problems), len(report.warnings),
             ", stopped" if report.stopped else "")
    return report, said.fingerprint


def cmd_meeting_keep(args: argparse.Namespace) -> int:
    """``meeting-keep MEETING [--summary replace]`` (release 5.267, decisions 1246 and 1247), the owner's command: read
    meeting-reconcile's record from Copilot's folder, check it, and keep it on the meeting. Prints counts and codes only,
    at most ten lines. 1 when nothing could be kept: a problem, no record, or no Copilot's folder."""
    from docrepo import meeting_pack, meeting_record

    opened = _open(args)
    if opened is None:
        return 1
    root, settings, fs, conn = opened
    meeting_id = args.meeting.strip().upper()
    with closing(conn):
        if not settings.copilot_folder:
            print("Copilot's folder isn't set in Settings: meeting-reconcile writes the record there. Set it, then run "
                  "this again.", file=sys.stderr)
            return 1
        t = Model(conn).tasks.get(meeting_id)
        if t is None or t.discarded:
            print(f"There's no task {meeting_id}.", file=sys.stderr)
            return 1
        try:
            text = meeting_record.read_record(settings.copilot_folder, meeting_id)
            if text is None:
                print(f"No record for {meeting_id} in Copilot's folder yet: have meeting-reconcile write it.", file=sys.stderr)
                return 1
            ctx = meeting_record.context(conn, root, settings, meeting_id)
        except meeting_pack.PackError as e:
            print(e, file=sys.stderr)
            return 1
        report = meeting_record.check_record(text, ctx)
        _utf8_stdout()
        if not report.keepable:
            log.info("meeting record %s not kept: %d problems", meeting_id, len(report.problems))
            print("\n".join(meeting_record.record_lines(report, meeting_id, last=["Nothing was kept."])))
            return 1
        lines = [meeting_record.record_counts_line(report, meeting_id)]
        if report.warnings:
            lines += [f"Warnings: {len(report.warnings)}.", *meeting_record.kind_lines(report.warnings)]
        try:
            kept = meeting_record.keep(conn, root, fs, settings, meeting_id, text, report, datetime.now(), args.summary)
        except meeting_record.KeepError as e:
            print(e, file=sys.stderr)
            return 1
    if kept.already:
        lines.append(f"That record is kept already, as {kept.name}.")
        if kept.summary == "replaced":
            lines.append("Its abstract is the meeting's summary now, in place of the one it had.")
    else:
        lines.append(f"Kept {kept.name} on {meeting_id}, described {meeting_record.RECORD_DESCRIPTION}.")
        if kept.summary == "set":
            lines.append("Its abstract is the meeting's summary now.")
        elif kept.summary == "replaced":
            lines.append("Its abstract is the meeting's summary now, in place of the one it had.")
        else:
            lines.append(f"The meeting has a summary already, so it's left as it is: run meeting-keep {meeting_id} "
                         "--summary replace to use the record's abstract instead.")
    lines += [f"Problem: {p}" for p in kept.problems]
    print("\n".join(lines[:10]))
    return 0


def _kb_meeting_normalize(args: argparse.Namespace, root: Path, settings: Settings, fs: SafeFS, conn: sqlite3.Connection,
                          meeting_id: str) -> int:
    """``kb meeting --confirm-as-proposed`` (release 5.247; decisions 1025 and 1032): read meeting-normalize's file from
    Copilot's folder and check it against the transcript it names (among the meeting's), People and the pack's
    vocabulary, then keep the agent's proposal as the owner's confirmation and write the pack, with its clean
    transcript, printing counts and codes only, at most ten lines. 1 when there's nothing to check, or the file can't
    be used. (``--check`` is ``_kb_meeting_check``'s since release 5.267.)"""
    from docrepo import meeting_check, meeting_clean, meeting_pack, transcripts, vocabulary

    if not settings.copilot_folder:
        print("Copilot's folder isn't set in Settings: meeting-normalize writes its file there. Set it, then run this again.",
              file=sys.stderr)
        return 1
    model = Model(conn)
    t = model.tasks.get(meeting_id)
    if t is None or t.discarded:
        print(f"There's no task {meeting_id}.", file=sys.stderr)
        return 1
    try:
        found = meeting_pack.choose_transcript(model, meeting_id)
        if found is None:
            print(f"{meeting_id} has no transcript: there's no normalize file to check.", file=sys.stderr)
            return 1
        text = meeting_check.read_normalize(settings.copilot_folder, meeting_id)
        if text is None:
            print(f"No normalize file for {meeting_id} in Copilot's folder yet: have meeting-normalize write it.",
                  file=sys.stderr)
            return 1
        # The transcript the file names, among the meeting's own; when it names none of them, the newest, and the check
        # says the file was written for another.
        named = meeting_check.transcript_named(text)
        doc = next((d for d in transcripts.meeting_transcripts(model, meeting_id)
                    if named and d.name.casefold() == named.casefold()), found)
        said = meeting_pack.read_transcript(root, meeting_id, doc)
    except meeting_pack.PackError as e:
        print(e, file=sys.stderr)
        return 1
    known = meeting_check.known_spellings(meeting_pack.vocabulary_rows(model, conn, vocabulary.read(root)))
    report = meeting_check.check_normalize(text, meeting_id, said.name, said.reading, model.people, known)
    log.info("normalize file %s: %d problems, %d warnings%s", meeting_id, len(report.problems), len(report.warnings),
             ", stopped" if report.stopped else "")
    _utf8_stdout()
    n = report.normalize
    if args.check or n is None:  # a stopped file has nothing to confirm
        print("\n".join(meeting_check.report_lines(report, meeting_id)))
        return 1 if report.stopped else 0

    c = meeting_clean.confirmed(n, meeting_clean.as_proposed(report), said.fingerprint, datetime.now(),
                                meeting_clean.AS_PROPOSED, meeting_clean.digest(text))  # the file confirmed (release 5.286)
    meeting_clean.write_confirmed(fs, root, c)
    log.info("normalize file %s confirmed as proposed", meeting_id)
    try:
        pack = meeting_pack.build(conn, root, settings, fs, meeting_id, args.tier, said.name)
    except meeting_pack.PackError as e:
        print(e, file=sys.stderr)
        return 1
    labels = {x.speaker for x in said.reading.turns if x.speaker}
    named_now = sum(1 for label in labels if label in c.speakers)
    made = _n_of(pack.corrections_made, "correction") + " made"
    if pack.corrections_skipped:
        made += f" ({pack.corrections_skipped} no longer found)"
    lines = [meeting_check.counts_line(report, meeting_id),
             f"{meeting_check.problems_line(report)} {meeting_check.warnings_line(report)}",
             f"Confirmed as proposed: {_n_of(named_now, 'speaker')} named, {len(labels) - named_now} kept as "
             f"{'its label' if len(labels) - named_now == 1 else 'their labels'}, {made}, "
             f"{_n_of(report.questions, 'question')} unanswered.",
             *pack.lines()]
    print("\n".join(_within_ten(lines, _meeting_next(pack, settings))))  # release 5.283 (decision 1371): the next step too
    return 0


def _n_of(count: int, word: str) -> str:
    return f"{count} {word}{'' if count == 1 else 's'}"


def cmd_turns_check(args: argparse.Namespace) -> int:
    """Read a transcript into numbered turns and print the format it was read as, with counts only: no words, names or
    times, so its output can be brought back from the corporate computer (release 5.233). 1 when it can't be read."""
    try:
        text = Path(args.file).read_text(encoding="utf-8-sig", errors="replace")
    except OSError as e:
        print(f"Can't read {args.file}: {e.strerror or e}", file=sys.stderr)
        return 1
    reading = turns.read(text)
    _utf8_stdout()
    print(f"Format: {reading.format}")
    print(f"Turns: {len(reading.turns)}")
    print(f"Speakers: {reading.speakers}")
    print(f"Lines outside any turn, kept: {reading.unplaced}")
    print(f"Longest turn: {reading.longest} characters")
    return 0


def cmd_sort_check(args: argparse.Namespace) -> int:
    """Check a sort file (release 5.263, decision 1203) against docs.db, read without changing it, and the emails' own
    words, and print counts and codes only: no subject, name, quote or ID, so its output can be brought back from the
    corporate computer. Nothing in the file is acted on. 1 when the file can't be read or used."""
    opened = _open_read_only(args)
    if opened is None:
        return 1
    root, _settings, _fs, conn = opened
    with closing(conn):
        try:
            text = tree_files.read_file(Path(args.file))
        except ValueError:
            print(f"The file is over {tree_files.MAX_FILE // 1_000_000} MB, so it wasn't read.", file=sys.stderr)
            return 1
        except OSError as e:
            print(f"Can't read {args.file}: {e.strerror or type(e).__name__}", file=sys.stderr)
            return 1
        n = sort_file.batch_number(Path(args.file).name)
        batch = unfiled_page.batch_captures(conn, n) if n is not None else None
        result = sort_file.check(Model(conn), root, text, found_at=datetime.now(), batch=batch)
    log.info("sort-check: %s; %d emails, %d decisions and %d tasks kept, %d dropped", result.failed or "read",
             len(result.emails), len(result.decisions), len(result.tasks), len(result.dropped))
    _utf8_stdout()
    for line in sort_file.report_lines(result):
        print(line)
    return 0 if result.ok else 1


def cmd_tree_prompt(args: argparse.Namespace) -> int:
    """Print the prompt for an LLM to write a tree file, or to change one task's or template's tree."""
    opened = _open(args)
    if opened is None:
        return 1
    root, settings, _fs, conn = opened
    with closing(conn):
        m = Model(conn)
        try:
            if args.edit:
                text = tree_files.edit_prompt(m, settings.me, tree_files.rules(None, root, tree_files.EDIT_RULES_FILE, tree_files.EDIT_RULES), _tree_of(conn, args.edit, datetime.now()))
            else:
                text = tree_files.tree_prompt(m, settings.me, tree_files.rules(None, root, tree_files.TREE_RULES_FILE, tree_files.TREE_RULES))
        except ValueError as e:
            print(e, file=sys.stderr)
            return 1
    _utf8_stdout()
    print(text)
    return 0


def cmd_tree_export(args: argparse.Namespace) -> int:
    """Print a task's tree, or a template's, as a tree file."""
    opened = _open(args)
    if opened is None:
        return 1
    _root, _settings, _fs, conn = opened
    with closing(conn):
        try:
            text = tree_files.export_text(_tree_of(conn, args.id, datetime.now()))
        except ValueError as e:
            print(e, file=sys.stderr)
            return 1
    _utf8_stdout()
    print(text, end="")
    return 0


def cmd_consultant_make(args: argparse.Namespace) -> int:
    """Make a consultant from a task (release 5.107), or make it again."""
    from docrepo import consultants

    opened = _open(args)
    if opened is None:
        return 1
    root, settings, fs, conn = opened
    with closing(conn):
        try:
            built = consultants.build(Model(conn), root, fs, settings.copilot_folder, args.task.strip().upper(), args.name,
                                      datetime.now(), pdf_layout=bool(args.pdf_layout))
        except consultants.ConsultantError as e:
            print(e, file=sys.stderr)
            return 1
    _utf8_stdout()
    print("\n".join(built.lines()))
    print(f"Next: open {built.folder.name}.code-workspace from that folder in VS Code, and have its trainer compile the map.")
    return 0


def cmd_consultant_status(args: argparse.Namespace) -> int:
    """What changed since each consultant was made. 0 when its documents are as they were, 2 when they changed."""
    from docrepo import consultants

    opened = _open(args)
    if opened is None:
        return 1
    root, _settings, _fs, conn = opened
    stale = False
    _utf8_stdout()
    with closing(conn):
        m = Model(conn)
        names = [consultants.slug_of(args.name)] if args.name else consultants.consultants(root)
        if not names:
            print("No consultants yet. Make one with: python -m docrepo consultant-make TASK --name NAME")
        for slug in names:
            try:
                lines, changed = consultants.status_lines(m, root, slug)
            except consultants.ConsultantError as e:
                print(e, file=sys.stderr)
                return 1
            print("\n".join(lines))
            stale = stale or changed
    return 2 if stale else 0


def cmd_consultant_check(args: argparse.Namespace) -> int:
    """Check a consultant's map in Copilot's folder, and with --keep, keep the pages with no problems. 1 when a page
    has problems."""
    from docrepo import consultants

    opened = _open(args)
    if opened is None:
        return 1
    root, settings, fs, conn = opened
    conn.close()
    slug = consultants.slug_of(args.name)
    try:
        checks = consultants.check_map(root, settings.copilot_folder, slug)
    except consultants.ConsultantError as e:
        print(e, file=sys.stderr)
        return 1
    _utf8_stdout()
    for c in checks:
        print(f"{c.file}: {c.entries} entries, {len(c.problems)} problems, {len(c.warnings)} warnings.")
        for line in c.problems:
            print(f"  Problem: {line}")
        for line in c.warnings:
            print(f"  Warning: {line}")
    if args.keep:
        kept = consultants.keep_map(fs, root, slug, checks, datetime.now())
        print(f"Kept: {', '.join(kept)}." if kept else "Nothing kept.")
    return 1 if any(c.problems for c in checks) else 0


def cmd_outlook_check(args: argparse.Namespace) -> int:
    """Make the troubleshooting report, print it and save it in System\\diagnostics."""
    opened = _open(args)
    if opened is None:
        return 1
    root, _settings, fs, conn = opened
    from docrepo import intake, reply_watch

    with closing(conn):
        replies = reply_watch.report(conn, _settings, None)  # the Replies line, from docs.db (release 5.251, decision 1145)
        pulled = intake.report(conn, _settings, datetime.now())  # the email intake's lines, from docs.db (release 5.265)
    now = datetime.now()
    trying = bool(getattr(args, "try_category", False))
    t_mail = bool(getattr(args, "try_t_mail", False))
    try_inbox = bool(getattr(args, "try_inbox", False))  # the Inbox try-out (release 5.207)
    scratch = outlook.copy_path(fs, root)  # where Outlook copies the email whole (release 5.33.1)
    reply_to = diagnose.newest_saved_email(root) if t_mail else None  # the try-outs' saved email (release 5.101)
    text = diagnose.build_report(root, now, drags=None, check_outlook=lambda: diagnose.outlook_check(
        try_category=trying, scratch=scratch, colour=_settings.outlook_category_colour, try_t_mail=t_mail, reply_to=reply_to,
        try_inbox=try_inbox), replies=replies, intake=pulled)
    path = diagnose.save_report(fs, root, text, now)
    _utf8_stdout()
    print(text)
    print(f"Saved as {path.relative_to(root)} in the data root. Bring it, or the text above, to the personal computer.")
    return 0


def cmd_email_ids(args: argparse.Namespace) -> int:
    """The backfill (the knowledge base's stage K8, release 5.101): each saved email's Outlook identifiers, read from its
    .msg without Outlook and recorded in docs.db. 0 when it ran, whether or not anything needed doing."""
    from docrepo import conversations

    opened = _open(args)
    if opened is None:
        return 1
    root, _settings, _fs, conn = opened
    with closing(conn):
        found = conversations.backfill(conn, root, dry_run=bool(args.dry_run))
    _utf8_stdout()
    print("\n".join(found.lines(bool(args.dry_run))))
    return 0


def cmd_usage(args: argparse.Namespace) -> int:
    """What's used: which features (release 5.322, decision 1589), then the wheels' commands and the Activity view's kinds
    (release 5.96). Reads only."""
    from docrepo.usage import report

    opened = _open(args)
    if opened is None:
        return 1
    root, _settings, _fs, conn = opened
    with closing(conn):
        print(report(conn, root, (args.as_of or datetime.now()).date()))
    return 0


def cmd_check(args: argparse.Namespace) -> int:
    """Check the data root (release 5.89): print the list, and keep it as System\\check-<date>.md. 0 when nothing needs
    doing, 2 when something does."""
    from docrepo.check import run_check, write_report

    opened = _open(args)
    if opened is None:
        return 1
    root, _settings, fs, conn = opened
    with closing(conn):
        result = run_check(conn, root, datetime.now())
    path = write_report(fs, root, result)
    print(result.markdown())
    print(f"Kept as {path}")
    return 2 if result.problems else 0


def cmd_dump(args: argparse.Namespace) -> int:
    """Dump docs.db (release 5.102): every table as JSON in System\\export\\<date>, read through a read-only connection,
    so the database is neither upgraded nor changed."""
    from docrepo.dump import dump

    root = _data_root(args)
    if root is None:
        return 1
    if not (root / SETTINGS_FILE).exists() or not db.db_path(root).exists():
        print(f"{root} isn't set up yet, so there's no docs.db to dump. Run: python -m docrepo init", file=sys.stderr)
        return 1
    fs = make_safe_fs(root, Settings.load(root))
    setup_logging(fs, root)
    result = dump(root, fs, datetime.now())
    print(f"Dumped {len(result.tables)} tables, {result.rows} rows, to {result.folder}")
    return 0


def cmd_timings(args: argparse.Namespace) -> int:
    """Time DocRepo's everyday work on this data root against its budgets (release 5.126, decisions 470 to 472): print the
    counts and times, and keep them in System\\diagnostics. 0 when every budget is met, 2 when one isn't."""
    from docrepo import timings

    root = _data_root(args)
    if root is None:
        return 1
    if not (root / SETTINGS_FILE).exists():
        print(f"{root} isn't set up yet. Run: python -m docrepo init", file=sys.stderr)
        return 1
    settings = Settings.load(root)
    fs = make_safe_fs(root, settings)
    setup_logging(fs, root)
    now = args.as_of or datetime.now().replace(second=0, microsecond=0)
    _utf8_stdout()
    print("Timing DocRepo on this data root; it takes a few minutes and changes nothing ...", flush=True)
    try:
        found = timings.measure(root, settings, now, args.words or timings.DEFAULT_WORDS)
        text = timings.report(root, found, now, timings.counts(root))
    except timings.TimingsError as e:
        print(e, file=sys.stderr)
        return 1
    path = timings.save_report(fs, root, text, datetime.now())
    print(text)
    print(f"Kept as {path.relative_to(root)} in the data root. Bring it, or the text above, to the personal computer.")
    return 0 if all(x.within for x in found) else 2


def cmd_appbar_try(args: argparse.Namespace) -> int:
    """Try docking (release 5.178, the today docked plan's decision 836): a plain strip of its own, registered with Windows
    as an app bar, kept ``--seconds`` and given back (or, with ``--leave``, not); ``--check`` only reports the working area.
    Prints its report and keeps it in System\\diagnostics, measurements only. Windows only, and never on the personal computer:
    it opens a window."""
    from docrepo import appbar, timings

    api = appbar.system_api()
    if api is None:
        print("appbar-try needs Windows' own desktop: it opens a window and registers it with Windows.", file=sys.stderr)
        return 1
    root = _data_root(args)
    fs = make_safe_fs(root, Settings.load(root)) if root is not None and (root / SETTINGS_FILE).exists() else None
    _utf8_stdout()
    if args.check:
        text = appbar.check(api)
    else:
        from PySide6.QtCore import QEventLoop, QTimer, Qt
        from PySide6.QtWidgets import QApplication, QLabel

        qt = QApplication.instance() or QApplication([])

        def open_strip(box: appbar.Box) -> appbar.Strip:
            w = QLabel("DocRepo appbar-try")
            w.setWindowFlags(Qt.WindowType.Tool | Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint)
            w.setAlignment(Qt.AlignmentFlag.AlignCenter)
            w.setGeometry(box.left, box.top, box.width, box.height)
            w.show()
            qt.processEvents()
            return appbar.Strip(int(w.winId()), w.close)

        def wait(seconds: float) -> None:
            loop = QEventLoop()
            QTimer.singleShot(int(seconds * 1000), loop.quit)
            loop.exec()

        print(f"A {args.width} px strip at the {args.side} edge, for {args.seconds:g} s. Maximise a window now to see it stop short.", flush=True)
        text = appbar.try_out(api, open_strip, wait, side=args.side, width=args.width, seconds=args.seconds, leave=args.leave)
    print(text)
    if fs is not None:
        path = timings.save_report(fs, root, text, datetime.now(), prefix="appbar-try")
        print(f"Kept as {path.relative_to(root)} in the data root. Bring it, or the text above, to the personal computer.")
    return 0


def cmd_outlook_try(args: argparse.Namespace) -> int:
    """Try Outlook's windows coming to the front, and a reply in the reading pane sent (release 5.198, the fixes plan's
    decision 879; ``outlook.try_out``). Its first part runs on a click in a small window of its own, as a click in DocRepo's
    window would; its second sends only on a yes typed here. Prints its report and keeps it in System\\diagnostics,
    measurements only. Windows' own desktop only, and never on the personal computer: it opens a window."""
    import os

    from docrepo import foreground, timings

    if os.name != "nt":
        print("outlook-try needs Windows and classic Outlook.", file=sys.stderr)
        return 1
    from PySide6.QtCore import QEventLoop, Qt, QTimer
    from PySide6.QtGui import QCursor, QGuiApplication
    from PySide6.QtWidgets import QApplication, QLabel, QPushButton, QVBoxLayout, QWidget

    qt = QApplication.instance() or QApplication([])
    if QGuiApplication.platformName() != "windows":
        print("outlook-try needs Windows' own desktop: it opens a window, and Outlook's.", file=sys.stderr)
        return 1
    qt.setQuitOnLastWindowClosed(False)  # its window closing mustn't end the waits of part 2
    root = _data_root(args)
    settings = Settings.load(root) if root is not None and (root / SETTINGS_FILE).exists() else None
    fs = make_safe_fs(root, settings) if settings is not None else None
    scratch = outlook.copy_path(fs, root) if fs is not None and root is not None else None
    me = ""
    if settings is not None and settings.me and root is not None and fs is not None:
        with closing(db.connect(fs, root)) as conn:
            person = Model(conn).people.get(settings.me)
            me = (person.email or "").strip() if person is not None else ""
    _utf8_stdout()

    def click(run: Callable[[], None]) -> bool:
        """The try-out's own window, on the pointer's monitor: its button runs the first part, as a click in DocRepo would."""
        loop, clicked = QEventLoop(), []
        w = QWidget()
        w.setWindowTitle("DocRepo outlook-try")
        lay = QVBoxLayout(w)
        lay.addWidget(QLabel("Put this window on one monitor and Outlook on another,\nthen click the button with the pointer on this one."))
        button = QPushButton("Open a blank draft in Outlook")
        lay.addWidget(button)

        def go() -> None:
            clicked.append(True)
            run()
            w.close()

        button.clicked.connect(go)
        w.destroyed.connect(loop.quit)
        w.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        screen = QGuiApplication.screenAt(QCursor.pos()) or QGuiApplication.primaryScreen()
        w.adjustSize()
        w.move(screen.availableGeometry().center() - w.rect().center())
        w.show()
        loop.exec()
        return bool(clicked)

    def wait(seconds: float) -> None:
        loop = QEventLoop()
        QTimer.singleShot(int(seconds * 1000), loop.quit)
        loop.exec()

    qt.processEvents()
    print("A small window opens: click its button with the pointer on the monitor you want the draft on.", flush=True)
    text = outlook.try_out(foreground.WindowsDesktop(), click, input, wait, scratch=scratch, me=me, seconds=args.seconds)
    print(text)
    if fs is not None and root is not None:
        path = timings.save_report(fs, root, text, datetime.now(), prefix="outlook-try")
        print(f"Kept as {path.relative_to(root)} in the data root. Bring it, or the text above, to the personal computer.")
    return 0


def cmd_calendar_try(args: argparse.Namespace) -> int:
    """Time reading the Outlook calendar ahead (release 5.224, the calendar agendas plan's decisions 979 and 1000;
    ``outlook.try_calendar``): each of the next ``--days`` days in a Restrict of its own, then all of them in one, each way
    twice. Prints its report and keeps it in System\\diagnostics when the data root is set up: counts and times only. It
    never starts Outlook and writes nothing to it; with Outlook not running, or no pywin32, it says so and exits 1."""
    from docrepo import timings

    root = _data_root(args)
    fs = make_safe_fs(root, Settings.load(root)) if root is not None and (root / SETTINGS_FILE).exists() else None
    _utf8_stdout()
    print(f"Reading the next {args.days} day{'s' if args.days != 1 else ''} of your Outlook calendar, each way twice; "
          "it writes nothing to Outlook ...", flush=True)
    try:
        text = "\n".join(outlook.try_calendar(args.days))
    except outlook.CalendarProblem as e:
        print(f"calendar-try: {e}", file=sys.stderr)
        return 1
    print(text)
    if fs is not None and root is not None:
        path = timings.save_report(fs, root, text, datetime.now(), prefix="calendar-try")
        print(f"Kept as {path.relative_to(root)} in the data root. Bring it, or the text above, to the personal computer.")
    return 0


def cmd_email_try(args: argparse.Namespace) -> int:
    """Try formatted words in Outlook (release 5.310, the meeting workspace's build plan, decision 1497; ``email_try.run``):
    two new emails with no To, the same made-up words put in through ``HTMLBody`` and through Word's ``InsertFile``, left
    open for the owner to compare and close. Prints its report and keeps it in System\\diagnostics when the data root is
    set up. It never starts Outlook; with Outlook not running, or no pywin32, it says so and exits 1."""
    from docrepo import email_try, timings
    from docrepo.config import app_dir

    root = _data_root(args)
    kept = root is not None and (root / SETTINGS_FILE).exists()
    fs = make_safe_fs(root, Settings.load(root)) if root is not None and kept else SafeFS([app_dir()])
    _utf8_stdout()
    print("Two new emails open in Outlook, addressed to nobody; nothing is sent or saved ...", flush=True)
    try:
        text = email_try.run(fs)
    except (outlook.OutlookError, OSError) as e:
        print(f"email-try: {e if isinstance(e, outlook.OutlookError) else type(e).__name__}", file=sys.stderr)
        return 1
    print(text)
    if root is not None and kept:
        path = timings.save_report(fs, root, text, datetime.now(), prefix="email-try")
        print(f"Kept as {path.relative_to(root)} in the data root. Bring it, or the text above, to the personal computer.")
    print("Look at both emails side by side, say which looks right, then close each without saving.")
    return 0


def cmd_invite_try(args: argparse.Namespace) -> int:
    """Try what Outlook does with a meeting invite (release 5.332, decision 1633; ``invite_try.run``): the checks named, or
    their list. It needs the data root set up (the scratch file is in it, and Me's address in People). Prints its report and
    keeps it in System\\diagnostics. Windows' own desktop only: it opens invites in Outlook, and for check 10 a small window
    of its own. It never starts Outlook; with Outlook not running, or no pywin32, it says so and exits 1."""
    from docrepo import front_watch, invite_try, timings

    _utf8_stdout()
    if not args.checks:
        print(invite_try.listed())
        return 0
    if why := invite_try.refusal(args.checks):
        print(f"invite-try: {why}", file=sys.stderr)
        return 1
    root = _data_root(args)
    if root is None:
        return 1
    if os.name != "nt":
        print("invite-try needs Windows and classic Outlook.", file=sys.stderr)
        return 1
    from PySide6.QtCore import QEventLoop, QTimer
    from PySide6.QtGui import QGuiApplication
    from PySide6.QtWidgets import QApplication

    qt = QApplication.instance() or QApplication([])
    if QGuiApplication.platformName() != "windows":
        print("invite-try needs Windows' own desktop: it opens invites in Outlook.", file=sys.stderr)
        return 1
    qt.setQuitOnLastWindowClosed(False)
    settings = Settings.load(root)
    fs = make_safe_fs(root, settings)
    try:
        scratch = fs.checked_path(root / invite_try.SCRATCH)
        fs.makedirs(scratch.parent)
    except OSError:
        print("invite-try: its scratch file can't be written in the data root.", file=sys.stderr)
        return 1
    with closing(db.connect(fs, root)) as conn:
        person = Model(conn).people.get(settings.me) if settings.me else None
    me = (person.email or "").strip() if person is not None else ""

    def wait(seconds: float) -> None:
        until = perf_counter() + seconds
        while (left := until - perf_counter()) > 0:  # in short turns: Python hears Ctrl+C only between them
            loop = QEventLoop()
            QTimer.singleShot(max(1, int(min(left, 0.2) * 1000)), loop.quit)
            loop.exec()

    def running() -> bool:
        import ctypes

        from docrepo.app import FOUND_BY

        return bool(ctypes.windll.user32.FindWindowW(None, FOUND_BY))

    def drop(words: str) -> object:
        from docrepo.ui.invite_drop import one_drop

        return one_drop(words)

    try:
        text = invite_try.run(args.checks, invite_try.Tools(
            ask=input, tell=lambda words: print(words, flush=True), wait=wait, scratch=scratch, clear=lambda: fs.empty_invite_copy(scratch), me=me,
            front=front_watch.calls(), docrepo_running=running, drop=drop))
    except outlook.OutlookError as e:
        print(f"invite-try: {e}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("invite-try: stopped before its first check.", file=sys.stderr)
        return 1
    print(text)
    path = timings.save_report(fs, root, text, datetime.now(), prefix="invite-try")
    print(f"Kept as {path.relative_to(root)} in the data root. Bring it, or the text above, to the personal computer.")
    return 0


def cmd_email_intake(args: argparse.Namespace) -> int:
    """Try the email intake (release 5.262, the email intake plan's release A, decisions 1189 to 1193; ``intake_try.run``):
    the Inbox's, Sent Items' and each ``--folder``'s newest ``--count`` items, each email copied whole to the scratch file
    and read back, then one email's save timed on a copy of docs.db in memory. Prints its report and keeps it in
    System\\diagnostics: counts, times and sizes only, each folder by its label, never its name. It needs the data root set
    up (the scratch file is in it). It never starts Outlook and changes nothing in it; with Outlook not running, or no
    pywin32, it says so and exits 1."""
    from docrepo import timings

    root = _data_root(args)
    if root is None:
        return 1
    if not (root / SETTINGS_FILE).exists():
        print(f"{root} isn't set up yet. Run: python -m docrepo init", file=sys.stderr)
        return 1
    settings = Settings.load(root)
    fs = make_safe_fs(root, settings)
    setup_logging(fs, root)
    _utf8_stdout()
    try:
        app, how = outlook.connect(quiet=True)  # never starts Outlook: with none running it raises
    except outlook.OutlookError as e:
        if e.step == "finding Outlook":
            print("email-intake --try: Outlook isn't open. Open classic Outlook, then run email-intake --try again.", file=sys.stderr)
        else:
            print(f"email-intake --try: {e}", file=sys.stderr)
        return 1
    named = len(args.folder)
    print(f"Reading up to {args.count} of the newest items in the Inbox, Sent Items"
          + (f" and {named} folder{'s' if named != 1 else ''} named" if named else "")
          + ", copying each email whole to DocRepo's scratch file and reading it back; nothing in Outlook is changed ...", flush=True)
    text = "\n".join(intake_try.run(app, how, args.folder, args.count, outlook.copy_path(fs, root), root, settings))
    print(text)
    path = timings.save_report(fs, root, text, datetime.now(), prefix="email-intake-try")
    print(f"Kept as {path.relative_to(root)} in the data root. Bring it, or the text above, to the personal computer.")
    return 0


def cmd_agent_try(args: argparse.Namespace) -> int:
    """Try Copilot CLI the way the agent window will drive it (release 5.250, the agent window plan's decisions 1121 and
    1122; ``agent_try.run``): nine steps in the data root (its agent folder until release 5.288), with fixed made-up
    prompts. Prints its report and keeps it in System\\diagnostics: counts, times, names of kinds and versions only. It
    needs the data root set up, Windows and Copilot CLI; without either of the last two it says so and exits 1."""
    from docrepo import agent_try, copilot_cli, timings

    if not agent_try.runs_here():
        print("agent-try needs Windows and Copilot CLI.", file=sys.stderr)
        return 1
    root = _data_root(args)
    if root is None:
        return 1
    if not (root / SETTINGS_FILE).exists():
        print(f"{root} isn't set up yet. Run: python -m docrepo init", file=sys.stderr)
        return 1
    settings = Settings.load(root)
    fs = make_safe_fs(root, settings)
    setup_logging(fs, root)
    if copilot_cli.resolve(settings) is None:
        print("agent-try needs Windows and Copilot CLI: copilot wasn't found on PATH. Check that copilot starts in a terminal, "
              "then run agent-try again from that terminal.", file=sys.stderr)
        return 1
    _utf8_stdout()
    print(f"Trying Copilot CLI with fixed made-up prompts, nine steps of {agent_try.STEP_SECONDS:g} s at most each; "
          "the report keeps counts, times and versions only ...", flush=True)
    text = "\n".join(agent_try.run(settings, root, fs, datetime.now()))
    print(text)
    path = timings.save_report(fs, root, text, datetime.now(), prefix="agent-try")
    print(f"Kept as {path.relative_to(root)} in the data root. Bring it, or the text above, to the personal computer.")
    return 0


def cmd_backup(args: argparse.Namespace) -> int:
    """Make a backup now, and say what it did."""
    opened = _open(args)
    if opened is None:
        return 1
    root, settings, _fs, conn = opened
    with closing(conn):
        try:
            result = backup.run_backup(root, settings, datetime.now())
        except backup.BackupError as e:
            print(e, file=sys.stderr)
            return 1
        backup.record(conn, result)
    print(result.message())
    for problem in result.problems:
        print(f"  {problem}")
    return 0


def cmd_make_shortcut(args: argparse.Namespace) -> int:
    """Make DocRepo.lnk, the Startup shortcut, and say where to move it."""
    from docrepo import startup

    try:
        path = startup.make_shortcut(SafeFS([app_dir()]))
    except (startup.StartupError, OSError) as e:
        print(f"The shortcut couldn't be made: {e}", file=sys.stderr)
        return 1
    print(f"Made {path}.")
    folder = startup.startup_folder()
    if folder is not None:
        print(f"To start DocRepo when you sign in, move it into your Startup folder: {folder}")
    return 0


def cmd_browse(args: argparse.Namespace) -> int:
    """Open the browse tool, starting the app first if it isn't running."""
    return cmd_app(args, browse=True)


def cmd_app(args: argparse.Namespace, browse: bool = False) -> int:
    """Start the capture app: the tray icon, the hotkeys and the capture window, and the browse tool with ``browse``."""
    root = _data_root(args)
    if root is None:
        return 1
    if not (root / SETTINGS_FILE).exists():
        print(f"{root} isn't set up yet. Run: python -m docrepo init", file=sys.stderr)
        return 1
    settings = Settings.load(root)
    fs = make_safe_fs(root, settings)
    setup_logging(fs, root)
    from docrepo.app import run  # PySide6 loads only for the app

    return run(root, settings, fs, browse)


def cmd_set_hotkey(args: argparse.Namespace) -> int:
    """Set the capture window's hotkey, after checking it has Ctrl, Alt or Win."""
    root = _data_root(args)
    if root is None:
        return 1
    try:
        hotkey.parse_hotkey(args.keys)
    except ValueError as e:
        print(f"Can't use {args.keys}: {e}", file=sys.stderr)
        return 1
    settings = Settings.load(root)
    fs = make_safe_fs(root, settings)
    settings.hotkey = args.keys.strip()
    settings.save(fs, root)
    print(f"The hotkey is now {settings.hotkey}. Quit DocRepo from its tray icon and start it again to use it.")
    return 0


COMMANDS: dict[str, Callable[[argparse.Namespace], int]] = {
    "app": cmd_app,
    "browse": cmd_browse,
    "backup": cmd_backup,
    "check": cmd_check,
    "dump": cmd_dump,
    "usage": cmd_usage,
    "timings": cmd_timings,
    "appbar-try": cmd_appbar_try,
    "outlook-try": cmd_outlook_try,
    "calendar-try": cmd_calendar_try,
    "email-try": cmd_email_try,
    "invite-try": cmd_invite_try,
    "email-intake": cmd_email_intake,
    "agent-try": cmd_agent_try,
    "make-shortcut": cmd_make_shortcut,
    "set-hotkey": cmd_set_hotkey,
    "where": cmd_where,
    "set-data-root": cmd_set_data_root,
    "init": cmd_init,
    "try-write": cmd_try_write,
    "load-sample": cmd_load_sample,
    "load-demo": cmd_load_demo,
    "rebuild": cmd_rebuild,
    "report": cmd_report,
    "outlook-check": cmd_outlook_check,
    "troubleshoot": cmd_outlook_check,
    "email-ids": cmd_email_ids,
    "tree-check": cmd_tree_check,
    "tree-prompt": cmd_tree_prompt,
    "tree-export": cmd_tree_export,
    "consultant-make": cmd_consultant_make,
    "consultant-status": cmd_consultant_status,
    "consultant-check": cmd_consultant_check,
    "turns-check": cmd_turns_check,
    "sort-check": cmd_sort_check,
    "kb": cmd_kb,
    "meeting-keep": cmd_meeting_keep,
}

#: The ``kb`` command's own commands (release 5.234 on).
KB_COMMANDS: dict[str, Callable[[argparse.Namespace], int]] = {
    "meeting": cmd_kb_meeting,
}
