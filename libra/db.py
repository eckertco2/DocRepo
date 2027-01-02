"""The database, ``System\\docs.db``: Libra's source of truth.

The schema is created here, and its version is kept in SQLite's ``user_version``.
SQLite writes the file itself, so its path goes through ``SafeFS.checked_path``
first. Connections run in autocommit mode; every change is made inside
``transaction()``, so a save either happens completely or not at all.

An older docs.db is brought up to date by ``MIGRATIONS``, in order, in one transaction. Before that, it's copied to the
backup folder, when one is set, as ``Database\\docs-before-v<old version>.db`` (release 5.88, ``backup.copy_before_upgrade``).

A connection waits up to ``BUSY_TIMEOUT`` for docs.db while another holds it (release 5.102), so a save made while a
backup copies the database waits for the copy rather than failing. The journal stays SQLite's default rollback journal,
not WAL: the data root may sit in a synced or network folder, where WAL's shared-memory file isn't safe.
"""
from __future__ import annotations

import contextlib
import logging
import sqlite3
from collections.abc import Collection, Iterable, Iterator
from pathlib import Path
from urllib.parse import quote

from libra.safe_fs import SafeFS

log = logging.getLogger(__name__)

DB_FILE = Path("System") / "docs.db"
SCHEMA_VERSION = 39
#: How long, in seconds, a statement waits for docs.db while another connection holds it (SQLite's busy timeout, release
#: 5.102) before it gives up with "database is locked". A backup's copy holds it for as long as the copy takes. Python's
#: own default is 5 seconds.
BUSY_TIMEOUT = 30.0

#: Each kind of ID: its letter and how many digits follow it.
ID_FORMATS = {"T": 6, "C": 6, "D": 6, "P": 3}

STATES = ("Not started", "In progress", "Parked", "Closed")
RECURRENCES = ("Daily", "Weekly", "Bi-weekly", "Monthly", "Quarterly", "Yearly")

SCHEMA = """
CREATE TABLE people (
    id             TEXT PRIMARY KEY,
    name           TEXT NOT NULL,
    hours_per_week REAL CHECK (hours_per_week IS NULL OR hours_per_week >= 0),
    status         TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'retired')),
    added_note     TEXT
);
CREATE TABLE person_aliases (
    person TEXT NOT NULL REFERENCES people(id),
    pos    INTEGER NOT NULL,
    alias  TEXT NOT NULL,
    PRIMARY KEY (person, pos)
);
CREATE TABLE labels (
    id     INTEGER PRIMARY KEY,
    name   TEXT NOT NULL UNIQUE COLLATE NOCASE,
    status TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'retired'))
);
CREATE TABLE label_keywords (
    label   INTEGER NOT NULL REFERENCES labels(id),
    pos     INTEGER NOT NULL,
    keyword TEXT NOT NULL,
    PRIMARY KEY (label, pos)
);
CREATE TABLE tasks (
    id             TEXT PRIMARY KEY,
    title          TEXT NOT NULL CHECK (title <> ''),
    state          TEXT NOT NULL CHECK (state IN ('Not started', 'In progress', 'Parked', 'Closed')),
    closed         TEXT,
    urgent         INTEGER NOT NULL DEFAULT 0,
    meeting        INTEGER NOT NULL DEFAULT 0,
    recurrence     TEXT CHECK (recurrence IN ('Daily', 'Weekly', 'Bi-weekly', 'Monthly', 'Quarterly', 'Yearly')),
    repeat_until   TEXT,
    start          TEXT,
    due            TEXT,
    deadline       TEXT,
    deadline_desc  TEXT,
    reminder       TEXT,
    lead_hours     REAL CHECK (lead_hours IS NULL OR lead_hours >= 0),
    assignee_hours REAL CHECK (assignee_hours IS NULL OR assignee_hours >= 0),
    inherit_labels INTEGER NOT NULL DEFAULT 1,
    description    TEXT NOT NULL DEFAULT '',
    current_status TEXT NOT NULL DEFAULT '',
    created        TEXT NOT NULL,
    created_by     TEXT NOT NULL,
    CHECK (repeat_until IS NULL OR recurrence IS NOT NULL),
    CHECK ((state = 'Closed') = (closed IS NOT NULL))
);
-- Parent links, oldest first. A task's first link is its first parent.
CREATE TABLE task_parents (
    id     INTEGER PRIMARY KEY,
    child  TEXT NOT NULL REFERENCES tasks(id),
    parent TEXT NOT NULL REFERENCES tasks(id),
    UNIQUE (child, parent),
    CHECK (child <> parent)
);
CREATE TABLE task_people (
    id     INTEGER PRIMARY KEY,
    task   TEXT NOT NULL REFERENCES tasks(id),
    person TEXT NOT NULL REFERENCES people(id),
    role   TEXT NOT NULL CHECK (role IN ('lead', 'assignee')),
    UNIQUE (task, person, role)
);
CREATE TABLE task_labels (
    id    INTEGER PRIMARY KEY,
    task  TEXT NOT NULL REFERENCES tasks(id),
    label INTEGER NOT NULL REFERENCES labels(id),
    UNIQUE (task, label)
);
-- Field changes, as shown in the status log. Values are display text, and NULL shows as "None".
-- via is the capture that made the change, or where it was made (Browse tool, Capture window, Reminders list).
-- (No semicolons in these comments: the schema is split on them.)
CREATE TABLE status_log (
    id         INTEGER PRIMARY KEY,
    task       TEXT NOT NULL REFERENCES tasks(id),
    at         TEXT NOT NULL,
    field      TEXT NOT NULL,
    from_value TEXT,
    to_value   TEXT,
    via        TEXT NOT NULL
);
-- Captures. The content text is in the capture's capture.md, and the title is how it's listed.
CREATE TABLE captures (
    id           TEXT PRIMARY KEY,
    saved        TEXT NOT NULL,
    source       TEXT NOT NULL CHECK (source IN ('typed', 'outlook_email', 'file_path')),
    task         TEXT REFERENCES tasks(id),
    types        TEXT NOT NULL,
    created_task TEXT REFERENCES tasks(id),
    filed_to     TEXT REFERENCES tasks(id),
    filed        TEXT,
    title        TEXT NOT NULL,
    summary      TEXT,
    summary_type TEXT,
    edited       TEXT
);
CREATE TABLE documents (
    id          TEXT PRIMARY KEY,
    name        TEXT NOT NULL,
    description TEXT,
    original    TEXT,
    capture     TEXT REFERENCES captures(id),
    status      TEXT NOT NULL DEFAULT 'Current',
    checked     TEXT,
    CHECK (original IS NOT NULL OR capture IS NOT NULL)
);
CREATE TABLE capture_documents (
    capture     TEXT NOT NULL REFERENCES captures(id),
    document    TEXT NOT NULL REFERENCES documents(id),
    pos         INTEGER NOT NULL,
    save_a_copy INTEGER NOT NULL DEFAULT 0,
    extract     INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (capture, document)
);
CREATE TABLE capture_attachments (
    capture TEXT NOT NULL REFERENCES captures(id),
    pos     INTEGER NOT NULL,
    name    TEXT NOT NULL,
    PRIMARY KEY (capture, pos)
);
-- A linked file that changed. It isn't a capture. It joins the raw text log of its document's tasks.
CREATE TABLE document_versions (
    id           INTEGER PRIMARY KEY,
    document     TEXT NOT NULL REFERENCES documents(id),
    at           TEXT NOT NULL,
    difference   TEXT NOT NULL,
    summary      TEXT,
    summary_type TEXT
);
CREATE TABLE saved_copies (
    id           INTEGER PRIMARY KEY,
    task         TEXT NOT NULL REFERENCES tasks(id),
    name         TEXT NOT NULL,
    document     TEXT NOT NULL REFERENCES documents(id),
    from_capture TEXT REFERENCES captures(id),
    replaced     TEXT,
    old          INTEGER NOT NULL DEFAULT 0
);
-- Agenda items: a task (subject), or a note with no task, on the agenda of a task or a person (target).
CREATE TABLE agenda_items (
    id        INTEGER PRIMARY KEY,
    subject   TEXT REFERENCES tasks(id),
    target    TEXT NOT NULL,
    note      TEXT NOT NULL DEFAULT '',
    added     TEXT NOT NULL,
    added_by  TEXT NOT NULL,
    closed    TEXT,
    how       TEXT CHECK (how IN ('Discussed', 'Removed')),
    closed_by TEXT,
    CHECK ((closed IS NULL) = (how IS NULL))
);
-- The capacity calendar: a cache rebuilt from the task fields.
CREATE TABLE work_calendar (
    person TEXT NOT NULL REFERENCES people(id),
    date   TEXT NOT NULL,
    task   TEXT NOT NULL REFERENCES tasks(id),
    hours  REAL NOT NULL,
    PRIMARY KEY (person, date, task)
);
CREATE INDEX work_calendar_by_date ON work_calendar(date);
CREATE INDEX work_calendar_by_task ON work_calendar(task);
CREATE TABLE id_counters (
    prefix TEXT PRIMARY KEY,
    last   INTEGER NOT NULL
);
"""

