"""Every name the usage tracker can write (release 5.322, the design workspace's ``docs/mods/email-notes-2026-12-28-plan.md``,
decisions 1586 and 1587).

**Nothing else can reach the file.** ``usage_count.Counter`` keeps a count only under a name in ``FEATURES``, a window in
``WINDOWS`` and a way in ``HOWS``; anything else is kept as ``OTHER``. The tables under them turn what the owner pressed (a
button's words, a menu's line, a palette row, a page link's kind, a key) into one of those names. Their left sides are only
looked up, never kept, as a menu's line can be a task's title and a palette row a saved set's name.

To count something new: a row in ``FEATURES``, then either a row in the table for how it's reached, or
``usage_count.step("its.name")`` where it succeeds. A name, once released, stays: the file holds it. No Qt here."""
from __future__ import annotations

from collections.abc import Mapping

#: What a name, a window or a way that isn't in the lists is counted as.
OTHER = "other"

#: How a feature was reached. "click" is a row, a link, a card or a tab; "drop" is something dragged; "other" is a step that
#: followed by itself, or later than ``usage_count.FRESH`` seconds after the last press.
HOWS: Mapping[str, str] = {"wheel": "wheel", "hotkey": "hotkey", "palette": "palette", "key": "key", "menu": "menu",
                           "button": "button", "click": "click", "drop": "drop", OTHER: "other"}

#: The kinds of window: a name and its words. "outside" is a hotkey or a wheel while another program was in front.
WINDOWS: Mapping[str, str] = {
    "browse": "Browse tool", "capture": "Capture window", "pinned": "Pinned capture window", "work": "Work window",
    "today_panel": "Today side panel", "find_files": "Find files", "file_search": "File search", "task_search": "Task search",
    "progress": "Log progress", "summary": "Quick summary", "lookup": "Glossary lookup", "recent": "Recent captures",
    "compose": "New email or meeting invite", "sort_review": "Review the sort", "agent_action": "Agent action",
    "guide": "Process with Copilot", "confirm": "Confirm window", "record": "Meeting record", "workspace": "Meeting workspace",
    "meeting_email": "Meeting email", "transcript": "Transcript view", "wheel": "Wheel",
    "edit_task": "Edit task", "quick_edit": "Quick edit", "markup": "Markup window", "report": "Progress report",
    "handover": "Handover folder", "templates": "Template forms", "imports": "Import windows", "people_forms": "People and label forms",
    "keys": "Keys", "usage": "What you use", "form": "Other forms", "outside": "Another program", OTHER: "Other",
}

