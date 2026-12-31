"""A local index of file names, and of the text inside the user's documents.

The names of everything on the scanned drives go in one table, so a search
takes milliseconds instead of a full disk walk. Document text is only indexed
inside the user's own folders. Nothing in the index leaves the computer.
"""

from __future__ import annotations

import difflib
import logging
import os
import re
import sqlite3
import sys
import threading
import time
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Callable

from ..security.paths import is_secret, user_folders
from .extract import READABLE_SUFFIXES, UnreadableFile, extract_text

log = logging.getLogger(__name__)

KINDS: dict[str, set[str]] = {
    "pdf": {"pdf"},
    "document": {"pdf", "doc", "docx", "odt", "rtf", "txt", "md", "epub"},
    "spreadsheet": {"xls", "xlsx", "csv", "ods", "tsv"},
    "presentation": {"ppt", "pptx", "odp", "key"},
    "image": {"jpg", "jpeg", "png", "gif", "webp", "bmp", "heic", "svg", "tiff", "psd"},
    "video": {"mp4", "mkv", "mov", "avi", "webm", "wmv", "m4v"},
    "audio": {"mp3", "wav", "flac", "m4a", "ogg", "aac", "wma"},
    "code": {"py", "js", "ts", "tsx", "jsx", "java", "c", "cpp", "h", "cs", "go", "rs", "rb", "php", "html",
             "css", "sql", "ipynb", "kt", "swift"},
    "archive": {"zip", "rar", "7z", "tar", "gz"},
}
# Files that mark a folder as a software project.
PROJECT_MARKERS = {
    "python": {"pyproject.toml", "requirements.txt", "setup.py", "pipfile", "manage.py", "environment.yml"},
    "javascript": {"package.json"},
    "typescript": {"tsconfig.json"},
    "react": {"package.json"},
    "node": {"package.json"},
    "java": {"pom.xml", "build.gradle", "build.gradle.kts"},
    "rust": {"cargo.toml"},
    "go": {"go.mod"},
    "php": {"composer.json"},
    "flutter": {"pubspec.yaml"},
    "ruby": {"gemfile"},
}
ALL_MARKERS = set().union(*PROJECT_MARKERS.values()) | {".git"}

SKIP_DIRS = {
    "$recycle.bin", "system volume information", "node_modules", "__pycache__", ".venv", "venv", "site-packages",
    ".cache", ".tox", ".mypy_cache", ".pytest_cache", "$windows.~bt", "$windows.~ws", "windowsapps", "recovery",
    "msocache", "winsxs", "lost+found",
}
STOPWORDS = set(
    "a an the my me our your file files folder folders document documents project projects find search for of in on "
    "named called name with latest last recent recently newest new open show please where is all any some that this "
    "i about from to and or modified changed created directory".split()
)

SCHEMA = """
CREATE TABLE IF NOT EXISTS files (
    path TEXT PRIMARY KEY, name TEXT NOT NULL, norm TEXT NOT NULL, ext TEXT NOT NULL, parent TEXT NOT NULL,
    is_dir INTEGER NOT NULL, size INTEGER NOT NULL, mtime REAL NOT NULL, gen INTEGER NOT NULL) WITHOUT ROWID;
CREATE INDEX IF NOT EXISTS files_ext ON files(ext, mtime);
CREATE INDEX IF NOT EXISTS files_mtime ON files(mtime);
CREATE TABLE IF NOT EXISTS content_seen (path TEXT PRIMARY KEY, mtime REAL NOT NULL);
CREATE VIRTUAL TABLE IF NOT EXISTS content USING fts5(path UNINDEXED, body);
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT);
"""


def normalise(text: str) -> str:
    return "".join(ch for ch in text.casefold() if ch.isalnum())


@dataclass
class FileHit:
    path: str
    name: str
    folder: str
    is_dir: bool
    size: int
    modified: float
    snippet: str = ""

    def as_dict(self) -> dict:
        return asdict(self)


def default_roots() -> list[Path]:
    if sys.platform == "win32":
        import psutil

        return [
            Path(p.mountpoint) for p in psutil.disk_partitions(all=False)
            if p.fstype and "cdrom" not in p.opts and "remote" not in p.opts
        ]
    return [Path.home()]


def _skipped(path: str, name: str) -> bool:
    lowered = name.lower()
    if lowered in SKIP_DIRS:
        return True
    if sys.platform == "win32":
        windows = os.environ.get("SystemRoot", r"C:\Windows").lower()
        return path.lower() == windows or lowered == "appdata"
    return path in {"/proc", "/sys", "/dev"}