#: Changes from one schema version to the next. Version 2 (phase 3): how each document's text was pulled out, and its
#: size, modified time and checksum for the document checks; the app's daily state; reminders already shown.
#: Version 3 (phase 4): the search index. Version 4 (release 5.3): discarded tasks and captures, and agenda items closed
#: as Done (the Today list). Version 5 (release 5.4): each email capture's email layer 0 line.
#: Day one of projects (release 5.220, the design workspace's docs/mods/project-plan.md, decision 973), so every view reads
#: as it did: every task the weekly review took as a project at release 5.219 is marked, open or closed. That's a task
#: that isn't discarded, routine, a meeting, a plant event or a collection, with nothing above it but collections (a
#: collection stands aside for its own parents), none of them the built-in Quick tasks, known by its creator (``quick.CREATOR``, stored
#: by Libra's old name). The walk up takes each link once, so a loop in the links can't run on. Schema 32's upgrade runs it, and so does ``load-sample``
#: (``mark_day_one_projects``), so the sample reads as an upgraded data root does.
DAY_ONE_PROJECTS = """
WITH RECURSIVE up(task, above) AS (
    SELECT child, parent FROM task_parents
    UNION
    SELECT up.task, task_parents.parent FROM up JOIN task_parents ON task_parents.child = up.above
)
UPDATE tasks SET project = 1
WHERE discarded IS NULL AND recurrence IS NULL AND meeting = 0 AND plant_event = 0 AND collection = 0
  AND NOT EXISTS (SELECT 1 FROM up JOIN tasks AS a ON a.id = up.above
                  WHERE up.task = tasks.id AND (a.collection = 0 OR a.created_by = 'DocRepo'));
"""

