"""The old name in what was stored before release 5.346, when Libra was called DocRepo (decisions 1758 to 1761).

The JSON files Libra and the agents write name their format, as the record's front matter does. Libra writes ``libra-…``, and
``current`` reads one written ``docrepo-…`` as the same format, so a data root carries on: a module compares what it read,
made current, with its own ``FORMAT``. Nothing is rewritten. A sentence of Libra's own that it looks for in a file it wrote
is looked for under both names too, by ``FORMER``.

What docs.db stores by the old name stays as it is, in the module that stores it: ``quick.CREATOR`` and ``sent_watch.BY_APP``.
"""
from __future__ import annotations

from collections.abc import Mapping
from typing import Any

#: What Libra was called until release 5.346, for its own sentences in files written before it.
FORMER = "DocRepo"
#: How a format's name starts, and how it did until release 5.346.
PREFIX, FORMER_PREFIX = "libra-", "docrepo-"


def current(value: Any) -> Any:
    """A format's name as Libra writes it now: one written before the rename under its new name, anything else as it is."""
    return PREFIX + value.removeprefix(FORMER_PREFIX) if isinstance(value, str) and value.startswith(FORMER_PREFIX) else value


def format_of(data: Mapping[str, Any]) -> Any:
    """The format a JSON file or a kept value says it's in, as ``current`` has it; None when it says none."""
    return current(data.get("format"))
