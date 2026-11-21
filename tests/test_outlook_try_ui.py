"""Release 5.198, decision 879: ``python -m docrepo outlook-try`` runs only on Windows' own desktop. Offscreen, as every
test runs, it opens nothing, asks Outlook nothing and says why."""
from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication  # noqa: E402

from docrepo import cli, outlook  # noqa: E402


def test_offscreen_the_try_out_opens_nothing(monkeypatch, capsys):
    QApplication.instance() or QApplication([])
    asked: list = []
    monkeypatch.setattr(outlook, "try_out", lambda *a, **k: asked.append(a) or "")
    monkeypatch.setattr(outlook, "connect", lambda *a, **k: asked.append("connect"))
    assert cli.main(["outlook-try"]) == 1
    assert asked == [] and "Windows" in capsys.readouterr().err
