"""Plain-text extraction for documents SUZARIS can read or search inside."""

from __future__ import annotations

import re
import zipfile
from html import unescape
from pathlib import Path

TEXT_SUFFIXES = {
    ".txt", ".md", ".rst", ".log", ".csv", ".tsv", ".json", ".yaml", ".yml", ".toml", ".ini", ".cfg", ".xml",
    ".html", ".htm", ".css", ".js", ".jsx", ".ts", ".tsx", ".py", ".java", ".c", ".h", ".cpp", ".hpp", ".cs",
    ".go", ".rs", ".rb", ".php", ".sql", ".sh", ".ps1", ".bat", ".kt", ".swift", ".r", ".tex", ".srt", ".ipynb",
}
OFFICE_PARTS = {
    ".docx": re.compile(r"word/(document|footnotes|header\d*|footer\d*)\.xml$"),
    ".pptx": re.compile(r"ppt/slides/slide\d+\.xml$"),
    ".xlsx": re.compile(r"xl/(sharedStrings|worksheets/sheet\d+)\.xml$"),
}
READABLE_SUFFIXES = TEXT_SUFFIXES | OFFICE_PARTS.keys() | {".pdf"}
MAX_BYTES = 25 * 1024 * 1024
MAX_PART = 20 * 1024 * 1024


class UnreadableFile(ValueError):
    """The file's text can't be extracted. The message is safe to read aloud."""


def _office(path: Path, pattern: re.Pattern, limit: int) -> str:
    chunks: list[str] = []
    with zipfile.ZipFile(path) as archive:
        def order(name: str) -> tuple:
            number = re.search(r"(\d+)\.xml$", name)
            return (int(number.group(1)) if number else 0, name)

        for name in sorted((n for n in archive.namelist() if pattern.search(n)), key=order):
            with archive.open(name) as part:  # Bounded read, so a zip bomb can't fill memory.
                xml = part.read(MAX_PART).decode("utf-8", "replace")
            xml = re.sub(r"</(w:p|a:p|row|si)>|<w:br/>", "\n", xml)
            xml = re.sub(r"</(c|w:tc)>|<w:tab/>", "\t", xml)
            chunks.append(unescape(re.sub(r"<[^>]+>", "", xml)))
            if sum(map(len, chunks)) >= limit:
                break
    return re.sub(r"\n\s*\n+", "\n", "\n".join(chunks)).strip()


def _pdf(path: Path, limit: int) -> str:
    from pypdf import PdfReader

    reader = PdfReader(str(path))
    if reader.is_encrypted and not reader.decrypt(""):
        raise UnreadableFile("That PDF is password protected.")
    text = ""
    for page in reader.pages:
        text += (page.extract_text() or "") + "\n"
        if len(text) >= limit:
            break
    return text.strip()


def extract_text(path: Path, limit: int = 40_000) -> str:
    suffix = path.suffix.lower()
    if suffix not in READABLE_SUFFIXES:
        raise UnreadableFile(f"I can't read the text inside {suffix or 'this kind of'} files.")
    if path.stat().st_size > MAX_BYTES:
        raise UnreadableFile("That file is too large for me to read.")
    try:
        if suffix == ".pdf":
            text = _pdf(path, limit)
        elif suffix in OFFICE_PARTS:
            text = _office(path, OFFICE_PARTS[suffix], limit)
        else:
            with path.open("rb") as handle:
                text = handle.read(limit * 4).decode("utf-8", "replace")
    except UnreadableFile:
        raise
    except Exception as error:
        raise UnreadableFile(f"I couldn't read that file ({type(error).__name__}).") from error
    if not text.strip():
        raise UnreadableFile("There's no readable text in that file. It may be a scan or be empty.")
    return text[:limit]
