"""What differs between macOS, Windows and Linux. Standard library only.

The other modules ask this one instead of testing sys.platform themselves, so
every platform rule lives here. Nothing in this module moves a file.
"""
from __future__ import annotations

import os
import stat
import sys
from pathlib import Path

IS_WINDOWS = sys.platform == "win32"
IS_MAC = sys.platform == "darwin"
KEY = "windows" if IS_WINDOWS else "mac" if IS_MAC else "linux"
OS_NAME = {"windows": "Windows", "mac": "macOS", "linux": "Linux"}[KEY]
FILE_MANAGER = {"windows": "Explorer", "mac": "Finder", "linux": "the file manager"}[KEY]
CLOUD = {"windows": "OneDrive", "mac": "iCloud", "linux": "the cloud"}[KEY]
NOT_DOWNLOADED = "in %s, not downloaded" % CLOUD
SCHEDULES_NOTE = None if IS_MAC else "Schedules are only available on macOS for now."

# The folders people name without a path. Windows may keep them somewhere else
# (OneDrive's "Known Folder Move" puts Desktop under ~/OneDrive), so known_folder asks.
KNOWN_FOLDERS = ("Desktop", "Downloads", "Documents", "Pictures", "Music", "Videos", "Movies")
_WIN_REG_NAMES = {"Desktop": "Desktop", "Downloads": "{374DE290-123F-4565-9164-39C4925E467B}",
                  "Documents": "Personal", "Pictures": "My Pictures", "Music": "My Music",
                  "Videos": "My Video"}
_WIN_REG_KEY = r"Software\Microsoft\Windows\CurrentVersion\Explorer\User Shell Folders"

# Windows file attributes. The stat module has the common ones; the cloud ones are newer.
_ATTR_HIDDEN = getattr(stat, "FILE_ATTRIBUTE_HIDDEN", 0x2)
_ATTR_OFFLINE = getattr(stat, "FILE_ATTRIBUTE_OFFLINE", 0x1000)
_ATTR_RECALL_ON_OPEN = 0x40000
_ATTR_RECALL_ON_DATA_ACCESS = 0x400000
PLACEHOLDER_ATTRS = _ATTR_OFFLINE | _ATTR_RECALL_ON_OPEN | _ATTR_RECALL_ON_DATA_ACCESS
# macOS: an iCloud file whose contents are not on this disk. Opening it would fetch it.
SF_DATALESS = 0x40000000
# Files the operating system scatters about and normally keeps hidden.
HIDDEN_NAMES = {"desktop.ini", "thumbs.db", "icon\r"}


def hidden_name(name: str) -> bool:
    """Hidden by its name alone: a dot-file, or one of the OS's own housekeeping files."""
    return name.startswith(".") or name.lower() in HIDDEN_NAMES


def hidden_flag(st) -> bool:
    """Hidden by the file's own flag: Finder's hidden flag, or Explorer's hidden attribute.

    The system attribute alone does not count: Explorer shows such items, and OneDrive roots
    and folders with a customised view can carry it, so it must never refuse a Desktop."""
    if IS_WINDOWS:
        return bool(getattr(st, "st_file_attributes", 0) & _ATTR_HIDDEN)
    return bool(getattr(st, "st_flags", 0) & getattr(stat, "UF_HIDDEN", 0))


def is_placeholder(st) -> bool:
    """A cloud file whose contents are not on disk: iCloud on a Mac, OneDrive Files On-Demand
    on Windows. Reading it would download it, so such a file is judged by its name alone."""
    if IS_WINDOWS:
        return bool(getattr(st, "st_file_attributes", 0) & PLACEHOLDER_ATTRS)
    return bool(getattr(st, "st_flags", 0) & SF_DATALESS)


def system_dirs() -> list:
    """Folders that are never tidied, whatever is in them."""
    if IS_WINDOWS:
        env = os.environ
        drive = env.get("SystemDrive") or "C:"
        found = [env.get("SystemRoot"), env.get("ProgramFiles"), env.get("ProgramFiles(x86)"),
                 env.get("ProgramW6432"), env.get("ProgramData"),
                 drive + r"\Windows", drive + r"\Program Files", drive + r"\Program Files (x86)",
                 drive + r"\ProgramData", drive + r"\Users\Default"]
        return [d for d in dict.fromkeys(found) if d]
    return ["/System", "/Library", "/Applications", "/usr", "/bin", "/sbin", "/opt",
            "/etc", "/private/etc"]


def known_folder(name: str):
    """Where this user's Desktop, Downloads (and so on) really is, or None for other names."""
    match = next((k for k in KNOWN_FOLDERS if k.lower() == str(name).lower()), None)
    if match is None:
        return None
    if IS_WINDOWS:
        p = _windows_known_folder(match)
        if p is not None:
            return p
    return Path.home() / match


def _windows_known_folder(name: str):
    reg_name = _WIN_REG_NAMES.get(name)
    if not reg_name:
        return None
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, _WIN_REG_KEY) as key:
            raw, _kind = winreg.QueryValueEx(key, reg_name)
        p = Path(os.path.expandvars(str(raw)))
        return p if p.is_dir() else None
    except (ImportError, OSError, ValueError):
        return None


def web_path(path) -> str:
    """A path as the web page shows it: forward slashes everywhere. On Windows a backslash
    can only be a separator; elsewhere it is an ordinary character and is left alone."""
    s = str(path)
    return s.replace("\\", "/") if IS_WINDOWS else s


def python_command() -> str:
    """How to call Python in the shell this user has."""
    return "python" if IS_WINDOWS else "python3"