#: Every feature, by workflow: its name, and its words on the page and in the Markdown.
WORKFLOWS: Mapping[str, Mapping[str, str]] = {
    "Capture": {
        "capture.open": "Open the capture window", "capture.note": "Capture a note", "capture.new_task": "Capture a new task",
        "capture.update": "Capture an update", "capture.meeting": "Discussion or meeting notes", "capture.today": "Capture onto Today",
        "capture.agenda": "Capture onto an agenda", "capture.saved": "Save a capture", "capture.unsaved": "Close a capture unsaved, to Drafts",
        "capture.draft": "Open a draft", "capture.parse": "Parse and populate", "capture.outlook": "Add the email selected in Outlook",
        "capture.attach": "Attach files or a link", "capture.pin": "Pin the capture window", "capture.expand": "Expand the content text",
        "capture.prompt": "Copy prompt", "capture.selection": "Capture an email or file from the wheel",
        "capture.recent": "Recent captures", "capture.clear": "Clear the capture", "capture.meeting_pick": "Pick the meeting from Outlook",
        "mods.log": "Mods log",
    },
    "Tasks": {
        "task.open": "Open a task's page", "task.edit": "Edit task", "task.quick_edit": "Quick edit", "task.state": "Change a task's state",
        "task.priority": "Set a priority or Urgent", "task.move": "Move or put under", "meeting.file": "File a meeting under a project or task", "task.discard": "Discard or bring back",
        "task.edit_selected": "Edit selected", "task.copy": "Copy a title, ID, reference or address", "task.folder": "Open a task's folder",
        "task.collection": "Collections", "task.project": "Mark a project", "task.split": "Split off the doing", "task.sort": "Group, sort or filter a list",
        "task.key_date": "Key dates done or made a subtask", "task.template_make": "Save as template", "task.template_use": "Use a template",
        "task.tree": "Export or import a task tree", "task.timing": "Timing", "task.what_if": "Plan mode or a what-if on the Timeline",
    },
    "Work on tasks": {
        "work.open": "Open a work window", "work.on_it": "Work on it", "work.now": "Add to Now, or take it off",
        "work.back": "Back to the task you're working on", "work.pages": "A work window's pages", "work.note": "Quick entry on a task",
        "today.add": "Add to Today", "today.panel": "Today side panel", "today.done": "Finish or remove a Today item",
        "today.later": "Later…", "today.move": "Reorder Today", "today.new_dates": "Bulk today edit…", "today.project_off": "Off Today, on a project", "agenda.add": "Add to an agenda", "agenda.open": "Open an agenda",
        "agenda.discussed": "Agenda item discussed",
    },
    "Log progress and waits": {
        "progress.open": "Log progress", "progress.logged": "Progress logged", "progress.sent": "Email sent by Log progress",
        "progress.next": "Log, then next", "progress.attach": "Attach the selected email", "progress.got_it": "Got it",
    },
    "Email": {
        "mail.new": "New T-mail", "mail.invite": "Meeting invite", "mail.reply": "Reply all", "mail.ask": "Ask for an update",
        "mail.conversation": "Open a conversation", "mail.outlook": "Open or find an email in Outlook",
        "mail.filed_itself": "Emails filed by themselves",
    },
    "Sort the email": {
        "sort.open": "Review the sort", "sort.filed": "Settle an email from the sort", "sort.made": "Make a task from the sort",
        "sort.left": "Leave an email unfiled", "sort.undo": "Undo a sort", "file.capture": "File a capture to a task",
    },
    "Process a meeting": {
        "meeting.guide": "Process with Copilot", "meeting.prepare": "Prepare the pack", "meeting.copy_command": "Copy a command for Copilot",
        "meeting.confirm_open": "Open the Confirm window", "meeting.confirm": "Confirm the speaker map",
        "meeting.as_written": "Use the transcript as written", "meeting.read": "Read the record", "meeting.keep": "Keep the record",
        "meeting.again": "Do a step again", "meeting.workspace": "Open the meeting workspace", "meeting.screen": "Screen the follow-ups",
        "meeting.group": "Group the follow-ups", "meeting.make": "Make the meeting's tasks", "meeting.undo": "Undo a settle",
        "meeting.execute": "Execute", "meeting.draft": "Draft with Copilot", "meeting.in_outlook": "Open a meeting's draft in Outlook",
        "meeting.save_draft": "Save a meeting's draft", "meeting.log": "Log a meeting's draft", "meeting.email": "Meeting email",
        "meeting.request": "Draft the request…", "meeting.transcript": "Read the transcript", "meeting.done": "Done with a meeting",
    },
    "Agent action": {
        "agent.open": "Agent action", "agent.ask": "Ask Copilot", "agent.in_outlook": "Open an agent's draft in Outlook",
        "agent.save": "Save an agent's document", "agent.copy": "Copy an agent's words", "agent.vscode": "Open in VS Code",
    },
    "Find things": {
        "search.everything": "Search everything", "search.tasks": "Task search", "search.files": "File search", "find.page": "Find in this view",
        "find_files.open": "Find files", "find_files.filter": "Filter Find files", "file.open": "Open a file or link",
        "file.show": "Show a file in File Explorer", "file.copy": "Copy a file's path or link", "file.pin": "Pin a file",
        "file.rename": "Rename a link", "file.move": "Remove or move a file", "file.versions": "Older versions of a file",
        "file.preview": "Preview a picture beside the files",
        "lookup.open": "Glossary lookup", "lookup.used": "Copy or open what the lookup found", "summary.open": "Quick summary",
        "summary.saved": "A saved summary set", "summary.copy": "Copy a quick summary", "summary.save": "Save or pin a summary set",
    },
    "Notes": {
        "notes.format": "Format text", "notes.heading": "Headings and the heading list", "notes.fold": "Fold, zoom or go to a heading",
        "notes.tile": "Make a line a task", "notes.details": "Task details on the page", "notes.link": "Link words", "notes.file_link": "Link notes to a file",
        "notes.move_line": "Move lines or list items", "notes.move_task": "Move lines to a task", "notes.markup": "Mark up a picture",
        "notes.all": "All notes, or its grouping", "notes.history": "History and its chapters", "notes.tidy": "Tidy the notes or follow-ups",
        "notes.topic": "Rename a topic",
    },
    "Reports": {
        "report.open": "Progress report", "report.copy": "Copy a progress report", "report.email": "Email a progress report",
        "handover.open": "Handover folder", "report.markdown": "Copy a view as Markdown",
    },
    "Views": {
        "view.today": "Today view", "view.review": "Review view", "view.unfiled": "Unfiled view", "view.tasks": "Task tree view",
        "view.mine": "Assigned to me view", "view.unplanned": "No dates or hours view",
        "view.due": "Overdue and next 7 days view", "view.reminders": "Reminders view", "view.waiting": "Waiting on others view",
        "view.agenda": "Agendas view", "view.activity": "Activity view", "view.meetings": "Meetings view", "view.priorities": "Priorities view", "view.timeline": "Timeline view",
        "view.capacity": "Capacity view",
        "view.people": "People view", "view.labels": "Labels view", "view.tagged": "Tagged labels view", "view.glossaries": "Glossaries view",
        "view.templates": "Templates view", "view.docs": "Documents view", "view.discarded": "Discarded view", "view.settings": "Settings view",
        "browse.open": "Open the browse tool", "review.step": "The weekly review's steps", "review.marked": "Mark a project reviewed",
    },
    "People, labels and glossaries": {
        "people.edit": "Add or edit a person", "people.import": "Import people", "people.suggested": "Suggested people",
        "labels.edit": "Add or edit a label", "labels.match": "Find matching tasks", "tagged.edit": "Tagged labels and their patterns",
        "glossary.import": "Import or change a glossary",
    },
    "The tool itself": {
        "tool.wheel": "Open a wheel", "tool.palette": "Command palette", "tool.keys": "Keys", "tool.hints": "Show or hide hints",
        "tool.views": "Show or hide the views", "tool.reread": "Read docs.db again", "tool.undo": "Undo", "tool.settings": "Save settings",
        "tool.backup": "Back up now", "tool.check": "Troubleshooting report or data root check", "tool.rebuild": "Rebuild the pages",
        "tool.usage": "What you use", "tool.problems": "Problems", "tool.format_bar": "Show or hide the format bar",
    },
    "Everything else": {OTHER: "Something not on this list"},
}
FEATURES: Mapping[str, str] = {name: words for rows in WORKFLOWS.values() for name, words in rows.items()}


