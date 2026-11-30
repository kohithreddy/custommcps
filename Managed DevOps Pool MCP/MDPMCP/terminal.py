"""Encoding-safe terminal status and service selection presentation."""

import os
import sys
from typing import Literal, TextIO

Style = Literal["tenant", "subscription", "storage", "info", "success", "warning", "error"]
COLORS: dict[Style, str] = {
    "tenant": "96", "subscription": "93", "storage": "95",
    "info": "94", "success": "92", "warning": "93", "error": "91",
}
SYMBOLS: dict[Style, str] = {
    "tenant": "\U0001f3e2", "subscription": "\U0001f4cb", "storage": "\U0001f5c4",
    "info": "\u2139", "success": "\u2714", "warning": "\u26a0", "error": "\u2716",
}


def _enable_windows_color(stream: TextIO) -> bool:
    import ctypes
    import msvcrt
    from ctypes import wintypes

    handle = wintypes.HANDLE(msvcrt.get_osfhandle(stream.fileno()))
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.GetConsoleMode.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]
    kernel.GetConsoleMode.restype = wintypes.BOOL
    kernel.SetConsoleMode.argtypes = [wintypes.HANDLE, wintypes.DWORD]
    kernel.SetConsoleMode.restype = wintypes.BOOL
    mode = wintypes.DWORD()
    return bool(kernel.GetConsoleMode(handle, ctypes.byref(mode)) and kernel.SetConsoleMode(handle, mode.value | 4))


def supports_color(stream: TextIO) -> bool:
    if not stream.isatty() or "NO_COLOR" in os.environ or os.environ.get("TERM") == "dumb":
        return False
    return _enable_windows_color(stream) if os.name == "nt" else True


def emit(message: str, style: Style = "info", *, stream: TextIO | None = None) -> None:
    stream = stream if stream is not None else sys.stdout
    symbol = SYMBOLS[style]
    encoding = stream.encoding or "utf-8"
    try:
        symbol.encode(encoding)
    except UnicodeEncodeError:
        symbol = f"[{style.upper()}]"
    if not stream.isatty():
        symbol = f"[{style.upper()}]"
    text = f"{symbol} {message}"
    if supports_color(stream):
        text = f"\033[{COLORS[style]}m{text}\033[0m"
    print(text.encode(encoding, errors="backslashreplace").decode(encoding), file=stream, flush=True)