MIGRATIONS = {
    2: """
ALTER TABLE documents ADD COLUMN text_status TEXT;
ALTER TABLE documents ADD COLUMN text_chars INTEGER;
ALTER TABLE documents ADD COLUMN text_note TEXT;
ALTER TABLE documents ADD COLUMN size INTEGER;
ALTER TABLE documents ADD COLUMN modified TEXT;
ALTER TABLE documents ADD COLUMN sha256 TEXT;
CREATE TABLE app_state (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
CREATE TABLE reminders_shown (
    task     TEXT NOT NULL REFERENCES tasks(id),
    reminder TEXT NOT NULL,
    shown    TEXT NOT NULL,
    PRIMARY KEY (task, reminder)
);
""",
    3: """
-- The search index: a cache of each capture's and document's text, from its capture.md or extracted.txt.
-- It can be rebuilt at any time (the rebuild command).
CREATE TABLE search_text (
    kind TEXT NOT NULL CHECK (kind IN ('capture', 'document')),
    id   TEXT NOT NULL,
    body TEXT NOT NULL,
    PRIMARY KEY (kind, id)
);
""",
    4: """
-- Discard (mods log round 1, M0021): a task or capture made by mistake is hidden, never deleted.
-- discarded is when, and discard_reason why. Bringing it back clears both.
ALTER TABLE tasks ADD COLUMN discarded TEXT;
ALTER TABLE tasks ADD COLUMN discard_reason TEXT;
ALTER TABLE captures ADD COLUMN discarded TEXT;
ALTER TABLE captures ADD COLUMN discard_reason TEXT;
-- Today (mods log round 1, M0016): the built-in agenda target today, whose items close as Done.
-- SQLite can't change a CHECK, so agenda_items is made again with Done allowed, keeping its rows and IDs.
CREATE TABLE agenda_items_new (
    id        INTEGER PRIMARY KEY,
    subject   TEXT REFERENCES tasks(id),
    target    TEXT NOT NULL,
    note      TEXT NOT NULL DEFAULT '',
    added     TEXT NOT NULL,
    added_by  TEXT NOT NULL,
    closed    TEXT,
    how       TEXT CHECK (how IN ('Discussed', 'Removed', 'Done')),
    closed_by TEXT,
    CHECK ((closed IS NULL) = (how IS NULL))
);
INSERT INTO agenda_items_new (id, subject, target, note, added, added_by, closed, how, closed_by)
    SELECT id, subject, target, note, added, added_by, closed, how, closed_by FROM agenda_items;
DROP TABLE agenda_items;
ALTER TABLE agenda_items_new RENAME TO agenda_items;
""",
    5: """
-- Email layer 0 (mods log round 1, M0024): what it kept from an email and what it left out, in words.
ALTER TABLE captures ADD COLUMN email_layer_0 TEXT;
""",
    6: """
-- Formatted content text (mods log round 2, M0045): the capture's content text in capture.md is markup (libra/markup.py).
ALTER TABLE captures ADD COLUMN formatted INTEGER NOT NULL DEFAULT 0;
""",
    7: """
-- Items and meeting notes (mods log round 2, M0048 phase 2, M0052, release 5.8): an item's notes and what it is (task,
-- note, update or decision, or "notes" for a meeting's notes), and the meeting the notes made.
ALTER TABLE captures ADD COLUMN from_notes TEXT REFERENCES captures(id);
ALTER TABLE captures ADD COLUMN item TEXT;
ALTER TABLE captures ADD COLUMN meeting TEXT REFERENCES tasks(id);
""",
    8: """
-- People, labels and task fields (mods log round 2, M0028, M0031, M0033, M0034, M0038, M0051, release 5.9): a person's
-- email, group and role, a label's parent label, a task's Plant event tick, and its reference fields, named in Settings.
ALTER TABLE people ADD COLUMN email TEXT;
ALTER TABLE people ADD COLUMN person_group TEXT;
ALTER TABLE people ADD COLUMN role TEXT;
ALTER TABLE labels ADD COLUMN parent INTEGER REFERENCES labels(id);
ALTER TABLE tasks ADD COLUMN plant_event INTEGER NOT NULL DEFAULT 0;
CREATE TABLE task_references (
    task  TEXT NOT NULL REFERENCES tasks(id),
    name  TEXT NOT NULL,
    value TEXT NOT NULL,
    PRIMARY KEY (task, name)
);
""",
    9: """
-- Priorities (mods log round 2, M0029, M0030, decision 23, release 5.23): a task's bucket, and its place in the bucket.
ALTER TABLE tasks ADD COLUMN priority TEXT CHECK (priority IN ('critical', 'high', 'medium', 'parking'));
ALTER TABLE tasks ADD COLUMN priority_rank INTEGER;
""",
    10: """
-- The notes page (release 5.25, the notes page plan's decisions 95 to 120): each task's notes as one page of markup
-- (libra/notes_page.py), and the page as it stood at the end of each day it changed (at, its last change), by_owner when
-- the owner edited it.
-- day_headings is whether new captures go under a heading for their day: NULL is the default, on for a meeting.
CREATE TABLE task_pages (
    task    TEXT PRIMARY KEY REFERENCES tasks(id),
    body    TEXT NOT NULL,
    updated TEXT NOT NULL
);
CREATE TABLE task_page_versions (
    task     TEXT NOT NULL REFERENCES tasks(id),
    day      TEXT NOT NULL,
    body     TEXT NOT NULL,
    by_owner INTEGER NOT NULL DEFAULT 0,
    at       TEXT NOT NULL,
    PRIMARY KEY (task, day)
);
ALTER TABLE tasks ADD COLUMN day_headings INTEGER;
-- The search index learns pages. It's a cache, so it's made again and rebuilt (search.needs_rebuild).
DROP TABLE search_text;
CREATE TABLE search_text (
    kind TEXT NOT NULL CHECK (kind IN ('capture', 'document', 'page')),
    id   TEXT NOT NULL,
    body TEXT NOT NULL,
    PRIMARY KEY (kind, id)
);
""",
    11: """
-- Pictures and files put on a notes page (release 5.27, decisions 124 to 126): each is a capture of its own, made on the
-- page, whose block there is its picture or file line and the description under it, not a caption.
ALTER TABLE captures ADD COLUMN page_made INTEGER NOT NULL DEFAULT 0;
""",
    12: """
-- Key dates (release 5.31, the key dates plan, decisions 146 to 155): dated line items on a task, any number, beside its
-- own Start, Due and Deadline: a start, an end or both, a description, ticks for a plant activity (a plant event of its
-- own), a hard deadline and done (the day it was ticked), and its place in the task's own order.
CREATE TABLE task_dates (
    id          INTEGER PRIMARY KEY,
    task        TEXT NOT NULL REFERENCES tasks(id),
    start_day   TEXT,
    end_day     TEXT,
    description TEXT NOT NULL DEFAULT '',
    plant       INTEGER NOT NULL DEFAULT 0,
    deadline    INTEGER NOT NULL DEFAULT 0,
    done        TEXT,
    pos         INTEGER NOT NULL,
    CHECK (start_day IS NOT NULL OR end_day IS NOT NULL)
);
CREATE INDEX task_dates_task ON task_dates (task, pos);
""",
    13: """
-- The Task view (release 5.35, the task overview design's decisions 159 and 160): what the owner did with a file from
-- Libra (opened it, showed it in File Explorer, copied its path or link), for Recent, Last opened and the search's
-- tie-breaks. And each task's pinned files, its key documents, in the owner's order.
CREATE TABLE document_uses (
    id       INTEGER PRIMARY KEY,
    document TEXT NOT NULL REFERENCES documents(id),
    task     TEXT REFERENCES tasks(id),
    at       TEXT NOT NULL,
    action   TEXT NOT NULL CHECK (action IN ('open', 'show', 'copy_path', 'copy_link'))
);
CREATE INDEX document_uses_document ON document_uses (document, at);
CREATE TABLE task_pins (
    task     TEXT NOT NULL REFERENCES tasks(id),
    document TEXT NOT NULL REFERENCES documents(id),
    pos      INTEGER NOT NULL,
    PRIMARY KEY (task, document)
);
""",
    14: """
-- Task templates (release 5.44, the task templates design's decisions 180 to 195): a template is its own records, so
-- nothing that reads tasks can see one. It's a small tree of rows, and its name and description are its top row's.
-- A row's notes are its starting notes, as notes page markup, copied once to each task made from it.
CREATE TABLE templates (
    id             INTEGER PRIMARY KEY,
    created        TEXT NOT NULL,
    discarded      TEXT,
    discard_reason TEXT
);
CREATE TABLE template_rows (
    id             INTEGER PRIMARY KEY,
    template       INTEGER NOT NULL REFERENCES templates(id),
    parent         INTEGER REFERENCES template_rows(id),
    place          INTEGER NOT NULL,
    title          TEXT NOT NULL CHECK (title <> ''),
    description    TEXT NOT NULL DEFAULT '',
    inherit_labels INTEGER NOT NULL DEFAULT 1,
    lead_hours     REAL CHECK (lead_hours IS NULL OR lead_hours >= 0),
    assignee_hours REAL CHECK (assignee_hours IS NULL OR assignee_hours >= 0),
    urgent         INTEGER NOT NULL DEFAULT 0,
    meeting        INTEGER NOT NULL DEFAULT 0,
    plant_event    INTEGER NOT NULL DEFAULT 0,
    recurrence     TEXT CHECK (recurrence IN ('Daily', 'Weekly', 'Bi-weekly', 'Monthly', 'Quarterly', 'Yearly')),
    notes          TEXT NOT NULL DEFAULT ''
);
CREATE INDEX template_rows_tree ON template_rows (template, parent, place);
CREATE TABLE template_row_people (
    id     INTEGER PRIMARY KEY,
    row_id INTEGER NOT NULL REFERENCES template_rows(id),
    person TEXT NOT NULL REFERENCES people(id),
    role   TEXT NOT NULL CHECK (role IN ('lead', 'assignee')),
    UNIQUE (row_id, person, role)
);
CREATE TABLE template_row_labels (
    id     INTEGER PRIMARY KEY,
    row_id INTEGER NOT NULL REFERENCES template_rows(id),
    label  INTEGER NOT NULL REFERENCES labels(id),
    UNIQUE (row_id, label)
);
-- Which row a task was made from, and its tree's top task. Kept apart from tasks, so the Task record is unchanged.
CREATE TABLE task_template (
    task   TEXT PRIMARY KEY REFERENCES tasks(id),
    row_id INTEGER NOT NULL REFERENCES template_rows(id),
    tree   TEXT NOT NULL REFERENCES tasks(id)
);
CREATE INDEX task_template_row ON task_template (row_id);
CREATE INDEX task_template_tree ON task_template (tree);
-- The fields of a task that still follow its row (decisions 183 and 184), named as tasks.update_task names them.
CREATE TABLE task_links (
    task  TEXT NOT NULL REFERENCES tasks(id),
    field TEXT NOT NULL,
    PRIMARY KEY (task, field)
);
""",
    15: """
-- A template's Changes list (release 5.45, decision 187): one line a save, in its words as they stood, since a row can be
-- taken out later. what is changed, added or removed. reached is how many tasks or trees it changed (for removed, the tasks
-- discarded), and left_out how many it offered and left as they were (for removed, the tasks kept).
CREATE TABLE template_log (
    id       INTEGER PRIMARY KEY,
    template INTEGER NOT NULL REFERENCES templates(id),
    at       TEXT NOT NULL,
    what     TEXT NOT NULL CHECK (what IN ('changed', 'added', 'removed')),
    text     TEXT NOT NULL,
    reached  INTEGER NOT NULL DEFAULT 0,
    left_out INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX template_log_template ON template_log (template, id);
""",
    16: """
-- Duration and hours a day (release 5.46, the task templates design's decisions 189 to 191), on tasks and template rows:
-- a length in days, kept when the dates move, whether those days run through weekends, and each role's rate. With a rate,
-- lead_hours or assignee_hours stays the total, worked out from it and the length.
ALTER TABLE tasks ADD COLUMN duration INTEGER CHECK (duration IS NULL OR duration >= 1);
ALTER TABLE tasks ADD COLUMN calendar_days INTEGER NOT NULL DEFAULT 0;
ALTER TABLE tasks ADD COLUMN lead_per_day REAL CHECK (lead_per_day IS NULL OR lead_per_day >= 0);
ALTER TABLE tasks ADD COLUMN assignee_per_day REAL CHECK (assignee_per_day IS NULL OR assignee_per_day >= 0);
ALTER TABLE template_rows ADD COLUMN duration INTEGER CHECK (duration IS NULL OR duration >= 1);
ALTER TABLE template_rows ADD COLUMN calendar_days INTEGER NOT NULL DEFAULT 0;
ALTER TABLE template_rows ADD COLUMN lead_per_day REAL CHECK (lead_per_day IS NULL OR lead_per_day >= 0);
ALTER TABLE template_rows ADD COLUMN assignee_per_day REAL CHECK (assignee_per_day IS NULL OR assignee_per_day >= 0);
""",
    17: """
-- Involvement (release 5.47, the task templates design's decisions 192 and 196): the percentage of a role's hours that land on
-- one person on one task, 100 by default. It isn't a split: on a 12-hour task, 25 is 3 hours and 100 is still 12.
ALTER TABLE task_people ADD COLUMN involvement INTEGER NOT NULL DEFAULT 100 CHECK (involvement BETWEEN 0 AND 100);
ALTER TABLE template_row_people ADD COLUMN involvement INTEGER NOT NULL DEFAULT 100 CHECK (involvement BETWEEN 0 AND 100);
""",
    18: """
-- Hours a week (release 5.49, the task templates design's decision 260): a third way to state a role's hours, beside hours in all
-- and hours a day. A role has one rate at most. The total stays in lead_hours and assignee_hours, worked out from it.
ALTER TABLE tasks ADD COLUMN lead_per_week REAL CHECK (lead_per_week IS NULL OR lead_per_week >= 0);
ALTER TABLE tasks ADD COLUMN assignee_per_week REAL CHECK (assignee_per_week IS NULL OR assignee_per_week >= 0);
ALTER TABLE template_rows ADD COLUMN lead_per_week REAL CHECK (lead_per_week IS NULL OR lead_per_week >= 0);
ALTER TABLE template_rows ADD COLUMN assignee_per_week REAL CHECK (assignee_per_week IS NULL OR assignee_per_week >= 0);
""",
    19: """
-- Ties (release 5.50, the task templates design's decisions 245 to 259): a task's Start or Due set from another date. Each date has
-- one at most. The source is a task, and its key date when key_date is set. What a tie works out is kept in tasks.start and tasks.due.
CREATE TABLE task_ties (
    task      TEXT NOT NULL REFERENCES tasks(id),
    field     TEXT NOT NULL CHECK (field IN ('start', 'due')),
    source    TEXT NOT NULL REFERENCES tasks(id),
    key_date  INTEGER REFERENCES task_dates(id),
    point     TEXT NOT NULL CHECK (point IN ('start', 'end')),
    amount    INTEGER NOT NULL CHECK (amount >= 0),
    unit      TEXT NOT NULL CHECK (unit IN ('workdays', 'weeks')),
    direction TEXT NOT NULL CHECK (direction IN ('before', 'after')),
    PRIMARY KEY (task, field)
);
CREATE INDEX task_ties_source ON task_ties (source);
CREATE INDEX task_ties_key_date ON task_ties (key_date);
""",
    20: """
-- A template's timing (release 5.51, the task templates design's decisions 248 and 255): its anchor, and a tie for each row's Start or
-- Due, whose source is another row, or the anchor when source_row is empty. A tie's gap following its row is start_tie or due_tie in task_links.
ALTER TABLE templates ADD COLUMN anchor_row INTEGER REFERENCES template_rows(id);
CREATE TABLE template_row_ties (
    row_id     INTEGER NOT NULL REFERENCES template_rows(id),
    field      TEXT NOT NULL CHECK (field IN ('start', 'due')),
    source_row INTEGER REFERENCES template_rows(id),
    point      TEXT NOT NULL CHECK (point IN ('start', 'end')),
    amount     INTEGER NOT NULL CHECK (amount >= 0),
    unit       TEXT NOT NULL CHECK (unit IN ('workdays', 'weeks')),
    direction  TEXT NOT NULL CHECK (direction IN ('before', 'after')),
    PRIMARY KEY (row_id, field)
);
CREATE INDEX template_row_ties_source ON template_row_ties (source_row);
""",
    21: """
-- Each email in a capture (round 7's item 93, decisions 331 and 332, release 5.74): its place among the capture's emails, the .msg file
-- it's saved as (none when there was nothing to save), its subject, sender and sent time, and the description typed on its row. The
-- knowledge base's K1 plans this table, and adds Outlook's identifiers to it. Emails captured before have no rows.
CREATE TABLE capture_emails (
    capture     TEXT NOT NULL REFERENCES captures(id),
    pos         INTEGER NOT NULL,
    file        TEXT,
    subject     TEXT NOT NULL DEFAULT '',
    sender      TEXT NOT NULL DEFAULT '',
    sent        TEXT NOT NULL DEFAULT '',
    description TEXT,
    PRIMARY KEY (capture, pos)
);
""",
    22: """
-- Tagged labels (release 5.79, the tagged labels plan, decisions 365 to 381): plant tags found in everything Libra reads.
-- The glossary: each tagged label, matched by its letters and digits in capitals (its key, so V-110 and V110 are one), with
-- its description, how it came (an import, a pattern or by hand), the pattern's name for one a pattern found (release
-- 5.80), and whether it's in the glossary or only suggested (release 5.80).
CREATE TABLE tagged_labels (
    id          INTEGER PRIMARY KEY,
    label       TEXT NOT NULL,
    key         TEXT NOT NULL UNIQUE,
    description TEXT NOT NULL DEFAULT '',
    status      TEXT NOT NULL DEFAULT 'glossary' CHECK (status IN ('glossary', 'suggested')),
    came        TEXT NOT NULL DEFAULT 'import' CHECK (came IN ('import', 'pattern', 'hand')),
    pattern     TEXT,
    source      TEXT,
    added       TEXT NOT NULL
);
CREATE TABLE tagged_aliases (
    label INTEGER NOT NULL REFERENCES tagged_labels(id),
    alias TEXT NOT NULL,
    pos   INTEGER NOT NULL,
    PRIMARY KEY (label, alias)
);
-- A cache, rebuilt from search_text: each capture's, document's and notes page's tag-like words as written (a letter and
-- a digit, its parts joined by one mark each), so a change to the glossary is matched again without reading any text.
CREATE TABLE tagged_words (
    kind TEXT NOT NULL CHECK (kind IN ('capture', 'document', 'page')),
    id   TEXT NOT NULL,
    word TEXT NOT NULL,
    n    INTEGER NOT NULL,
    PRIMARY KEY (kind, id, word)
);
-- A cache too: what each item mentions, how it was found, how often, and as written (JSON: each spelling and its count).
CREATE TABLE tagged_mentions (
    kind    TEXT NOT NULL CHECK (kind IN ('capture', 'document', 'page')),
    id      TEXT NOT NULL,
    label   INTEGER NOT NULL REFERENCES tagged_labels(id),
    how     TEXT NOT NULL,
    n       INTEGER NOT NULL,
    written TEXT NOT NULL,
    PRIMARY KEY (kind, id, label)
);
CREATE INDEX tagged_mentions_by_label ON tagged_mentions (label);
-- The owner's own changes on a capture or a document (decision 376): a tagged label removed, or added by hand. Kept apart
-- from what's found, so reading the text again never undoes them. By key, so they outlive a respelling.
CREATE TABLE tagged_choices (
    kind   TEXT NOT NULL CHECK (kind IN ('capture', 'document')),
    id     TEXT NOT NULL,
    key    TEXT NOT NULL,
    choice TEXT NOT NULL CHECK (choice IN ('added', 'removed')),
    at     TEXT NOT NULL,
    PRIMARY KEY (kind, id, key)
);
""",
    23: """
-- Each email's Outlook identifiers (the knowledge base's stage K8, release 5.101, KB decisions 32 to 34), read from its .msg
-- without Outlook: the conversation's key (the GUID in its conversation index, as hex), the whole index, Outlook's
-- ConversationID, topic and conversation index tracking flag, and its Message-ID, In-Reply-To and References. Where Outlook
-- keeps it (EntryID and StoreID) moves here from app_state, where release 5.93 kept it until a schema change.
ALTER TABLE capture_emails ADD COLUMN conversation TEXT;
ALTER TABLE capture_emails ADD COLUMN conversation_index TEXT;
ALTER TABLE capture_emails ADD COLUMN conversation_id TEXT;
ALTER TABLE capture_emails ADD COLUMN conversation_topic TEXT;
ALTER TABLE capture_emails ADD COLUMN conversation_tracking INTEGER;
ALTER TABLE capture_emails ADD COLUMN message_id TEXT;
ALTER TABLE capture_emails ADD COLUMN in_reply_to TEXT;
ALTER TABLE capture_emails ADD COLUMN refs TEXT;
ALTER TABLE capture_emails ADD COLUMN entry_id TEXT;
ALTER TABLE capture_emails ADD COLUMN store_id TEXT;
CREATE INDEX capture_emails_conversation ON capture_emails (conversation);
CREATE INDEX capture_emails_message_id ON capture_emails (message_id);
UPDATE capture_emails SET
    entry_id = NULLIF((SELECT json_extract(a.value, '$[' || capture_emails.pos || '][0]') FROM app_state a
                       WHERE a.key = 'outlook_places:' || capture_emails.capture AND json_valid(a.value)), ''),
    store_id = NULLIF((SELECT json_extract(a.value, '$[' || capture_emails.pos || '][1]') FROM app_state a
                       WHERE a.key = 'outlook_places:' || capture_emails.capture AND json_valid(a.value)), '')
WHERE EXISTS (SELECT 1 FROM app_state a WHERE a.key = 'outlook_places:' || capture_emails.capture);
DELETE FROM app_state WHERE substr(key, 1, 15) = 'outlook_places:';
-- T-mails (KB decisions 35 to 46): an email Libra opens from a task, new or a reply to one of a capture's emails. Its
-- conversation follows the task from when it's opened; ``capture`` is what its sent copy became. Used from release B on.
CREATE TABLE t_mails (
    id                 INTEGER PRIMARY KEY,
    task               TEXT NOT NULL REFERENCES tasks(id),
    kind               TEXT NOT NULL CHECK (kind IN ('new', 'reply')),
    reply_capture      TEXT REFERENCES captures(id),
    reply_pos          INTEGER,
    opened             TEXT NOT NULL,
    conversation       TEXT,
    conversation_index TEXT,
    capture            TEXT REFERENCES captures(id)
);
CREATE INDEX t_mails_conversation ON t_mails (conversation);
""",
    24: """
-- A reminder that repeats (release 5.117, decision 416): its rule (week:mon,thu, month:15, month:last, workday:3,
-- workday:last or days:5, ``repeats.parse``) and the last day it may come round. Each time it comes round, the task goes
-- on Today and ``reminder`` moves on to the next time. Not the task's recurrence, which is for routine work's hours.
ALTER TABLE tasks ADD COLUMN reminder_repeat TEXT;
ALTER TABLE tasks ADD COLUMN reminder_until TEXT;
""",
    25: """
-- T-mails' kinds (release 5.125, the cold-eyes plan's decision 485): ``ask`` is Ask for an update's, a new T-mail with its
-- To, Subject and words filled in; ``report`` is kept for a one-project status report (decision 507). SQLite can't change
-- a CHECK, so the table is made again, as agenda_items was in migration 4, with every row kept.
CREATE TABLE t_mails_new (
    id                 INTEGER PRIMARY KEY,
    task               TEXT NOT NULL REFERENCES tasks(id),
    kind               TEXT NOT NULL CHECK (kind IN ('new', 'reply', 'ask', 'report')),
    reply_capture      TEXT REFERENCES captures(id),
    reply_pos          INTEGER,
    opened             TEXT NOT NULL,
    conversation       TEXT,
    conversation_index TEXT,
    capture            TEXT REFERENCES captures(id)
);
INSERT INTO t_mails_new (id, task, kind, reply_capture, reply_pos, opened, conversation, conversation_index, capture)
    SELECT id, task, kind, reply_capture, reply_pos, opened, conversation, conversation_index, capture FROM t_mails;
DROP TABLE t_mails;
ALTER TABLE t_mails_new RENAME TO t_mails;
CREATE INDEX t_mails_conversation ON t_mails (conversation);
CREATE INDEX t_mails_task ON t_mails (task, opened);
""",
    26: """
-- Meeting links (release 5.127, the cold-eyes plan's decision 491): an Outlook appointment's subject, by its key (case and
-- RE:, FW:, Updated: and the like set aside, ``meetings.subject_key``), linked once to a task, its agenda, or to a person,
-- theirs, so a weekly meeting is linked once. ``subject`` is the subject as it was when linked, for Settings' list.
CREATE TABLE meeting_links (
    key     TEXT PRIMARY KEY,
    subject TEXT NOT NULL,
    task    TEXT REFERENCES tasks(id),
    person  TEXT REFERENCES people(id),
    linked  TEXT NOT NULL,
    CHECK ((task IS NULL) <> (person IS NULL))
);
""",
    27: """
-- The weekly review (release 5.128, the cold-eyes plan's decisions 498 and 499, built as 26 and 27 since 5.127's meeting
-- links merged first): when a task was last marked reviewed, and its own review interval in weeks (1, 2 or 4, or 0 for never).
-- With no interval of its own, an open top-level task is reviewed as often as Settings says, and any other task isn't.
-- Neither goes into the status log: Libra keeps the last review, not a history of them (decision 503).
ALTER TABLE tasks ADD COLUMN reviewed TEXT;
ALTER TABLE tasks ADD COLUMN review_every INTEGER CHECK (review_every IS NULL OR review_every IN (0, 1, 2, 4));
""",
    28: """
-- Waits (release 5.139, the design workspace's docs/mods/email-progress-plan.md, decisions 580, 581 and 597, built as 26 and
-- 28 once 5.127's and 5.128's merged first): a task is
-- waiting while the owner waits for an answer from someone, since a day, until a reply, Got it, a newer wait or closing it
-- ends it. ``follow_up`` is the day the task's Reminder was set to; ``reminder_before`` the task's own later reminder,
-- which comes back after. One open wait per task at most.
CREATE TABLE waits (
    id              INTEGER PRIMARY KEY,
    task            TEXT NOT NULL REFERENCES tasks(id),
    since           TEXT NOT NULL,
    line            TEXT NOT NULL DEFAULT '',
    t_mail          INTEGER REFERENCES t_mails(id),
    capture         TEXT REFERENCES captures(id),
    follow_up       TEXT,
    reminder_before TEXT,
    ended           TEXT,
    ended_by        TEXT CHECK (ended_by IS NULL OR ended_by IN ('reply', 'got it', 'logged again'))
);
CREATE INDEX waits_task ON waits (task, ended);
CREATE TABLE wait_people (
    wait   INTEGER NOT NULL REFERENCES waits(id),
    person TEXT NOT NULL REFERENCES people(id),
    PRIMARY KEY (wait, person)
);
-- T-mails' kind ``progress``: an email logged with Log progress (decision 597). Made again, as in migration 25.
CREATE TABLE t_mails_new (
    id                 INTEGER PRIMARY KEY,
    task               TEXT NOT NULL REFERENCES tasks(id),
    kind               TEXT NOT NULL CHECK (kind IN ('new', 'reply', 'ask', 'report', 'progress')),
    reply_capture      TEXT REFERENCES captures(id),
    reply_pos          INTEGER,
    opened             TEXT NOT NULL,
    conversation       TEXT,
    conversation_index TEXT,
    capture            TEXT REFERENCES captures(id)
);
INSERT INTO t_mails_new (id, task, kind, reply_capture, reply_pos, opened, conversation, conversation_index, capture)
    SELECT id, task, kind, reply_capture, reply_pos, opened, conversation, conversation_index, capture FROM t_mails;
DROP TABLE t_mails;
ALTER TABLE t_mails_new RENAME TO t_mails;
CREATE INDEX t_mails_conversation ON t_mails (conversation);
CREATE INDEX t_mails_task ON t_mails (task, opened);
""",
    29: """
-- Today in the owner's order (release 5.148, the design workspace's docs/mods/today-order-plan.md, decisions 643 and 647):
-- an open agenda item's place in its list, 1 at the top. Empty until the item has a place, then set for every open Today
-- item at the first drag, Move to top or bottom, or Alt+Up and Alt+Down, and a new item goes after the last. Until then
-- Today is in the order its items were added. Any agenda could use it, though only Today's are set.
ALTER TABLE agenda_items ADD COLUMN pos INTEGER;
""",
    30: """
-- Collections (release 5.167, the design workspace's docs/mods/collections-and-kinds-plan.md, decisions 774 and 778): a
-- container in the task tree that isn't work, a place for notes, files, links, captures, tasks and other collections. It's
-- a flag on the task's row, as Meeting and Plant event are, so its page, files and place in the tree stay where they are.
-- A task's kind (single, parent or routine) is worked out from what's stored, never stored (decision 775). The built-in
-- Quick tasks, known by its creator (quick.CREATOR, stored by Libra's old name), becomes a collection, being one already in all but name.
ALTER TABLE tasks ADD COLUMN collection INTEGER NOT NULL DEFAULT 0 CHECK (collection IN (0, 1));
UPDATE tasks SET collection = 1 WHERE created_by = 'DocRepo';
""",
    31: """
-- Glossaries (release 5.171, the design workspace's docs/mods/glossaries-plan.md, decisions 802 and 803): tables the owner
-- imports whole from a sheet, each with a name and its own columns, kept apart from the tag list (tagged_labels). A
-- glossary's columns are a JSON list of their names, in the sheet's order. Its tag_column is the one whose cells are tags
-- (an index into them), or none. Its source is the file it came from, as words, and imported is when. A row's cells are a
-- JSON list in the columns' order, and folded is its text folded for matching (case and marks aside). Model never reads them.
CREATE TABLE glossaries (
    id         INTEGER PRIMARY KEY,
    name       TEXT NOT NULL UNIQUE COLLATE NOCASE,
    columns    TEXT NOT NULL,
    tag_column INTEGER,
    source     TEXT NOT NULL DEFAULT '',
    imported   TEXT NOT NULL
);
CREATE TABLE glossary_rows (
    glossary INTEGER NOT NULL REFERENCES glossaries(id) ON DELETE CASCADE,
    pos      INTEGER NOT NULL,
    cells    TEXT NOT NULL,
    folded   TEXT NOT NULL,
    PRIMARY KEY (glossary, pos)
);
""",
    32: """
-- Projects (release 5.220, the design workspace's docs/mods/project-plan.md, decisions 971 and 973): a project is a task the
-- owner has marked as the hub for the work under it, a flag on the task's row as Collection is. Set and cleared only by
-- tasks.set_project, which logs it as "Project". A routine, a meeting or a collection keeps a mark unseen (decision 994).
ALTER TABLE tasks ADD COLUMN project INTEGER NOT NULL DEFAULT 0 CHECK (project IN (0, 1));
""" + DAY_ONE_PROJECTS,
    33: """
-- The sort (release 5.264, the design workspace's docs/mods/email-intake-plan.md, decision 1215): each sort file Libra
-- found in Copilot's folder, checked and kept in Imports (its name there), by its text's digest, so a file is applied
-- once. sorted_at is the file's own, found when Libra found it, failed the check's code for a file it couldn't use, and
-- undone when the batch Undo ran. Written only by libra.sort_apply.
CREATE TABLE sorts (
    id        INTEGER PRIMARY KEY,
    file      TEXT NOT NULL,
    digest    TEXT NOT NULL UNIQUE,
    sorted_at TEXT NOT NULL DEFAULT '',
    found     TEXT NOT NULL,
    failed    TEXT,
    undone    TEXT
);
-- Each record of a sort file, in its list's order (pos from 0): the email capture it names, the record as the check kept
-- it (JSON), and what became of it. An email is filed or aside (at once, sure), waiting, accepted or changed (filed in
-- the review), left (left unfiled), gone (filed or discarded by hand before its turn) or replaced (a later sort came
-- while it waited). A decision or a task is waiting, made, left (not made) or replaced. A record the check dropped that
-- the review can't act on is dropped. An Undo puts an item back to waiting, so undone is allowed and not written yet.
-- chosen is the task it was filed to when that isn't the proposal's, or a decision's or task's changes (JSON). made is
-- the capture, task or wait the review made (C004230, T000512, W:41). moved is the saved files a filing moved (JSON
-- pairs, the task's file then the capture folder's, relative to the data root). at is when it last changed.
CREATE TABLE sort_items (
    sort     INTEGER NOT NULL REFERENCES sorts(id),
    part     TEXT NOT NULL CHECK (part IN ('email', 'decision', 'task')),
    pos      INTEGER NOT NULL,
    capture  TEXT,
    proposal TEXT NOT NULL DEFAULT '{}',
    state    TEXT NOT NULL CHECK (state IN ('filed', 'aside', 'waiting', 'accepted', 'changed', 'left', 'undone', 'gone',
                                            'replaced', 'made', 'dropped')),
    chosen   TEXT,
    made     TEXT,
    moved    TEXT,
    at       TEXT,
    PRIMARY KEY (sort, part, pos)
);
CREATE INDEX sort_items_capture ON sort_items (capture);
CREATE INDEX sort_items_state ON sort_items (state);
""",
    34: """
-- The email intake (release 5.265, the design workspace's docs/mods/email-intake-plan.md, decision 1196): each email it
-- pulled from Outlook, by its place there (EntryID and its store's ID), so it's pulled once. folder is its folder's path
-- as the intake names it (Inbox, Sent Items, or a path from Settings), received when it was received or sent, and at when
-- the row was written. capture is the capture made of it, and filed the task its conversation filed it on (decision
-- 1195), NULL when it waits unfiled. skipped is why none was made: refused and a COM code (Outlook wouldn't copy it),
-- not read (its copy couldn't be read), not saved (its capture failed three sweeps running), gone (it had left the
-- folder), captured (a capture already held it, as a T-mail watch saves one) or held (a T-mail watch still waits for
-- its conversation, decision 1230, tried again at the next sweep: conversation is its key for that). Written only by
-- libra.intake.
CREATE TABLE intake_emails (
    entry_id     TEXT NOT NULL,
    store_id     TEXT NOT NULL DEFAULT '',
    folder       TEXT NOT NULL,
    received     TEXT,
    conversation TEXT,
    capture      TEXT REFERENCES captures(id),
    filed        TEXT,
    skipped      TEXT,
    at           TEXT NOT NULL,
    PRIMARY KEY (entry_id, store_id)
);
CREATE INDEX intake_emails_capture ON intake_emails (capture);
CREATE INDEX intake_emails_at ON intake_emails (at);
CREATE INDEX intake_emails_skipped ON intake_emails (skipped);
-- Each folder the intake pulls from, by its path: everything received (or sent) from oldest to newest is done, and the
-- newest emails are pulled from the top down to newest, fill_top the top they started from and fill_at how far down
-- they've come (both NULL between sweeps). error is the last thing that went wrong there, as a phrase and a code, and
-- error_at when.
CREATE TABLE intake_folders (
    path     TEXT PRIMARY KEY COLLATE NOCASE,
    newest   TEXT,
    oldest   TEXT,
    fill_top TEXT,
    fill_at  TEXT,
    error    TEXT,
    error_at TEXT
);
""",
    35: """
-- A link's own name (release 5.270, the design workspace's docs/mods/file-navigation-plan.md, decision 1324): the name the
-- owner gave it with Rename…, which it's listed by before anything its address or title says. NULL or '' when it has
-- none. Written only by libra.edits.rename_link.
ALTER TABLE documents ADD COLUMN own_name TEXT;
""",
    36: """
-- An unfiled email follows its conversation (release 5.274, the design workspace's docs/mods/memos-2026-12-16-plan.md,
-- decisions 1347 to 1349): each unfiled email capture a sweep filed onto the one task its conversation is on. via is the
-- capture whose filing it followed (NULL when that was a T-mail's alone), how how its email was known (message, by its
-- own Message-ID's filings, conversation, or reply, by the email it answers), closed whether the task was closed then,
-- moved the saved files the filing moved (JSON pairs, the task's file then the capture folder's, relative to the data
-- root, as a sort's filing keeps them), at the sweep's time (one for every row of a sweep) and undone when its Undo
-- un-filed it. A capture with any row is never followed again. Written only by libra.follow.
CREATE TABLE follows (
    capture TEXT NOT NULL REFERENCES captures(id),
    task    TEXT NOT NULL REFERENCES tasks(id),
    via     TEXT,
    how     TEXT NOT NULL CHECK (how IN ('message', 'conversation', 'reply')),
    closed  INTEGER NOT NULL DEFAULT 0,
    moved   TEXT,
    at      TEXT NOT NULL,
    undone  TEXT,
    PRIMARY KEY (capture, at)
);
CREATE INDEX follows_capture ON follows (capture);
""",
    37: """
-- The sorter in batches (release 5.281, the design workspace's docs/mods/memos-2026-12-16-plan.md, decision 1354): each
-- sort file Libra found in Copilot's folder, the sort it went to (a file found while the latest sort still has anything
-- waiting joins that sort), its name as kept in Imports, its text's digest (unique, so a file is applied once), the
-- file's sorted_at, when it was found and the check's code when it failed. Every sort's own file is copied in as its first
-- row. Written only by libra.sort_apply.
CREATE TABLE sort_files (
    id        INTEGER PRIMARY KEY,
    sort      INTEGER REFERENCES sorts(id),
    file      TEXT,
    digest    TEXT NOT NULL UNIQUE,
    sorted_at TEXT,
    found     TEXT,
    failed    TEXT
);
CREATE INDEX sort_files_sort ON sort_files (sort);
INSERT INTO sort_files (sort, file, digest, sorted_at, found, failed)
    SELECT id, file, digest, sorted_at, found, failed FROM sorts ORDER BY id;
-- The batch each unfiled email to sort was given (release 5.281): kept, so an email stays in its batch while the sorter
-- works through them, and new email goes into the last batch or after it; an email that leaves the list keeps its row,
-- so its batch only shortens. Every row is cleared and the emails numbered again from Batch 01, newest first, only on a
-- write when no sort file has been found for an hour. Written only by libra.unfiled_page.
CREATE TABLE sort_batches (
    capture TEXT PRIMARY KEY,
    batch   INTEGER NOT NULL,
    given   TEXT NOT NULL
);
CREATE INDEX sort_batches_batch ON sort_batches (batch);
""",
    38: """
-- The people on captured emails (release 5.320, the design workspace's docs/mods/email-people-plan.md, decision 1580): which
-- of capture_emails have been read for them, and how (read: from its .msg; sender: only its sender's name was known), and who
-- was on each: from, me (its sender, when the owner sent it), to, cc or bcc, a name and an SMTP address, either blank. Both
-- can be made again from the saved emails.
CREATE TABLE email_reads (
    capture TEXT NOT NULL REFERENCES captures(id),
    pos     INTEGER NOT NULL,
    how     TEXT NOT NULL CHECK (how IN ('read', 'sender')),
    PRIMARY KEY (capture, pos)
);
CREATE TABLE email_people (
    capture TEXT NOT NULL REFERENCES captures(id),
    pos     INTEGER NOT NULL,
    n       INTEGER NOT NULL,
    kind    TEXT NOT NULL,
    name    TEXT NOT NULL DEFAULT '',
    address TEXT NOT NULL DEFAULT '',
    PRIMARY KEY (capture, pos, n)
);
-- The owner's answers about someone suggested for the people list (decision 1577), by address, or by "name:" and the name's
-- key: person is who they are, or NULL for Not a person; line is the key of the line answered, whose names
-- are kept as rows of their own. All three written only by libra.email_people.
CREATE TABLE email_people_answers (
    key    TEXT PRIMARY KEY,
    person TEXT REFERENCES people(id),
    name   TEXT NOT NULL,
    at     TEXT NOT NULL,
    line   TEXT NOT NULL
);
""",
    39: """
-- A wait on a meeting (release 5.345, the design workspace's docs/mods/log-invite-plan.md, decision 1755): meeting is its
-- subject, meeting_at its start, YYYY-MM-DD HH:MM or YYYY-MM-DD for all day, and remind the earlier day picked for its
-- reminder, NULL when that is the meeting's own day, which follow_up holds. All three are NULL for a wait on people. A wait
-- is on people or on a meeting, never both.
ALTER TABLE waits ADD COLUMN meeting TEXT;
ALTER TABLE waits ADD COLUMN meeting_at TEXT;
ALTER TABLE waits ADD COLUMN remind TEXT;
""",
}