def plain(text: str) -> str:
    """A button's or a menu line's words as the tables have them: without its key column, "&", "…" and case. What it gives
    is only looked up."""
    return text.split("\t")[0].replace("&", "").strip().rstrip("…▾").strip().casefold()


# ---- how each thing pressed is found: the left sides are looked up, never kept ----
#: The global hotkeys, by their setting (``hotkey.HOTKEYS``). The capture window's, the pinned window's and the side panel's
#: close them too, so theirs are counted as the window opens.
HOTKEYS_QUIET = frozenset({"hotkey", "pin_hotkey", "today_panel_hotkey"})
HOTKEYS: Mapping[str, str] = {
    "browse_hotkey": "browse.open", "note_hotkey": "capture.note", "new_task_hotkey": "capture.new_task",
    "update_hotkey": "capture.update", "agenda_hotkey": "capture.agenda", "today_hotkey": "capture.today",
    "outlook_hotkey": "capture.outlook", "progress_hotkey": "progress.open",
    "lookup_hotkey": "lookup.open", "current_hotkey": "work.back", "mail_hotkey": "mail.new", "invite_hotkey": "mail.invite",
}

#: The wheels' commands (``ui/wheel_commands.REGISTRY``).
WHEEL: Mapping[str, str] = {
    "capture.new": "capture.open", "capture.pin": "capture.pin", "capture.selection": "capture.selection", "capture.meeting": "capture.meeting",
    "capture.recent": "capture.recent", "today.new_item": "today.add", "today.panel": "today.panel", "browse.view": "browse.open",
    "search.tasks": "search.tasks", "search.files": "search.files", "search.everything": "search.everything", "glossary.lookup": "lookup.open",
    "find_files.current": "find_files.open", "summary.open": "summary.open", "progress.log": "progress.open", "current.open": "work.back",
    "mail.new": "mail.new", "meeting.invite": "mail.invite", "sort.review": "sort.open",
}

#: The palette's groups whose rows can be the owner's words, each counted as one thing.
PALETTE_GROUPS: Mapping[str, str] = {"Summary": "summary.saved", "Copy prompt": "capture.prompt", "Go to": "find_files.open",
                                     "Wheel": "tool.wheel"}
