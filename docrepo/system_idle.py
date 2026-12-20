"""How long the whole computer has had no key or mouse input, from Windows (release 5.304, decision 1486).

``GetLastInputInfo`` gives the tick when the last input anywhere happened and ``GetTickCount`` the tick now. Both are
reads: no Windows setting is changed and nothing is started. Not on Windows, or when either call fails, there's no answer
(``None``) and DocRepo's own measure (``app.IdleWatch``) stands alone. Only ``ctypes`` through ``user32`` and ``kernel32``,
as ``foreground.py`` and ``appbar.py`` call Windows.
"""
from __future__ import annotations

import ctypes
import os
from ctypes import wintypes

TICK_WRAP = 2**32  # GetTickCount's 32 bits wrap after about 49.7 days


class _LastInput(ctypes.Structure):
    _fields_ = [("cbSize", wintypes.UINT), ("dwTime", wintypes.DWORD)]


def elapsed_seconds(now_tick: int, last_tick: int) -> float:
    """Seconds from ``last_tick`` to ``now_tick``, both 32-bit tick counts in milliseconds, so a count that has wrapped
    round still gives the short gap."""
    return ((now_tick - last_tick) % TICK_WRAP) / 1000


def seconds() -> float | None:
    """Seconds since the last key or mouse input anywhere on this computer, or None when Windows can't say."""
    if os.name != "nt":
        return None
    try:
        user32 = ctypes.WinDLL("user32", use_last_error=True)  # type: ignore[attr-defined]
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)  # type: ignore[attr-defined]
        kernel32.GetTickCount.restype = wintypes.DWORD
        info = _LastInput()
        info.cbSize = ctypes.sizeof(_LastInput)
        if not user32.GetLastInputInfo(ctypes.byref(info)):
            return None
        return elapsed_seconds(int(kernel32.GetTickCount()), int(info.dwTime))
    except (OSError, AttributeError, ValueError):
        return None