class DatabaseError(Exception):
    """docs.db can't be used: it's from a newer Libra, isn't a Libra database, or is damaged."""


#: What Libra says when docs.db can't be read as a database at all (release 5.88).
DAMAGED = "docs.db is damaged; restore it from the backup folder. Its backup-log.md says how."


def db_path(data_root: Path) -> Path:
    """Where docs.db is in a data root."""
    return data_root / DB_FILE


class Connection(sqlite3.Connection):
    """A connection to docs.db that can carry a Model over to the next read (release 5.302, the design workspace's
    ``docs/mods/speed-plan.md``, decision 1483). ``connect`` and ``connect_memory`` open one; a read-only connection is a
    plain ``sqlite3.Connection`` and never carries.

    - ``tracked``: ``track_changes`` made its temp triggers, so every change to the rows a Model carries is logged in
      ``temp.model_changes``.
    - ``model_carry``: what the last Model read outside a transaction left for the next (``model._Carry``), or None."""

    tracked: bool = False
    model_carry: object | None = None


#: The tables whose rows a Model carries over (release 5.302): each logged under itself, keyed by its row's ID. A capture's
#: child tables are logged under ``captures``, keyed by their capture, since a Model reads them into their capture.
CARRIED_TABLES = ("captures", "documents")
CAPTURE_CHILDREN = ("capture_documents", "capture_attachments", "capture_emails")