#: The palette's other rows, by their words (``plain``). A row in the View group is a view, counted as it opens.
PALETTE: Mapping[str, str] = {
    "add a note": "capture.note", "note": "capture.note", "update": "capture.update", "new task under it": "capture.new_task",
    "new task": "capture.new_task", "add to today": "today.add", "today": "capture.today", "add to an agenda": "agenda.add",
    "put it on an agenda": "capture.agenda", "edit task": "task.edit", "discussion or meeting": "capture.meeting", "new t-mail": "mail.new",
    "meeting invite": "mail.invite", "agent action": "agent.open", "find files": "find_files.open", "copy prompt": "capture.prompt",
    "save as template": "task.template_make", "apply template": "task.template_use", "export tree": "task.tree", "import a tree file": "task.tree",
    "open folder": "task.folder", "import people": "people.import", "suggested people": "people.suggested", "new capture": "capture.open",
    "move follow-ups out of meetings": "notes.tidy", "move follow-ups out of every meeting": "notes.tidy", "tidy the notes": "notes.tidy",
    "tidy the notes of every page": "notes.tidy", "search everything": "search.everything", "recent captures: open one on its notes page": "capture.recent",
    "quick summary: a person, an agenda or a label": "summary.open", "glossary lookup": "lookup.open", "find in this view": "find.page",
    "filter this page": "find.page", "show or hide the views": "tool.views", "read docs.db and the calendar again": "tool.reread",
    "keys": "tool.keys", "hide hints": "tool.hints", "show hints": "tool.hints", "what you use": "tool.usage",
    "parse and populate": "capture.parse", "expand": "capture.expand", "pin it at the bottom right": "capture.pin",
    "the email selected in outlook": "capture.outlook", "clear the capture": "capture.clear", "drafts": "capture.draft",
    "hide the format bar": "tool.format_bar", "show the format bar": "tool.format_bar", "mods log": "mods.log", "open": "file.open",
    "show in file explorer": "file.show", "copy path": "file.copy", "pin or unpin": "file.pin", "clear the filters": "find_files.filter",
    "open task page": "task.open", "urgent tasks (the task tree, urgent only)": "view.tasks", "show or hide the preview": "find_files.filter",
}
#: The palette's groups with fixed rows: one of theirs not above is "other". Any other group is a wheel's slot, counted as
#: its command runs.
PALETTE_FIXED = frozenset({"", "Task", "Capture", "Attach", "File"})

#: Rows that only save, close or move about.
PALETTE_QUIET = frozenset({"save", "close the window (anything unsaved goes to drafts)", "close this work window", "add a summary", "pick its task",
                           "save files in docrepo", "link files", "a link", "bulk today edit: new dates, states and discards"})

#: Keys, by the window they're pressed in and the key as Qt writes it (``QKeySequence``); "" is any window. One not here is
#: "other", unless ``KEYS_QUIET`` has it.
KEYS: Mapping[str, Mapping[str, str]] = {
    "": {"Ctrl+K": "tool.palette", "F1": "tool.keys", "Ctrl+F": "find.page", "Ctrl+Shift+F": "search.everything"},
    "browse": {"F5": "tool.reread", "Ctrl+B": "tool.views", "Ctrl+G": "notes.fold"},
    "work": {"F5": "tool.reread",
             "Alt+1": "work.pages", "Alt+2": "work.pages", "Alt+3": "work.pages", "Alt+4": "work.pages", "Alt+5": "work.pages",
             "Ctrl+G": "notes.fold"},
    "capture": {"Alt+P": "capture.parse", "Alt+N": "capture.note", "Alt+T": "capture.new_task", "Alt+U": "capture.update",
                "Alt+A": "capture.agenda", "Alt+D": "capture.today", "Alt+M": "capture.meeting", "F11": "capture.expand"},
    "progress": {"Alt+E": "progress.attach"},
    "file_search": {"Ctrl+Shift+C": "file.copy"},
    "find_files": {"Ctrl+Shift+C": "file.copy", "Ctrl+Backspace": "find_files.filter", "Ctrl+Space": "find_files.filter",
                   "Ctrl+O": "find_files.open", "Alt+Up": "find_files.open", "Ctrl+Return": "file.show", "P": "file.pin"},
    "summary": {"Ctrl+Shift+C": "summary.copy", "Ctrl+S": "summary.save"},
}
#: Keys that only save, close or move about, or whose feature is counted where it succeeds: not counted by themselves.
KEYS_QUIET = frozenset({*"NTUAEDMOGWR", "Shift+W", "F12",  # a letter for a task with none chosen does nothing; F12 opens a window or closes it
                        "Ctrl+Return", "Ctrl+Enter", "Return", "Enter", "Esc", "Escape", "Ctrl+W", "Ctrl+S", "Ctrl+L", "Ctrl+T", "Space",
                        "Up", "Down", "Left", "Right", "Tab", "Shift+Tab", "Alt+Down", "Alt+Up", "Alt+Left", "Alt+Right", "Backspace",
                        "Alt+1", "Alt+2", "Alt+3"})