class FileIndex:
    def __init__(self, db_path: Path | str, on_status: Callable[[dict], None] | None = None):
        self._path = str(db_path)
        self._write_lock = threading.Lock()
        self._scan_lock = threading.Lock()
        self._stop = threading.Event()
        self._on_status = on_status or (lambda status: None)
        self._last_quick = 0.0
        self.scanning = False
        db = self._connect()
        db.executescript(SCHEMA)
        db.close()

    def _connect(self) -> sqlite3.Connection:
        db = sqlite3.connect(self._path, timeout=20, isolation_level=None)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA journal_mode=WAL")
        db.execute("PRAGMA synchronous=NORMAL")
        return db

    # Building ---------------------------------------------------------------
    def stop(self) -> None:
        self._stop.set()

    def status(self) -> dict:
        db = self._connect()
        try:
            count = db.execute("SELECT COUNT(*) FROM files").fetchone()[0]
            documents = db.execute("SELECT COUNT(*) FROM content_seen").fetchone()[0]
            row = db.execute("SELECT value FROM meta WHERE key = 'last_full'").fetchone()
        finally:
            db.close()
        return {"files": count, "documents": documents, "scanning": self.scanning,
                "last_full": float(row[0]) if row else None}

    def scan(self, roots: list[Path], *, max_seconds: float | None = None, max_depth: int | None = None,
             polite: bool = True) -> int:
        """Walk the roots and refresh their entries. Returns how many were seen."""
        generation = time.time_ns()
        deadline = time.monotonic() + max_seconds if max_seconds else None
        seen, batch, complete = 0, [], True
        db = self._connect()

        def flush() -> None:
            if not batch:
                return
            with self._write_lock:
                db.execute("BEGIN")
                db.executemany("INSERT OR REPLACE INTO files VALUES (?,?,?,?,?,?,?,?,?)", batch)
                db.execute("COMMIT")
            batch.clear()

        try:
            visited_dirs: list[str] = []
            stack = [(str(root), 0) for root in roots]
            while stack:
                if self._stop.is_set() or (deadline and time.monotonic() > deadline):
                    complete = False
                    break
                folder, depth = stack.pop()
                try:
                    entries = list(os.scandir(folder))
                except OSError:
                    continue
                visited_dirs.append(folder)
                for entry in entries:
                    try:
                        is_dir = entry.is_dir(follow_symlinks=False)
                        if entry.is_symlink() or (hasattr(entry, "is_junction") and entry.is_junction()):
                            continue
                        stat = entry.stat(follow_symlinks=False)
                    except OSError:
                        continue
                    if is_dir and _skipped(entry.path, entry.name):
                        continue
                    ext = "" if is_dir else os.path.splitext(entry.name)[1][1:].lower()
                    batch.append((entry.path, entry.name, normalise(entry.name), ext, folder, int(is_dir),
                                  0 if is_dir else stat.st_size, stat.st_mtime, generation))
                    seen += 1
                    if is_dir and entry.name != ".git" and (max_depth is None or depth < max_depth):
                        stack.append((entry.path, depth + 1))
                if len(batch) >= 4000:
                    flush()
                    if polite:
                        time.sleep(0.02)  # Leave the disk and CPU some room.
            flush()
            if complete:
                # Anything not seen in a fully visited folder has been moved or deleted.
                with self._write_lock:
                    db.execute("BEGIN")
                    if max_depth is None:
                        for root in roots:
                            low = str(root).rstrip("\\/") + os.sep
                            db.execute("DELETE FROM files WHERE path >= ? AND path < ? AND gen < ?",
                                       (low, low + "\U0010ffff", generation))
                    else:
                        db.execute("CREATE TEMP TABLE IF NOT EXISTS visited (parent TEXT PRIMARY KEY)")
                        db.execute("DELETE FROM visited")
                        db.executemany("INSERT OR IGNORE INTO visited VALUES (?)", [(d,) for d in visited_dirs])
                        db.execute("DELETE FROM files WHERE gen < ? AND parent IN (SELECT parent FROM visited)",
                                   (generation,))
                    db.execute("COMMIT")
        finally:
            db.close()
        return seen

    def index_contents(self, roots: list[Path]) -> int:
        """Index the text of new and changed documents under these folders."""
        db = self._connect()
        done = 0
        try:
            exts = sorted(s[1:] for s in READABLE_SUFFIXES)
            marks = ",".join("?" * len(exts))
            for root in roots:
                low = str(root).rstrip("\\/") + os.sep
                rows = db.execute(
                    f"SELECT f.path, f.mtime FROM files f LEFT JOIN content_seen s ON s.path = f.path"
                    f" WHERE f.path >= ? AND f.path < ? AND f.is_dir = 0 AND f.ext IN ({marks})"
                    f" AND f.size BETWEEN 1 AND 8000000 AND (s.mtime IS NULL OR s.mtime <> f.mtime)",
                    (low, low + "\U0010ffff", *exts)).fetchall()
                for row in rows:
                    if self._stop.is_set():
                        return done
                    path = Path(row["path"])
                    text = ""
                    if not is_secret(path):
                        try:
                            text = extract_text(path, 200_000)
                        except (UnreadableFile, OSError):
                            pass
                    with self._write_lock:
                        db.execute("BEGIN")
                        db.execute("DELETE FROM content WHERE path = ?", (row["path"],))
                        if text:
                            db.execute("INSERT INTO content VALUES (?, ?)", (row["path"], text))
                        db.execute("INSERT OR REPLACE INTO content_seen VALUES (?, ?)", (row["path"], row["mtime"]))
                        db.execute("COMMIT")
                    done += 1
                    time.sleep(0.002)
            with self._write_lock:
                db.execute("BEGIN")
                db.execute("DELETE FROM content WHERE path NOT IN (SELECT path FROM files)")
                db.execute("DELETE FROM content_seen WHERE path NOT IN (SELECT path FROM files)")
                db.execute("COMMIT")
        finally:
            db.close()
        return done

    def rebuild(self, roots: list[Path], contents: bool) -> None:
        if not self._scan_lock.acquire(blocking=False):
            return
        try:
            self.scanning = True
            self._on_status(self.status())
            # The user's own folders come first so search is useful within seconds.
            mine = user_folders()
            self.scan(mine)
            if contents:
                self.index_contents(mine)
            self._on_status(self.status())
            self.scan(roots)
            if not self._stop.is_set():
                with self._write_lock:
                    db = self._connect()
                    db.execute("INSERT OR REPLACE INTO meta VALUES ('last_full', ?)", (str(time.time()),))
                    db.close()
        except Exception:
            log.exception("File index rebuild failed")
        finally:
            self.scanning = False
            self._scan_lock.release()
            self._on_status(self.status())

    def quick_refresh(self) -> None:
        """Pick up files added in the last minutes, such as a fresh download."""
        if time.monotonic() - self._last_quick > 15:
            self._last_quick = time.monotonic()
            self.scan(user_folders(), max_seconds=0.8, max_depth=2, polite=False)

    # Searching --------------------------------------------------------------
    @staticmethod
    def tokens(query: str) -> list[str]:
        words = re.findall(r"[^\W_]+", query.casefold())
        kept = [w for w in words if w not in STOPWORDS]
        return [normalise(w) for w in (kept or words)]

    def search(self, query: str = "", *, kind: str = "", ext: str = "", location: Path | None = None,
               days: float | None = None, newest_first: bool = False, limit: int = 20) -> list[FileHit]:
        self.quick_refresh()
        kind = kind.lower().strip()
        tokens = self.tokens(query) if query.strip() else []
        if kind == "project":
            return self._projects(tokens, location, limit)
        # "latest pdf" may arrive as words instead of a filter.
        if not kind and not ext and tokens:
            for word in list(tokens):
                singular = word.rstrip("s")
                if singular in KINDS and len(tokens) == 1 or singular == "pdf":
                    kind = singular
                    tokens.remove(word)
                    break

        where, args = ["1=1"], []
        if kind == "folder":
            where.append("is_dir = 1")
        elif kind in KINDS:
            where.append(f"ext IN ({','.join('?' * len(KINDS[kind]))})")
            args += sorted(KINDS[kind])
        if ext:
            where.append("ext = ?")
            args.append(ext.lower().lstrip("."))
        if location:
            low = str(location).rstrip("\\/") + os.sep
            where.append("path >= ? AND path < ?")
            args += [low, low + "\U0010ffff"]
        if days:
            where.append("mtime >= ?")
            args.append(time.time() - days * 86400)
        if (newest_first or days) and kind != "folder":
            where.append("is_dir = 0")

        db = self._connect()
        try:
            def run(extra: list[str], extra_args: list, cap: int = 3000) -> list[sqlite3.Row]:
                sql = f"SELECT * FROM files WHERE {' AND '.join(where + extra)} ORDER BY mtime DESC LIMIT {cap}"
                return db.execute(sql, args + extra_args).fetchall()

            if not tokens:
                rows = run([], [], limit * 5)
                return self._existing(rows, limit)
            joined = "".join(tokens)
            rows = run(["(" + " AND ".join(["norm LIKE ?"] * len(tokens)) + " OR norm LIKE ?)"],
                       [f"%{t}%" for t in tokens] + [f"%{joined}%"])
            if not rows and len(tokens) > 1:
                # Some words may name the folder: "invoice from acme" -> acme/invoice.pdf
                rows = [r for r in run(["(" + " OR ".join(["norm LIKE ?"] * len(tokens)) + ")"],
                                       [f"%{t}%" for t in tokens], 20000)
                        if all(t in normalise(r["path"]) for t in tokens)]
            if not rows and len(joined) >= 4:
                # Speech recognition may misspell a name, so accept a near match.
                close = [(difflib.SequenceMatcher(None, joined, normalise(Path(r["name"]).stem)).ratio(), r)
                         for r in run(["norm LIKE ?"], [f"{joined[:2]}%"], 20000)]
                rows = [r for score, r in sorted(close, key=lambda p: -p[0]) if score >= 0.72][:50]
            if newest_first:
                return self._existing(rows, limit)
            homes = [str(f) for f in user_folders()]
            ranked = sorted(rows, key=lambda r: -self._score(r, tokens, joined, homes))
            return self._existing(ranked, limit)
        finally:
            db.close()

    @staticmethod
    def _score(row: sqlite3.Row, tokens: list[str], joined: str, homes: list[str]) -> float:
        stem = normalise(row["name"] if row["is_dir"] else Path(row["name"]).stem)
        score = 0.0
        if stem == joined:
            score += 100
        elif stem.startswith(joined):
            score += 60
        elif joined in stem:
            score += 40
        score += 30 * sum(map(len, tokens)) / max(len(stem), 1)
        score += 18 if row["is_dir"] else 0
        score += 15 if any(row["path"].startswith(h) for h in homes) else 0
        age_days = max(0.0, (time.time() - row["mtime"]) / 86400)
        score += 12 / (1 + age_days / 14)
        return score - 1.5 * row["path"].count(os.sep)

    @staticmethod
    def _existing(rows, limit: int) -> list[FileHit]:
        hits = []
        for row in rows:
            if os.path.exists(row["path"]):  # The index can lag behind the disk.
                hits.append(FileHit(row["path"], row["name"], row["parent"], bool(row["is_dir"]), row["size"],
                                    row["mtime"]))
                if len(hits) >= limit:
                    break
        return hits

    def _projects(self, tokens: list[str], location: Path | None, limit: int) -> list[FileHit]:
        languages = [t for t in tokens if t in PROJECT_MARKERS]
        names = [t for t in tokens if t not in PROJECT_MARKERS]
        markers = set().union(*(PROJECT_MARKERS[t] for t in languages)) if languages else ALL_MARKERS
        db = self._connect()
        try:
            norms = sorted({normalise(m) for m in markers})
            rows = db.execute(
                f"SELECT parent, MAX(mtime) AS mtime FROM files WHERE norm IN ({','.join('?' * len(norms))})"
                f" GROUP BY parent ORDER BY 2 DESC LIMIT 2000", norms).fetchall()
        finally:
            db.close()
        hits = []
        for row in rows:
            folder = Path(row["parent"])
            if names and not all(n in normalise(folder.name) for n in names) \
                    and "".join(names) not in normalise(folder.name):
                continue
            if location and not str(folder).startswith(str(location)):
                continue
            if any(str(folder).startswith(h.path + os.sep) for h in hits) or not folder.is_dir():
                continue  # A nested package belongs to the project already listed.
            hits.append(FileHit(str(folder), folder.name, str(folder.parent), True, 0, row["mtime"]))
        if not hits and names:
            return self.search(" ".join(names), kind="folder", location=location, limit=limit)
        return hits[:limit]

    def search_contents(self, query: str, limit: int = 10) -> list[FileHit]:
        words = [w for w in re.findall(r"\w+", query) if w.casefold() not in STOPWORDS]
        if not words:
            return []
        db = self._connect()
        try:
            for glue in (" ", " OR "):
                match = glue.join(f'"{w}"' for w in words)
                rows = db.execute(
                    "SELECT path, snippet(content, 1, '', '', '…', 18) AS snip FROM content"
                    " WHERE content MATCH ? ORDER BY rank LIMIT ?", (match, limit * 2)).fetchall()
                if rows:
                    break
        finally:
            db.close()
        hits = []
        for row in rows:
            path = Path(row["path"])
            try:
                stat = path.stat()
            except OSError:
                continue
            hits.append(FileHit(str(path), path.name, str(path.parent), False, stat.st_size, stat.st_mtime,
                                " ".join(row["snip"].split())))
        return hits[:limit]