def _carry_triggers() -> list[str]:
    """The temp triggers ``track_changes`` makes: on ``main``'s tables, logging into ``temp.model_changes``."""
    out: list[str] = []

    def log_rows(name: str, table: str, tbl: str, key: str) -> None:  # Libra's own table and column names, never a value
        insert = f"INSERT INTO model_changes (tbl, key) VALUES ('{tbl}', {{row}}.{key});"  # noqa: S608 - Libra's own names
        moved = f"INSERT INTO model_changes (tbl, key) SELECT '{tbl}', NEW.{key} WHERE NEW.{key} IS NOT OLD.{key};"  # noqa: S608 - as above
        head = "CREATE TEMP TRIGGER IF NOT EXISTS model_carry_{name}_{kind} AFTER {event} ON main.{table} BEGIN "
        out.append(head.format(name=name, kind="i", event="INSERT", table=table) + insert.format(row="NEW") + " END")
        out.append(head.format(name=name, kind="u", event="UPDATE", table=table) + insert.format(row="OLD") + " " + moved + " END")
        out.append(head.format(name=name, kind="d", event="DELETE", table=table) + insert.format(row="OLD") + " END")

    for table in CARRIED_TABLES:
        log_rows(table, table, table, "id")
    for table in CAPTURE_CHILDREN:
        log_rows(table, table, "captures", "capture")
    # The status log: an append (an ID past every other) is found by the next read itself; anything else is a flag to read
    # it whole: an update, a delete, or an insert that isn't an append (an ID below the last, a REPLACE).
    out.append("CREATE TEMP TRIGGER IF NOT EXISTS model_carry_status_log_i AFTER INSERT ON main.status_log "
               "WHEN NEW.id < (SELECT max(id) FROM main.status_log) BEGIN "
               "INSERT INTO model_changes (tbl, key) VALUES ('status_log', NULL); END")
    out.append("CREATE TEMP TRIGGER IF NOT EXISTS model_carry_status_log_u AFTER UPDATE ON main.status_log BEGIN "
               "INSERT INTO model_changes (tbl, key) VALUES ('status_log', NULL); END")
    out.append("CREATE TEMP TRIGGER IF NOT EXISTS model_carry_status_log_d AFTER DELETE ON main.status_log BEGIN "
               "INSERT INTO model_changes (tbl, key) VALUES ('status_log', NULL); END")
    return out