#: The keys of the notes and the content text, which the text box handles itself. Only these are looked at while typing, and
#: any other is passed over uncounted.
EDITOR: Mapping[str, str] = {
    **dict.fromkeys(("Ctrl+B", "Ctrl+I", "Ctrl+U", "Ctrl+-", "Ctrl+Alt+H", "Ctrl+.", "Ctrl+/"), "notes.format"),
    **dict.fromkeys(("Ctrl+Alt+1", "Ctrl+Alt+2", "Ctrl+Space"), "notes.heading"),
    **dict.fromkeys(("Alt+Shift+-", "Alt+Shift++", "Alt+Shift+1", "Alt+Shift+2", "Alt+Shift+0", "Ctrl+]", "Ctrl+["), "notes.fold"),
    **dict.fromkeys(("Alt+Shift+Up", "Alt+Shift+Down", "Alt+Shift+Left", "Alt+Shift+Right"), "notes.move_line"),
    "Ctrl+T": "notes.tile", **dict.fromkeys(("Alt+Shift+!", "Alt+Shift+@", "Alt+Shift+)", "Alt+Shift+_"), "notes.fold"),  # as Windows gives them, shifted
    "Alt+Shift+T": "notes.details", "Alt+Shift+M": "notes.move_task",
}

#: A menu's line by its words (``plain``), or "window/words" where another window's menu has the same words for something
#: else. One whose words are too common, or that can do nothing, is counted where it succeeds (``usage_count.step``) and is
#: in ``MENUS_QUIET``.
MENUS: Mapping[str, str] = {
    "open its page": "task.open", "open its work window": "work.open", "agent action": "agent.open",
    "agent action… (draft ready)": "agent.open", "log progress": "progress.open", "waiting on a reply": "progress.open",
    "note": "capture.note", "update": "capture.update", "discussion or meeting": "capture.meeting", "new task under this one": "capture.new_task",
    "quick edit": "task.quick_edit", "edit task": "task.edit", "make it a collection": "task.collection",
    "make it a collection, with everything under it": "task.collection", "make it a project": "task.project", "not a project": "task.project",
    "archive": "task.collection",
    "archive, with everything under it": "task.collection", "restore": "task.collection", "make it a task": "task.collection",
    "open agenda": "agenda.open", "emails of its lead and assignees": "task.copy", "progress report": "report.open",
    "handover folder": "handover.open", "draft the request": "meeting.request", "save as template": "task.template_make",
    "apply template": "task.template_use", "apply to tasks": "task.template_use", "detach from template": "task.template_use",
    "export tree": "task.tree", "bring back an edit file": "task.tree", "move follow-ups out of meetings": "notes.tidy",
    "tidy the notes": "notes.tidy", "open folder": "task.folder", "open all chapters": "notes.history", "close all chapters": "notes.history",
    "clear finished": "today.done",
    "the email selected in outlook": "capture.outlook", "clear the capture": "capture.clear",
    "command palette": "tool.palette", "keys": "tool.keys", "show hints": "tool.hints", "show the format bar": "tool.format_bar",
    "mods log": "mods.log", "mark up": "notes.markup", "move to task": "notes.move_task", "zoom in": "notes.fold", "zoom out": "notes.fold",
    "fold all headings": "notes.fold", "unfold all": "notes.fold", "fold days older than two weeks": "notes.fold", "top of the page": "notes.fold",
    "latest": "notes.fold", "rename topic": "notes.topic", "task details": "notes.details", "make it now": "notes.tile",
    "bulleted list": "notes.format", "numbered list": "notes.format", "strikethrough": "notes.format", "underline": "notes.format",
    "no highlight": "notes.format", "summary/pin": "summary.save", "summary/unpin": "summary.save", "summary/save as": "summary.save",
    "summary/rename": "summary.save", "remove from this task": "file.move", "move to another task": "file.move",
    "open capture": "file.open", "open the workspace": "meeting.workspace",
    "copy name and email": "lookup.used", "copy the row": "lookup.used", "open their page": "lookup.used",
    "split off the doing": "task.split", "new capture": "capture.open", "open browse tool": "browse.open", "today side panel": "today.panel",
    "patterns": "tagged.edit", "same as": "tagged.edit", "not a tag": "tagged.edit", "add to the tag list": "tagged.edit",
    "timing": "task.timing", "import again": "glossary.import",
}
#: A menu whose lines can be the owner's words, or are all one feature, by its title (``plain``).
SUBMENUS: Mapping[str, str] = {"priority": "task.priority", "copy": "task.copy", "copy prompt": "capture.prompt"}
#: Menus whose lines are counted where they succeed: Add to's Today and its meetings, which can be named "Today" too, a
#: state, which a form's menu only picks, and the parents a task can move from.
SUBMENUS_QUIET = frozenset({"add to", "state", "move", "remove from under"})
#: Menu lines that only close, leave or open another list, or whose feature is counted where it succeeds.
MENUS_QUIET = frozenset({"cancel", "quit", "pause hotkeys", "resume hotkeys", "hide", "done", "remove", "take it off", "later", "undo",
                         "do again", "done with this meeting", "copy pack path", "what's in it", "tomorrow", "3 days", "1 week",
                         "2 weeks", "1 month", "other", "work on it", "stop working on it", "add to now", "ask for an update", "got it",
                         "add to today", "back on today", "done for today", "remove from today", "discussed", "mark reviewed", "move",
                         "put under", "also put under", "remove from under", "discard", "bring back", "not started", "in progress", "parked",
                         "closed", "reply all", "reply all to the latest email", "open in outlook", "find in outlook", "save files",
                         "link files", "a link", "open", "show in file explorer", "copy path", "copy link", "pin", "unpin",
                         "bulk today edit", "key date done"})

