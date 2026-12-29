"""What you use… (release 5.322, the design workspace's ``docs/mods/email-notes-2026-12-28-plan.md``, decision 1589): which
features are used over the last 7, 30 and 90 days, the most used first, and how each was reached; the time each kind of
window was in front; and what wasn't used at all. From the browse window's palette, and Settings.

**Copy as Markdown** copies a summary to plan from. Like the page, it holds only the names in ``usage_names`` and numbers.
What it says is ``docrepo/usage.py``'s; the report window's look is its look (``ui/progress_report.py``)."""
from __future__ import annotations

from typing import TYPE_CHECKING

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QDialog, QFrame, QHBoxLayout, QLabel, QPushButton, QTextBrowser, QVBoxLayout, QWidget

from docrepo import usage, usage_names
from docrepo.markup import esc
from docrepo.ui import clip, tokens, usage_watch
from docrepo.ui.front import bring_to_front
from docrepo.ui.style import style_sheet

if TYPE_CHECKING:
    from docrepo.ui.browse_window import BrowseWindow
    from docrepo.ui.context import AppContext

NAME = "What you use…"
TITLE = "What you use"
OFF = "Counting is off, in Settings. This is what was counted before."


def page_css() -> str:
    """The page's look, on the type scale and in the theme's colours. Read when it's drawn."""
    s = tokens.SPACE
    return (f"h3 {{ font-size: {tokens.VIEW_TITLE}pt; font-weight: 600; margin-top: {s['xl']}px; margin-bottom: {s['s']}px; }}"
            f"th {{ color: {tokens.colour('text2')}; font-size: {tokens.LABEL}pt; font-weight: 600; }}"
            f"td.quiet, p.quiet {{ color: {tokens.colour('text2')}; }}"
            f"p {{ margin-top: {s['xs']}px; margin-bottom: {s['s']}px; }}")


def _table(first: str, rows: list[tuple[str, list[str], str]], last: str = "") -> str:
    """A table: a name, a number for each span, and a last column of words when ``last`` heads one."""
    pad = tokens.SPACE["s"]
    spans = "".join(f"<th align='right'>{n} days</th>" for n in usage.FEATURE_SPANS)
    head = f"<tr><th align='left'>{first}</th>{spans}{f'<th align=left>{last}</th>' if last else ''}</tr>"
    body = "".join(f"<tr><td>{esc(name)}</td>{''.join(f'<td align=right>{n}</td>' for n in numbers)}"
                   f"{f'<td class=quiet>{esc(words)}</td>' if last else ''}</tr>" for name, numbers, words in rows)
    return f"<table width='100%' border='0' cellspacing='0' cellpadding='{pad}'>{head}{body}</table>"


def page_html(u: usage.Used, on: bool = True) -> str:
    """The page, from the lists' names and numbers alone."""
    out = [f"<p class='quiet'>{esc(words)}</p>" for words in (*((OFF,) if not on else ()), usage.since_words(u), usage.unread_words(u)) if words]
    if u.features:
        out.append("<h3>Features, the most used first</h3>")
        out.append(_table("Feature", [(usage_names.FEATURES[f], [f"{n:,}" for n in counts], usage.how_words(u.hows[f]))
                                      for f, counts in u.features], "Reached by"))
    if u.windows:
        out.append("<h3>Time in front, by window</h3>")
        out.append(_table("Window", [(usage_names.WINDOWS[w], [usage.minutes_words(m) for m in minutes], "") for w, minutes in u.windows]))
    if u.since is not None:
        out.append(f"<h3>Not used in the last {usage.FEATURE_SPANS[-1]} days</h3>")
        out += [f"<p><b>{esc(flow)}:</b> {esc(', '.join(usage_names.FEATURES[f] for f in missing))}</p>" for flow, missing in u.never.items()]
        if not u.never:
            out.append("<p>Everything was used.</p>")
    return "".join(out)


class UsageWindow(QDialog):
    """What you use: what's counted, with Copy as Markdown and Close."""

    def __init__(self, ctx: AppContext, parent: QWidget | None = None) -> None:
        super().__init__(parent, Qt.WindowType.Window | Qt.WindowType.WindowCloseButtonHint)
        self.ctx = ctx
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.setObjectName("progressReport")  # the report window's look, the same in both themes
        self.setWindowTitle(TITLE)
        self.setStyleSheet(style_sheet())
        self.resize(tokens.SIZE["report_width"], tokens.SIZE["report_height"])
        self.setMinimumWidth(tokens.SIZE["report_min_width"])
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        lay.addWidget(self._build_head())
        self.view = QTextBrowser(objectName="reportView")
        self.view.setOpenLinks(False)
        self.view.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)  # its tables fit the width, their words wrapped
        self.view.document().setDefaultStyleSheet(page_css())
        self.view.setAccessibleName(TITLE)
        lay.addWidget(self.view, 1)
        lay.addWidget(self._build_foot())
        self.load()
        self.copy_button.setFocus()

    def _build_head(self) -> QWidget:
        head = QFrame(objectName="reportHead")
        v = QVBoxLayout(head)
        s = tokens.SPACE
        v.setContentsMargins(s["xxl"], s["xl"], s["xxl"], s["l"])
        v.setSpacing(s["s"])
        v.addWidget(QLabel(TITLE, objectName="reportTitle"))
        keeps = QLabel(usage.KEEPS, objectName="reportSaid")
        keeps.setWordWrap(True)
        v.addWidget(keeps)
        return head

    def _build_foot(self) -> QWidget:
        foot = QFrame(objectName="reportFoot")
        row = QHBoxLayout(foot)
        s = tokens.SPACE
        row.setContentsMargins(s["xxl"], s["l"], s["xxl"], s["l"])
        row.setSpacing(s["m"])
        self.said = QLabel(objectName="reportSaid")
        self.said.setWordWrap(True)
        row.addWidget(self.said, 1)
        close = QPushButton("Close")
        close.setAutoDefault(False)
        close.clicked.connect(self.close)
        row.addWidget(close)
        self.copy_button = QPushButton("Copy as Markdown", objectName="primary")
        self.copy_button.setToolTip("Copy what's here as Markdown, to plan from: only these names and numbers")
        self.copy_button.setDefault(True)
        self.copy_button.clicked.connect(self.copy)
        row.addWidget(self.copy_button)
        return foot

    def load(self) -> None:
        """What's counted, read again, what's still in memory written first."""
        usage_watch.flush()
        self.used = usage.used(self.ctx.data_root, self.ctx.now().date())
        self.view.setHtml(page_html(self.used, self.ctx.settings.count_usage))
        self.said.setText("")

    def copy(self) -> None:
        clip.put(page_html(self.used), usage.features_markdown(self.used))
        self.said.setText("Copied as Markdown.")


def run_for(ctx: AppContext, parent: QWidget | None = None) -> UsageWindow:
    window = UsageWindow(ctx, parent)
    bring_to_front(window)
    return window


def run(browse: BrowseWindow) -> UsageWindow:
    """What you use…, from the browse window's palette."""
    return run_for(browse.ctx, browse)