CARRY_TRIGGERS = _carry_triggers()
#: Counts ``track_changes``' triggers still there: a table dropped takes its triggers with it, and the Model reads whole.
CARRY_TRIGGER_COUNT = "SELECT count(*) FROM temp.sqlite_master WHERE type = 'trigger' AND name LIKE 'model\\_carry\\_%' ESCAPE '\\'"
_CHANGES_TABLE = ("CREATE TEMP TABLE IF NOT EXISTS model_changes "
                  "(seq INTEGER PRIMARY KEY AUTOINCREMENT, tbl TEXT NOT NULL, key TEXT)")


def track_changes(conn: sqlite3.Connection) -> None:
    """Log every change to the rows a Model carries over (release 5.302, decision 1483) in a temp table of this connection's
    own, ``temp.model_changes``, through temp triggers: nothing is written to docs.db's file, and no other connection
    sees them. Only a ``Connection`` is tracked; called after any upgrade, outside a transaction. One whose triggers can't
    be made (an old schema's missing table) is left untracked."""
    if not isinstance(conn, Connection):
        return
    conn.model_carry = None
    try:
        conn.execute("PRAGMA temp_store = MEMORY")
        conn.execute(_CHANGES_TABLE)
        for statement in CARRY_TRIGGERS:
            conn.execute(statement)
    except sqlite3.OperationalError as e:
        log.warning("docs.db's changes can't be tracked, so each Model reads it whole: %s", e)
        conn.tracked = False
        return
    conn.tracked = True