#: A button by its words, or its accessible name (``plain``), with "window/words" for words other windows use for something
#: else. The rule of ``MENUS`` holds: common words, and a button that can do nothing, are counted where they succeed.
BUTTONS: Mapping[str, str] = {
    "new capture": "capture.open", "capture/parse": "capture.parse", "capture/clear": "capture.clear", "capture/expand": "capture.expand",
    "capture/today": "capture.today", "capture/agenda": "capture.agenda", "capture/note": "capture.note", "capture/new task": "capture.new_task",
    "capture/update": "capture.update", "pinned/note": "capture.note", "pinned/new task": "capture.new_task", "pinned/update": "capture.update",
    "capture/mods log": "mods.log", "work/note": "capture.note", "work/update": "capture.update", "browse/note": "capture.note",
    "browse/update": "capture.update", "discussion or meeting": "capture.meeting", "meeting notes": "capture.meeting",
    "task page": "task.open", "its task": "task.open", "log progress": "progress.open", "browse/add to agenda": "agenda.add",
    "browse/agenda": "agenda.open", "today_panel/agenda": "agenda.open", "open agenda": "agenda.open", "agent action": "agent.open",
    "quick summary": "summary.open", "browse/copy as markdown": "report.markdown", "make report": "report.open",
    "make this week's report": "report.open", "browse/plan next week": "review.step", "open folder": "task.folder",
    "browse/open link": "file.open", "browse/copy link": "file.copy", "show extracted text": "file.show", "copy email": "task.copy",
    "find matching tasks": "labels.match", "import people": "people.import", "suggested people": "people.suggested",
    "browse/group by group": "task.sort", "browse/filter": "task.sort", "browse/display": "task.sort", "browse/group by": "task.sort",
    "browse/find": "find.page", "browse/views": "tool.views", "browse/undo": "tool.undo", "today_panel/undo": "tool.undo",
    "capture/undo": "tool.undo", "work/undo": "tool.undo", "today side panel": "today.panel", "attach the selected email": "progress.attach",
    "save settings": "tool.settings", "back up now": "tool.backup", "troubleshooting report": "tool.check", "check the data root": "tool.check",
    "rebuild pages, calendar and search": "tool.rebuild", "what you use": "tool.usage", "browse/new template": "task.template_make",
    "timing shows them all": "task.timing", "browse/review and apply": "task.what_if", "browse/patterns": "tagged.edit",
    "read the record": "meeting.read", "open in vs code": "agent.vscode", "find_files/date": "find_files.filter",
    "find_files/type": "find_files.filter", "find_files/from": "find_files.filter", "find_files/view": "find_files.filter",
    "find_files/clear all": "find_files.filter", "summary/copy": "summary.copy",
}
#: Buttons that only confirm, close, move about or pick, or whose feature is counted as its window opens or where it succeeds.
BUTTONS_QUIET = frozenset({
    "bulk today edit", "set", "clear ticks", "keep on today", "ok, off today", "take it off, no reminder", "reminder", "due",
    "", "ok", "yes", "no", "save", "close", "cancel", "done", "apply", "add", "remove", "browse", "choose", "more", "more options", "more commands",
    "more fields", "people", "labels", "show", "copy", "import", "export", "dismiss", "remove link", "add key date", "+ add key date", "undo changes",
    "log, then next", "draft with copilot", "make tasks", "prepare", "confirm", "ask copilot", "open in outlook", "edit it in outlook", "email", "open page",
    "use it as written", "open the workspace", "settle", "review", "rename", "set aside", "read the draft again", "‹", "›", "save as", "tidy", "move",
    "later", "drafts", "attach", "add a task", "back on today", "done for today", "copy the pack's path", "execute", "group them", "task",
    "done with this meeting", "edit", "quick edit", "edit task", "discard", "bring back", "back", "work on it", "work on this", "working on this",
    "got it", "add to today", "discussed", "mark reviewed", "file to task", "open task", "open", "show in file explorer", "note", "update",
    "new task", "new t-mail", "reply all", "keys", "plan", "undo", "copy as markdown", "pin it at the bottom right", "add person", "add label",
    "edit selected", "tomorrow", "monday", "in a week", "don't show this line again"})

