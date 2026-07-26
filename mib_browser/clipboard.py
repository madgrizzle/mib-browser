"""Copy text to the real system clipboard (not just OSC 52).

Textual's ``App.copy_to_clipboard`` only emits an OSC 52 escape sequence.
Many Linux terminals (and remote sessions) ignore that, so paste into other
apps fails. This module tries platform tools and stdlib Tk, then reports
whether a system clipboard write succeeded.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from typing import Callable, List, Optional, Tuple


def copy_text(text: str) -> Tuple[bool, str]:
    """Write *text* to the system clipboard.

    Returns:
        ``(True, method)`` on success, or ``(False, detail)`` on failure.
    """
    if text is None:
        return False, "no text"

    errors: List[str] = []

    for name, fn in _backends():
        try:
            if fn(text):
                return True, name
        except Exception as exc:  # noqa: BLE001 — try next backend
            errors.append(f"{name}: {exc}")

    detail = "; ".join(errors) if errors else "no clipboard backend available"
    return False, detail


def _backends() -> List[Tuple[str, Callable[[str], bool]]]:
    """Ordered list of (name, copier) backends to try."""
    backends: List[Tuple[str, Callable[[str], bool]]] = []

    # Wayland first when applicable
    if os.environ.get("WAYLAND_DISPLAY") and shutil.which("wl-copy"):
        backends.append(("wl-copy", _copy_wl_copy))

    # X11 tools
    if shutil.which("xclip"):
        backends.append(("xclip", _copy_xclip))
    if shutil.which("xsel"):
        backends.append(("xsel", _copy_xsel))

    # macOS
    if sys.platform == "darwin" and shutil.which("pbcopy"):
        backends.append(("pbcopy", _copy_pbcopy))

    # Windows
    if sys.platform == "win32":
        backends.append(("clip", _copy_clip))
        if shutil.which("powershell"):
            backends.append(("powershell", _copy_powershell))

    # Stdlib Tk — works on many desktop Python installs without extra packages
    backends.append(("tkinter", _copy_tkinter))

    # wl-copy even without WAYLAND_DISPLAY set (some sessions still work)
    if shutil.which("wl-copy") and not any(n == "wl-copy" for n, _ in backends):
        backends.append(("wl-copy", _copy_wl_copy))

    return backends


def _run(
    cmd: List[str],
    text: str,
    *,
    env: Optional[dict] = None,
    shell: bool = False,
) -> bool:
    completed = subprocess.run(
        cmd if not shell else cmd[0],
        input=text.encode("utf-8"),
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
        check=False,
        shell=shell,
        env=env,
        timeout=5,
    )
    return completed.returncode == 0


def _copy_xclip(text: str) -> bool:
    # Primary is middle-click paste; clipboard is Ctrl+V.
    ok_clip = _run(
        ["xclip", "-selection", "clipboard"],
        text,
    )
    # Also set PRIMARY so middle-click works in X11 terminals.
    _run(["xclip", "-selection", "primary"], text)
    return ok_clip


def _copy_xsel(text: str) -> bool:
    ok_clip = _run(["xsel", "--clipboard", "--input"], text)
    _run(["xsel", "--primary", "--input"], text)
    return ok_clip


def _copy_wl_copy(text: str) -> bool:
    return _run(["wl-copy", "--"], text)


def _copy_pbcopy(text: str) -> bool:
    return _run(["pbcopy"], text)


def _copy_clip(text: str) -> bool:
    # Windows `clip` expects the console encoding; UTF-16LE is safer via PowerShell.
    return _run(["clip"], text)


def _copy_powershell(text: str) -> bool:
    # Set-Clipboard handles Unicode properly on Windows.
    completed = subprocess.run(
        [
            "powershell",
            "-NoProfile",
            "-Command",
            "Set-Clipboard -Value ([Console]::In.ReadToEnd())",
        ],
        input=text.encode("utf-8"),
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
        check=False,
        timeout=5,
    )
    return completed.returncode == 0


# Keep a hidden Tk root alive so X11 does not drop clipboard ownership
# when a short-lived Tk() is destroyed (common Linux/X11 issue).
_tk_root = None


def _copy_tkinter(text: str) -> bool:
    """Use Tk's clipboard bridge to the windowing system."""
    import tkinter as tk

    global _tk_root

    if _tk_root is None:
        root = tk.Tk()
        root.withdraw()
        # Withdraw completely; do not show a window.
        try:
            root.overrideredirect(True)
        except Exception:
            pass
        _tk_root = root
    else:
        root = _tk_root

    try:
        root.clipboard_clear()
        root.clipboard_append(text)
        # Claim CLIPBOARD selection and flush events to the display server.
        root.update_idletasks()
        root.update()
        try:
            got = root.clipboard_get()
            if got.strip() != text.strip() and text not in got:
                return False
        except tk.TclError:
            # Some environments cannot read back; still treat write as success.
            pass
        return True
    except Exception:
        # Recreate root once on failure (e.g. after a display reset).
        try:
            if _tk_root is not None:
                _tk_root.destroy()
        except Exception:
            pass
        _tk_root = None
        raise