def reset_changes(conn: Connection) -> None:
    """Empty ``temp.model_changes`` by making it again (release 5.302): a table dropped and made doesn't move
    ``total_changes``, as a DELETE would, which ``AppContext`` keys its shared Model on. Drops the carry."""
    conn.model_carry = None
    conn.execute("DROP TABLE IF EXISTS temp.model_changes")
    conn.execute(_CHANGES_TABLE)


def connect(fs: SafeFS, data_root: Path) -> sqlite3.Connection:
    """Open docs.db, creating it with the current schema if it doesn't exist yet. An older one is copied to the backup
    folder first (release 5.88), then brought up to date. A damaged one raises ``DatabaseError`` with ``DAMAGED``."""
    path = fs.checked_path(db_path(data_root))
    fs.makedirs(path.parent)
    conn = sqlite3.connect(path, isolation_level=None, timeout=BUSY_TIMEOUT, factory=Connection)
    conn.row_factory = sqlite3.Row
    try:
        conn.execute("PRAGMA foreign_keys = ON")
        version = schema_version(conn)
        if 0 < version < SCHEMA_VERSION:
            _copy_before_upgrade(data_root, version)
        _ensure_schema(conn)
        track_changes(conn)
    except BaseException:
        conn.close()
        raise
    return conn