#: A page link's kind (``ui/lists/page_commands.on_link``: the word before its ":").
LINKS: Mapping[str, str] = {
    "task": "task.open", "capture": "file.open", "conv": "mail.conversation", "meetrow": "capture.meeting", "meetingnotes": "capture.meeting", "allnotes": "notes.all",
    "notesgo": "notes.fold", "doc": "file.open", "person": "people.edit", "agenda": "agenda.open", "summary": "summary.open", "show": "file.show",
    "copylink": "file.copy", "opendoc": "file.open", "openpic": "file.open", "opensaved": "file.open", "markpic": "notes.markup",
    "markorig": "notes.markup", "prepare": "meeting.guide", "openurl": "file.open", "openpath": "file.open", "openfile": "file.open",
    "noteat": "notes.fold", "copyaddr": "task.copy",
    "taskviewlinks": "find_files.open", "taskview": "find_files.open", "history": "notes.history", "chap": "notes.history",
    "chapall": "notes.history", "order": "notes.history", "scope": "notes.history", "update": "capture.update", "new": "capture.new_task",
    "progress": "progress.open", "copyref": "task.copy", "folder": "task.folder", "kd": "task.key_date",
    "goto": "notes.fold", "readd": "notes.history", "taggedrm": "tagged.edit",
    "taggedback": "tagged.edit", "taggedadd": "tagged.edit", "copydecisions": "report.markdown",
}
#: Page links that fold or show a part of the page, go to a place the view's own count has, or are counted where they succeed.
LINKS_QUIET = frozenset({"state", "replyall", "outlook", "tmail", "gotit",
                         "label", "tagged", "settings", "tab", "innerprojects", "more", "orig", "fold", "menu", "details", "addsummary",
                         "addtranscript", "tplrow", "tpltiming", "note"})

#: The browse window's views (``views.VIEWS``), each counted as it comes up. Search counts as Search everything.
VIEWS: Mapping[str, str] = {**{name.removeprefix("view."): name for name in WORKFLOWS["Views"] if name.startswith("view.")},
                            "search": "search.everything"}

