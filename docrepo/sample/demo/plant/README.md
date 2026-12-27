# The demo plant

Everything in this folder is made up: the plant, its people, equipment tags, grades, companies, numbers, emails and
meetings. No real plant, person or product is in it, and every address is at example.com. `load-demo` fills a new, empty
data root with it, for showing DocRepo (`DEMO.md`, at the repo's top, is the walk-through).

| Path | What it is |
|---|---|
| `set.json` | People, the tag list, a glossary, the tasks, and what's on Today and under Now. |
| `events.json` | What happened over the last six weeks, in order: notes, updates, files, emails, agenda items and meetings. |
| `files/shared` | Stands in for a shared drive: files the demo links to where they lie. |
| `files/saved` | Files the demo saves on its tasks, and the emails' attachments. |
| `files/downloads` | Loose files for whoever is showing DocRepo to drag onto the capture window. |
| `meetings/<name>` | A meeting's `transcript.vtt`, its `notes.md`, the agents' `answers`, and `settle.json`, the choices made on them. |

Dates are days from the day the set is loaded: `-12` is twelve days before, `5` is in five days. A past day that lands on
a weekend moves to the Friday before, a coming one to the Monday after. `{+7}` in a text becomes that day's date.

The Word and Excel files are made by `tests/make_demo_files.py`. Another folder beside this one is another set.
