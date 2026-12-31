import zipfile

import pytest
from conftest import age

from suzaris.file_manager.extract import UnreadableFile, extract_text


@pytest.fixture
def disk(bench, home):
    files = {
        "Documents/Invoices/acme-march.pdf": 5, "Downloads/Lecture notes.pdf": 1, "Downloads/old.pdf": 90,
        "Documents/EDU-watch/README.md": 3, "Documents/EDU-watch/requirements.txt": 3,
        "Documents/EDU-watch/node_modules/junk/edu.js": 3, "Documents/shop/package.json": 2,
        "Documents/shop/app/package.json": 1, "Pictures/holiday.jpg": 10, "Documents/budget 2026.xlsx": 4,
    }
    for name, days in files.items():
        path = home / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("The mitochondria is the powerhouse" if name.endswith("README.md") else "x")
        age(path, days)
    bench.index.scan([home])
    return bench.index


def names(hits):
    return [h.name for h in hits]


def test_finds_a_project_however_it_is_spelled(disk):
    for said in ("EDUwatch", "edu watch", "my EDUwatch project"):
        assert names(disk.search(said, kind="project"))[0] == "EDU-watch"
        assert names(disk.search(said))[0] == "EDU-watch"


def test_projects_by_language(disk):
    assert names(disk.search("python", kind="project")) == ["EDU-watch"]
    assert "shop" in names(disk.search("javascript", kind="project"))


def test_latest_pdf(disk):
    assert names(disk.search("", kind="pdf", newest_first=True))[:2] == ["Lecture notes.pdf", "acme-march.pdf"]
    assert names(disk.search("latest pdf", newest_first=True))[0] == "Lecture notes.pdf"


def test_filters(disk, home):
    assert names(disk.search("", ext="jpg")) == ["holiday.jpg"]
    assert set(names(disk.search("", kind="pdf", location=home / "Downloads"))) == {"Lecture notes.pdf", "old.pdf"}
    assert "old.pdf" not in names(disk.search("", days=30))


def test_misheard_and_folder_words(disk):
    assert names(disk.search("holliday"))[0] == "holiday.jpg"
    assert names(disk.search("invoices acme"))[0] == "acme-march.pdf"
    assert disk.search("zzzznothing") == []


def test_skips_dependency_folders_and_deleted_files(disk, home):
    assert not any("node_modules" in h.path for h in disk.search("edu", limit=50))
    (home / "Pictures/holiday.jpg").unlink()
    assert disk.search("holiday") == []


def test_new_files_are_found_right_away(disk, home):
    (home / "Downloads/fresh-ticket.pdf").write_text("x")
    disk._last_quick = 0
    assert names(disk.search("fresh ticket")) == ["fresh-ticket.pdf"]


def test_search_inside_documents(disk, home):
    (home / "Documents/.env").write_text("mitochondria=secret")
    disk.scan([home])
    disk.index_contents([home / "Documents"])
    hits = disk.search_contents("powerhouse mitochondria")
    assert names(hits) == ["README.md"] and "mitochondria" in hits[0].snippet
    assert disk.search_contents('"; DROP TABLE content') == []


def test_extract_pdf_and_office(tmp_path):
    from reportlab.pdfgen import canvas

    pdf = canvas.Canvas(str(tmp_path / "a.pdf"))
    pdf.drawString(72, 720, "Quarterly river report")
    pdf.save()
    assert "Quarterly river report" in extract_text(tmp_path / "a.pdf")
    with zipfile.ZipFile(tmp_path / "a.docx", "w") as archive:
        archive.writestr("word/document.xml", "<w:document><w:p><w:t>Tom &amp; Ana</w:t></w:p><w:p><w:t>Two</w:t></w:p></w:document>")
    assert extract_text(tmp_path / "a.docx") == "Tom & Ana\nTwo"
    (tmp_path / "bad.docx").write_text("not a zip")
    for name in ("bad.docx", "x.exe"):
        (tmp_path / name).touch()
        with pytest.raises(UnreadableFile):
            extract_text(tmp_path / name)