def connect_read_only(data_root: Path) -> sqlite3.Connection:
    """docs.db opened read-only (SQLite's ``mode=ro``), for what only reads it: a backup's copy, the dump and the
    troubleshooting report. Nothing run on it can change the file; it makes no database and upgrades none, and it waits
    ``BUSY_TIMEOUT`` for a writer, as ``connect`` does. Raises ``sqlite3.OperationalError`` when there's no docs.db."""
    return sqlite3.connect(f"file:{quote(db_path(data_root).as_posix(), safe='/:')}?mode=ro", uri=True, timeout=BUSY_TIMEOUT)


def check_names(names: str | Iterable[str], allowed: Collection[str]) -> None:
    """Refuse, with ValueError, any table or column name that isn't in ``allowed`` (release 5.102). A helper that writes
    names into the SQL it builds calls this first: values always go in as parameters, and only Libra's own names are
    ever written into a statement."""
    bad = [n for n in ((names,) if isinstance(names, str) else names) if n not in allowed]
    if bad:
        raise ValueError(f"Not a table or column Libra builds SQL with: {', '.join(map(repr, bad))}.")


def schema_version(conn: sqlite3.Connection) -> int:
    """docs.db's schema version, or ``DatabaseError`` with ``DAMAGED`` when the file isn't a database SQLite can read.
    A locked or busy database is SQLite's ``OperationalError``, and stays that, since restoring won't help it."""
    try:
        version = conn.execute("PRAGMA user_version").fetchone()[0]
        conn.execute("SELECT count(*) FROM sqlite_master").fetchone()
    except sqlite3.OperationalError:
        raise
    except sqlite3.DatabaseError as e:
        log.error("docs.db can't be read: %s", e)
        raise DatabaseError(DAMAGED) from e
    return version


def _copy_before_upgrade(data_root: Path, version: int) -> None:
    """A copy of docs.db as it is, in the backup folder, before a migration changes it. Never stops the upgrade: with no
    backup folder, or one that can't be used, it says so in the log and Libra goes on (the migration is one
    transaction, so a failed one leaves docs.db as it was)."""
    from libra import backup  # backup imports this module
    from libra.config import Settings, SettingsError

    try:
        settings = Settings.load(data_root)
    except SettingsError as e:
        log.warning("no copy of docs.db before the upgrade from schema %d: settings unreadable (%s)", version, e)
        return
    if not settings.backup_dir:
        log.info("no copy of docs.db before the upgrade from schema %d: no backup folder is set", version)
        return
    try:
        copy = backup.copy_before_upgrade(data_root, settings, version)
    except (backup.BackupError, OSError, sqlite3.Error) as e:
        log.warning("no copy of docs.db before the upgrade from schema %d: %s", version, e)
        return
    log.info("docs.db copied to %s before the upgrade from schema %d", copy, version)


def connect_memory() -> sqlite3.Connection:
    """An empty in-memory database with the schema, for tests."""
    conn = sqlite3.connect(":memory:", isolation_level=None, factory=Connection)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    _ensure_schema(conn)
    track_changes(conn)
    return conn


def statements(script: str) -> Iterator[str]:
    """A script's statements, one at a time, split where SQLite says a statement is complete (release 5.88), so a
    semicolon in a quoted string, a comment or a trigger's body doesn't end one. ``executescript`` isn't used: it
    commits the open transaction first, and a migration must be one transaction with the others."""
    buf = ""
    for piece in script.split(";"):
        buf += piece + ";"
        if sqlite3.complete_statement(buf):
            if _has_sql(buf):
                yield buf
            buf = ""
    if _has_sql(buf.removesuffix(";")):
        yield buf.removesuffix(";")


def _has_sql(text: str) -> bool:
    """True when ``text`` is more than blank lines, comments and a semicolon."""
    lines = [line.split("--", 1)[0] for line in text.splitlines()]
    return bool("".join(lines).replace(";", "").strip())


def _run(conn: sqlite3.Connection, script: str) -> None:
    for statement in statements(script):
        conn.execute(statement)


def _ensure_schema(conn: sqlite3.Connection) -> None:
    """Create the schema in a new database, or bring an older Libra database up to date."""
    version = schema_version(conn)
    if version == SCHEMA_VERSION:
        return
    if version > SCHEMA_VERSION:
        raise DatabaseError(f"docs.db was made by a newer Libra (schema {version}). Update Libra before using it.")
    if version == 0 and conn.execute("SELECT count(*) FROM sqlite_master").fetchone()[0]:
        raise DatabaseError("docs.db holds tables but no Libra schema version, so it isn't a Libra database.")
    with transaction(conn):
        if version == 0:
            _run(conn, SCHEMA)
            version = 1
        for step in range(version + 1, SCHEMA_VERSION + 1):
            _run(conn, MIGRATIONS[step])
        conn.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")


def mark_day_one_projects(conn: sqlite3.Connection) -> int:
    """Mark the tasks day one marks as projects (``DAY_ONE_PROJECTS``), in the caller's transaction. Returns how many
    tasks are projects now."""
    _run(conn, DAY_ONE_PROJECTS)
    return conn.execute("SELECT count(*) FROM tasks WHERE project = 1").fetchone()[0]


def get_state(conn: sqlite3.Connection, key: str) -> str | None:
    """A value the app keeps between runs, such as the day it last did its daily work."""
    row = conn.execute("SELECT value FROM app_state WHERE key = ?", (key,)).fetchone()
    return row["value"] if row else None


def set_state(conn: sqlite3.Connection, key: str, value: str) -> None:
    """Keep a value between runs under ``key``, replacing the one kept there."""
    with transaction(conn):
        conn.execute("INSERT INTO app_state (key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value", (key, value))


@contextlib.contextmanager
def transaction(conn: sqlite3.Connection) -> Iterator[sqlite3.Connection]:
    """Run the block as one transaction: committed if it finishes, rolled back if it raises.

    Nested use joins the outer transaction. A COMMIT that fails (a deferred constraint, a full disk, a database still
    busy after the wait) leaves SQLite's transaction open, so it's rolled back too, and the error raised: otherwise the
    next block would find a transaction open, join it, and commit the failed block's writes with its own (release
    5.236).
    """
    if conn.in_transaction:
        yield conn
        return
    conn.execute("BEGIN IMMEDIATE")
    try:
        yield conn
        conn.execute("COMMIT")
    except BaseException:
        _rollback(conn)
        raise


def _rollback(conn: sqlite3.Connection) -> None:
    """Roll back an open transaction, keeping the error that caused it: SQLite may have rolled it back itself already,
    and a ROLLBACK that fails mustn't hide why."""
    if not conn.in_transaction:
        return
    with contextlib.suppress(sqlite3.Error):
        conn.execute("ROLLBACK")


def format_id(prefix: str, number: int) -> str:
    """An ID of a kind from its number, such as T000020."""
    return f"{prefix}{number:0{ID_FORMATS[prefix]}d}"


def next_id(conn: sqlite3.Connection, prefix: str) -> str:
    """The next unused ID of a kind, such as T000020. IDs are never reused."""
    with transaction(conn):
        conn.execute("INSERT OR IGNORE INTO id_counters (prefix, last) VALUES (?, 0)", (prefix,))
        conn.execute("UPDATE id_counters SET last = last + 1 WHERE prefix = ?", (prefix,))
        number = conn.execute("SELECT last FROM id_counters WHERE prefix = ?", (prefix,)).fetchone()[0]
    return format_id(prefix, number)


def note_used_id(conn: sqlite3.Connection, item_id: str) -> None:
    """Record that an ID is taken, so next_id never hands it out. Used when importing records with their IDs."""
    prefix, number = item_id[0], int(item_id[1:])
    with transaction(conn):
        conn.execute("INSERT OR IGNORE INTO id_counters (prefix, last) VALUES (?, 0)", (prefix,))
        conn.execute("UPDATE id_counters SET last = max(last, ?) WHERE prefix = ?", (number, prefix))
