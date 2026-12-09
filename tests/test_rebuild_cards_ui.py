"""Settings' Rebuild writes every file's card (release 5.254, the amendment to decision 1187's timings in the design
workspace's ``docs/mods/agent-map-plan.md``): the daily work writes only the cards that aren't there, so Rebuild is how a
changed card is put right without saving its task. ``test_file_cards.py`` has the rest, without Qt. Made up."""
from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from datetime import datetime  # noqa: E402

from docrepo import file_cards  # noqa: E402
from docrepo.config import Settings  # noqa: E402
from docrepo.model import Model  # noqa: E402
from docrepo.pages import write_pages  # noqa: E402
from docrepo.ui.context import AppContext  # noqa: E402
from docrepo.ui.settings_view import rebuild_everything  # noqa: E402

AT = datetime(2026, 10, 9, 9, 0)


def test_rebuild_everything_writes_every_card(sample_root):
    conn, root, fs = sample_root
    write_pages(Model(conn), root, fs, AT.date(), AT)  # the daily work: the cards not there yet
    doc = next(d for d in Model(conn).documents if root.joinpath(*file_cards.card_parts(d)).exists())
    conn.execute("UPDATE documents SET description = 'Words changed since.' WHERE id = ?", (doc,))
    write_pages(Model(conn), root, fs, AT.date(), AT)
    card = root.joinpath(*file_cards.card_parts(doc))
    assert "Words changed since." not in card.read_text(encoding="utf-8")
    message = rebuild_everything(AppContext(conn, root, fs, Settings(me="P001"), now=lambda: AT))
    assert message.startswith("Rebuilt the capacity calendar (")
    assert "| Description | Words changed since. |" in card.read_text(encoding="utf-8")