#: A window by its class: its kind, and the feature counted when the owner opens it ("" for none).
CLASSES: Mapping[str, tuple[str, str]] = {
    "BrowseWindow": ("browse", "browse.open"), "CaptureWindow": ("capture", "capture.open"), "PinWindow": ("pinned", "capture.pin"),
    "WorkWindow": ("work", "work.open"), "TodayPanel": ("today_panel", "today.panel"), "TaskView": ("find_files", "find_files.open"),
    "FileSearch": ("file_search", "search.files"), "TaskSearch": ("task_search", "search.tasks"), "LogProgress": ("progress", "progress.open"),
    "QuickSummary": ("summary", "summary.open"), "GlossaryLookup": ("lookup", "lookup.open"), "GlossaryPopup": ("lookup", ""),
    "RecentCaptures": ("recent", "capture.recent"), "RecentPopup": ("recent", "capture.recent"), "ComposePick": ("compose", ""),
    "SortReview": ("sort_review", "sort.open"), "ActionWindow": ("agent_action", "agent.open"), "GuideWindow": ("guide", "meeting.guide"),
    "ConfirmWindow": ("confirm", "meeting.confirm_open"), "RecordView": ("record", "meeting.read"),
    "MeetingWorkspace": ("workspace", "meeting.workspace"), "MeetingEmail": ("meeting_email", "meeting.email"),
    "TranscriptView": ("transcript", "meeting.transcript"), "WheelWindow": ("wheel", "tool.wheel"), "CommandPalette": ("", "tool.palette"),
    "TaskEditDialog": ("edit_task", "task.edit"), "BulkEditDialog": ("edit_task", "task.edit_selected"), "QuickEdit": ("quick_edit", "task.quick_edit"),
    "SplitDialog": ("edit_task", "task.split"), "MarkupWindow": ("markup", "notes.markup"), "ReportWindow": ("report", "report.open"),
    "HandoverDialog": ("handover", "handover.open"), "TimingDialog": ("templates", "task.timing"), "RowDialog": ("templates", ""),
    "MakeTasksDialog": ("templates", "task.template_use"), "ApplyTemplateDialog": ("templates", "task.template_use"),
    "NewTemplateDialog": ("templates", "task.template_make"), "DuplicateDialog": ("templates", "task.template_make"),
    "SaveAsDialog": ("templates", "task.template_make"), "PreviewDialog": ("templates", ""),
    "PeopleImportDialog": ("imports", "people.import"), "ImportDialog": ("imports", "task.tree"), "GlossaryImportDialog": ("imports", "glossary.import"),
    "TaggedImportDialog": ("imports", "tagged.edit"), "TreeImportDialog": ("imports", "task.tree"), "EditReviewDialog": ("imports", "task.tree"),
    "PersonDialog": ("people_forms", "people.edit"), "LabelDialog": ("people_forms", "labels.edit"),
    "TaggedLabelDialog": ("people_forms", "tagged.edit"), "SuggestedPeopleDialog": ("people_forms", "people.suggested"),
    "FiledItselfDialog": ("form", "mail.filed_itself"), "BulkTodayDialog": ("form", "today.new_dates"), "OffTodayDialog": ("form", "today.project_off"),
    "LabelMatchDialog": ("people_forms", "labels.match"), "KeyMapDialog": ("keys", "tool.keys"), "UsageWindow": ("usage", "tool.usage"),
    "TidyDialog": ("form", "notes.tidy"), "TidyNotesDialog": ("form", "notes.tidy"), "RenameLinkDialog": ("form", "file.rename"),
    "RenameTopicDialog": ("form", "notes.topic"), "LinkBox": ("form", "notes.link"), "FileLinkBox": ("form", "notes.link"), "ProblemsDialog": ("form", "tool.problems"),
    "ReportDialog": ("form", "tool.check"),
}


#: What's done to a file in a list (``act`` in Find files and File search, and a work window's Files).
FILE_ACTS: Mapping[str, str] = {"open": "file.open", "show": "file.show", "copy": "file.copy", "pin": "file.pin"}


# ---- the lookups ----
def palette_feature(group: str, name: str) -> str | None:
    """A palette row's feature: None for one counted elsewhere (a view as it opens, a wheel's slot as its command runs)."""
    if group in PALETTE_GROUPS:
        return PALETTE_GROUPS[group]
    found = PALETTE.get(plain(name))
    if found is not None and (group in PALETTE_FIXED or group == "View"):
        return found
    if plain(name) in PALETTE_QUIET or group not in PALETTE_FIXED:
        return None
    return OTHER


def key_feature(window: str, keys: str) -> str | None:
    """A shortcut's feature in a window: None for one that only saves, closes or moves about."""
    found = KEYS.get(window, {}).get(keys) or KEYS[""].get(keys)
    return found or (None if keys in KEYS_QUIET else OTHER)


def menu_feature(window: str, title: str, text: str) -> str | None:
    """A menu line's feature in a window, by its own menu first, since a list of tasks or people holds the owner's words."""
    menu, line = plain(title), plain(text)
    if menu in SUBMENUS_QUIET:
        return None
    found = SUBMENUS.get(menu) or MENUS.get(f"{window}/{line}") or MENUS.get(line)
    return found or (None if line in MENUS_QUIET else OTHER)


def button_feature(window: str, text: str) -> str | None:
    """A button's feature in a window: None for one that only confirms, closes or picks, or is counted where it succeeds."""
    name = plain(text)
    found = BUTTONS.get(f"{window}/{name}") or BUTTONS.get(name)
    return found or (None if name in BUTTONS_QUIET else OTHER)


def link_feature(kind: str) -> str | None:
    """A page link's feature: None for one that folds or shows a part of the page."""
    return LINKS.get(kind) or (None if kind in LINKS_QUIET else OTHER)


def class_of(names: object) -> tuple[str, str]:
    """A window's kind and the feature its opening counts, from its class names, its own first."""
    for name in names:  # type: ignore[attr-defined]
        if name in CLASSES:
            return CLASSES[name]
    return "", ""
