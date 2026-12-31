"""Rules for which paths the assistant may read, change or open.

These checks run in code, after the model has chosen its arguments, so a
confused or manipulated model cannot talk its way around them.
"""

from __future__ import annotations

import os
import re
import sys
from pathlib import Path

from ..config import data_dir

FOLDER_WORDS = {
    "desktop": "Desktop",
    "documents": "Documents",
    "my documents": "Documents",
    "downloads": "Downloads",
    "pictures": "Pictures",
    "photos": "Pictures",
    "images": "Pictures",
    "music": "Music",
    "videos": "Videos",
    "home": "",
}

# Opening one of these runs code, so it always needs the user's approval.
EXECUTABLE_SUFFIXES = {
    ".exe", ".bat", ".cmd", ".com", ".ps1", ".psm1", ".vbs", ".vbe", ".js", ".jse", ".wsf", ".wsh", ".hta",
    ".msi", ".msp", ".scr", ".pif", ".cpl", ".reg", ".jar", ".lnk", ".url", ".appref-ms", ".application",
    ".msix", ".appx", ".sh", ".desktop", ".py", ".pyw", ".inf", ".chm", ".iso", ".img", ".settingcontent-ms",
}

_SECRET_NAMES = re.compile(
    r"(^\.env(\..+)?$)|(^id_(rsa|dsa|ecdsa|ed25519)$)|(\.(pem|key|pfx|p12|kdbx|ppk|jks|keystore)$)"
    r"|(^(credentials|\.netrc|\.pgpass|\.git-credentials|\.npmrc|\.pypirc)$)"
    r"|(^(login data|cookies|web data|key4\.db|logins\.json)$)",
    re.IGNORECASE,
)
_SECRET_DIRS = {".ssh", ".gnupg", ".aws", ".azure", ".kube", ".docker"}


class PathDenied(ValueError):
    """The request breaks a path rule. The message is safe to read aloud."""


def known_folder(name: str) -> Path:
    """Desktop, Documents and so on, following OneDrive redirection on Windows."""
    if not name:
        return Path.home()
    if sys.platform == "win32":
        try:
            from win32com.shell import shell, shellcon

            guid = getattr(shellcon, f"FOLDERID_{name}")
            return Path(shell.SHGetKnownFolderPath(guid, 0, None))
        except Exception:  # Fall back to the default location.
            pass
    return Path.home() / name


def user_folders() -> list[Path]:
    names = ("Desktop", "Documents", "Downloads", "Pictures", "Music", "Videos")
    return [folder for folder in map(known_folder, names) if folder.is_dir()]


def resolve(raw: str) -> Path:
    """Turn "desktop/Reports" or an absolute path into a real absolute path."""
    text = raw.strip().strip('"').strip("'")
    if not text or "\x00" in text:
        raise PathDenied("I need a file or folder path.")
    if text.startswith(("\\\\", "//")):
        raise PathDenied("I don't work with network paths.")
    text = os.path.expandvars(os.path.expanduser(text))
    path = Path(text)
    if not path.is_absolute():
        first, *rest = re.split(r"[\\/]", text)
        key = re.sub(r"^my ", "", first.strip().lower())
        if key in FOLDER_WORDS:
            path = known_folder(FOLDER_WORDS[key]).joinpath(*rest)
        else:
            path = known_folder("Desktop") / text
    resolved = Path(os.path.realpath(path))
    if sys.platform == "win32":
        if ":" in str(resolved)[2:]:
            raise PathDenied("That path isn't valid.")
        if str(resolved).startswith("\\\\"):
            raise PathDenied("I don't work with network paths.")
    return resolved


def safe_name(name: str) -> str:
    name = name.strip()
    if not name or name in {".", ".."} or re.search(r'[\\/:*?"<>|\x00-\x1f]', name) or len(name) > 200:
        raise PathDenied(f"'{name}' isn't a valid file or folder name.")
    if re.fullmatch(r"(con|prn|aux|nul|com\d|lpt\d)(\..*)?", name, re.IGNORECASE):
        raise PathDenied(f"Windows reserves the name '{name}'.")
    return name


def _system_roots() -> list[Path]:
    if sys.platform == "win32":
        names = ("SystemRoot", "ProgramFiles", "ProgramFiles(x86)", "ProgramData", "ProgramW6432")
        return [Path(os.environ[n]) for n in names if os.environ.get(n)]
    return [Path(p) for p in ("/bin", "/boot", "/dev", "/etc", "/lib", "/proc", "/sbin", "/sys", "/usr", "/var")]


def _inside(path: Path, parent: Path) -> bool:
    try:
        path.relative_to(os.path.realpath(parent))
        return True
    except ValueError:
        return False


def check_change(path: Path, *, existing_item: bool = True) -> Path:
    """Allow a create, rename, move or delete at this path, or raise."""
    if path == Path(path.anchor):
        raise PathDenied("I won't change the root of a drive.")
    if any(_inside(path, root) for root in _system_roots()):
        raise PathDenied("That's inside a protected system folder, so I left it alone.")
    if _inside(path, data_dir()):
        raise PathDenied("That's my own data folder, so I left it alone.")
    home = Path(os.path.realpath(Path.home()))
    if existing_item:
        guarded = {home, *home.parents, *(Path(os.path.realpath(f)) for f in user_folders())}
        if path in guarded:
            raise PathDenied(f"{path.name or path} is one of your main folders, so I left it alone.")
    if any(_inside(path, home / name) for name in ("AppData", *_SECRET_DIRS)):
        raise PathDenied("That holds app data or keys, so I left it alone.")
    return path


def is_secret(path: Path) -> bool:
    return bool(_SECRET_NAMES.search(path.name)) or any(part.lower() in _SECRET_DIRS for part in path.parts)


def check_read(path: Path) -> Path:
    """Allow the contents to be read (and so sent to the AI provider), or raise."""
    if is_secret(path):
        raise PathDenied("That looks like it holds passwords or keys, so I won't read it.")
    if _inside(path, data_dir()):
        raise PathDenied("That's my own data folder, so I won't read it.")
    return path


def runs_code(path: Path) -> bool:
    # Windows ignores trailing dots and spaces, so "a.exe." is still a program.
    return Path(path.name.rstrip(". ")).suffix.lower() in EXECUTABLE_SUFFIXES
