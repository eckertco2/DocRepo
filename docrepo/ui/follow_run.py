"""The sweep, run by the app (release 5.274, decisions 1348 and 1349; the rule and its records are ``docrepo.follow``).

The minute's tick (``CaptureApp.tick_follow``, after the sort's) and once at start ask ``FollowRun.tick``: it does
nothing while a sweep runs, while the browse window shows Settings (whose drawing would undo what's being changed there,
as the intake's drawing avoids), until nothing has been typed or clicked in DocRepo for 10 seconds (the intake's measure,
decision 1229), or when ``follow.stamp`` is as it was at the last sweep. Then ``follow.followers`` is worked out once,
and each is filed in a step of its own through ``later`` (``QTimer.singleShot(0, …)``), as a sort's at-once steps are,
so the windows keep answering. A step refused (the capture filed or discarded meanwhile, its task discarded or closed
meanwhile) is skipped and not counted. Once a key or a click in DocRepo ends the idle time, the sweep stops after the step
it's in, and the next minute's tick takes up the rest when DocRepo is idle again. With Settings' "Mark filed emails in
Outlook" on, each filed capture's emails get its task's name as a category, as a filing in the browse tool does
(``outlook.mark_filed``), only while Outlook's window is open, never starting it.

When the steps are done and any was filed, the browse window is drawn again (or marked to be, as a sort's filings are),
and while it shows, the toast says what the sweep did, with **Undo** (``follow.undo_sweep``). Hidden, nothing pops up:
each capture's page says how it was filed.
"""
from __future__ import annotations

import logging
from collections.abc import Callable
from typing import TYPE_CHECKING

from docrepo import edits, follow, intake, outlook
from docrepo.dates import stamp

if TYPE_CHECKING:
    from docrepo.model import Model
    from docrepo.ui.browse_window import BrowseWindow

log = logging.getLogger(__name__)


def redraw(browse: BrowseWindow) -> None:
    """What a sweep or its Undo did, shown: the browse window drawn again when it's showing (not over Settings), else
    marked to be, and its work windows."""
    if browse.isVisible() and browse.view != "settings":
        browse.refresh()
    else:
        browse.dirty = True
        browse.redraw_work()


class FollowRun:
    """The app's sweeps. ``later`` runs a step after the events waiting; ``idle_for`` gives the seconds since the last key
    or mouse press in DocRepo (``IdleWatch.idle_for``)."""

    def __init__(self, browse: BrowseWindow, later: Callable[[Callable[[], None]], None], idle_for: Callable[[], float]) -> None:
        self.browse = browse
        self.later = later
        self.idle_for = idle_for
        #: ``follow.stamp`` as the last sweep found it; None before the first.
        self.last: tuple | None = None
        self.running = False

    def tick(self) -> bool:
        """Start a sweep when one is due (decision 1348). True when one started with something to file."""
        if self.running or self.idle_for() < intake.IDLE_SECONDS:
            return False
        browse = self.browse
        if browse.isVisible() and browse.view == "settings":
            return False
        ctx = browse.ctx
        now = follow.stamp(ctx.conn)
        if now == self.last:
            return False
        self.last = now
        found = follow.followers(ctx.model(), ctx.conn)
        if not found:
            return False
        self.run(found)
        return True

    def run(self, found: list[follow.Follow]) -> None:
        """File each, a step at a time, then ``finished``. Every row of the sweep has its time, for its Undo."""
        ctx = self.browse.ctx
        at = ctx.now()
        todo, done = list(found), []
        self.running = True
        log.info("follow sweep: %d unfiled emails follow their conversations", len(todo))

        def step() -> None:
            # Done, or the owner is back at work (a key or a click in DocRepo): it stops there, and the next minute's tick
            # takes up the rest once DocRepo is idle again, as the intake's slices wait (the builder's call).
            if not todo or self.idle_for() < intake.IDLE_SECONDS:
                if todo:
                    log.info("follow sweep: stopped with %d to go, DocRepo in use", len(todo))
                    self.last = None  # the next tick sweeps again, even with nothing filed yet
                self.finished(done, stamp(at))
                return
            f = todo.pop(0)
            try:
                out = follow.file_one(ctx.conn, ctx.data_root, ctx.fs, f, at)
            except edits.EditError as e:  # filed, discarded or changed meanwhile: skipped, not counted
                log.info("follow sweep: %s skipped (%s)", f.capture, type(e).__name__)
            except Exception:  # noqa: BLE001 - a step that fails leaves its email unfiled; it never stops the app
                log.exception("a follow step failed")
            else:
                done.append(f)
                self.mark([f], out.model)
            self.later(step)

        self.later(step)

    def mark(self, filed: list[follow.Follow], model: Model | None = None) -> None:
        """The filed captures' emails marked in Outlook with their task's name, as a filing in the browse tool marks them,
        with the setting on and Outlook's window open; never starting it. ``model`` is the one the filing read after its
        writes, when it has one, so a step builds none of its own. Problems are only logged."""
        ctx = self.browse.ctx
        try:  # all of it, so a step can't fail here and leave the sweep running for good
            if not ctx.settings.outlook_categories or not outlook.outlook_window_open():
                return
            m = model if model is not None else ctx.model()
            marked, troubles = outlook.mark_filed(follow.emails_to_mark(ctx.conn, m, filed), m, ctx.settings.outlook_category_colour)
        except Exception as e:  # noqa: BLE001 - the email simply stays unmarked
            log.warning("follow sweep: marking in Outlook failed: %s", type(e).__name__)
            return
        if troubles:
            log.info("follow sweep: %d marked in Outlook, %d problems", marked, len(troubles))

    def finished(self, done: list[follow.Follow], sweep_at: str) -> None:
        """The steps done (decision 1349): drawn again, and the toast with Undo while the browse window shows."""
        self.running = False
        if not done:
            return
        browse = self.browse
        redraw(browse)
        if browse.isVisible():
            browse.say_undo(follow.toast_words(len(done), sum(f.closed for f in done)), lambda: self.undo(sweep_at))

    def undo(self, sweep_at: str) -> None:
        """The toast's Undo: the sweep's filings still standing un-filed, said, and drawn again."""
        ctx = self.browse.ctx
        try:
            out = follow.undo_sweep(ctx.conn, ctx.data_root, ctx.fs, sweep_at, ctx.now())
        except Exception as e:  # noqa: BLE001 - said, never stopping the app
            log.exception("a follow sweep's undo failed")
            self.browse.say(f"The sweep couldn't be undone ({type(e).__name__}).", error=True)
            return
        redraw(self.browse)
        self.browse.say(" ".join(x for x in (out.message, *out.problems) if x), error=bool(out.problems))
