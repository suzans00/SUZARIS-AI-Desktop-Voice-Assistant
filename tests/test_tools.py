import time

import pytest

from suzaris.automation.calculator import calculate
from suzaris.automation.platform_base import App, match_app


@pytest.mark.parametrize("said,answer", [
    ("18% of 2450", "441"), ("2 + 2 * 3", "8"), ("12 times 12", "144"), ("square root of 81", "9"),
    ("10 divided by 4", "2.5"), ("1,000 plus 500", "1,500"), ("2^10", "1,024"), ("-5 + 3", "-2"),
])
def test_calculator(said, answer):
    assert calculate(said) == answer


@pytest.mark.parametrize("bad", ["__import__('os')", "1/0", "9**9**9**9", "open('x')", "a.b", "", "(-8)**0.5"])
def test_calculator_refuses(bad):
    with pytest.raises(ValueError):
        calculate(bad)


@pytest.mark.parametrize("said,name", [
    ("chrome", "Google Chrome"), ("VS Code", "Visual Studio Code"), ("notpad", "Notepad"), ("word", "Word"),
    ("the calculator app", "Calculator"), ("photoshop", None),
])
def test_app_matching(bench, said, name):
    found = match_app(said, bench.desk.apps())
    assert (found.name if found else None) == name


def test_app_matching_with_no_apps():
    assert match_app("chrome", []) is None
    assert match_app("the app", [App("Chrome", "x")]) is None


async def test_launch_reports_only_what_was_seen(bench):
    assert (await bench.run("open_application", name="chrome")).message == "Google Chrome is open."
    bench.platform.window_appears = False
    assert "haven't seen" in (await bench.run("open_application", name="chrome")).message
    failed = await bench.run("open_application", name="photoshop")
    assert not failed.ok and bench.log[-1][3] == "failed"


async def test_folder_file_rename_move_and_undo(bench, home):
    assert (await bench.run("create_folder", name="Trip")).ok
    assert not (await bench.run("create_folder", name="Trip")).ok
    assert (await bench.run("create_file", name="plan.txt", content="hi")).ok
    assert (await bench.run("rename", path="last", new_name="itinerary")).ok
    assert (await bench.run("move_item", path="desktop/itinerary.txt", destination="desktop/Trip")).ok
    assert (home / "Desktop/Trip/itinerary.txt").read_text() == "hi"
    assert (await bench.run("undo_file_change")).ok
    assert (home / "Desktop/itinerary.txt").exists()
    assert (await bench.run("undo_file_change")).ok
    assert (home / "Desktop/plan.txt").exists()
    assert not (await bench.run("undo_file_change")).ok


async def test_move_never_overwrites(bench, home):
    (home / "Desktop/a.txt").write_text("one")
    (home / "Documents/a.txt").write_text("two")
    assert not (await bench.run("move_item", path="desktop/a.txt", destination="documents")).ok
    assert (home / "Documents/a.txt").read_text() == "two" and (home / "Desktop/a.txt").exists()


async def test_rename_cannot_disguise_a_program(bench, home):
    (home / "Desktop/a.txt").write_text("x")
    assert not (await bench.run("rename", path="desktop/a.txt", new_name="a.bat")).ok


async def test_organise_and_undo(bench, home):
    folder = home / "Downloads"
    for name in ("a.pdf", "b.png", "c.zip", "unknown.xyz"):
        (folder / name).write_text("x")
    assert (await bench.run("organize_folder", path="downloads")).ok
    assert (folder / "Documents/a.pdf").exists() and (folder / "Images/b.png").exists()
    assert (folder / "unknown.xyz").exists() and "3 files" in bench.asked[0].title
    assert (await bench.run("undo_file_change")).ok
    assert (folder / "a.pdf").exists() and not (folder / "Images").exists()


async def test_reminders(bench):
    assert (await bench.run("create_reminder", text="call Sam", minutes_from_now=10)).ok
    assert not (await bench.run("create_reminder", text="x", at="2001-01-01T10:00")).ok
    assert not (await bench.run("create_reminder", text="x")).ok
    assert not bench.store.due_reminders()
    bench.store.add_reminder("now", time.time() - 1)
    assert [r["body"] for r in bench.store.due_reminders()] == ["now"]


async def test_notes_and_memory(bench):
    note = await bench.run("create_note", text="Buy 100% cocoa")
    assert "cocoa" in (await bench.run("find_notes", query="100%")).message
    assert (await bench.run("delete_note", id=note.data["id"])).ok and bench.asked
    await bench.run("remember", fact="Prefers metric units")
    assert (await bench.run("forget", query="metric")).ok and not bench.store.memories()


async def test_read_last_file(bench, home):
    assert "haven't opened" in (await bench.run("read_file", path="last")).message
    (home / "Documents/essay.txt").write_text("On rivers")
    await bench.run("open_path", path="documents/essay.txt")
    assert (await bench.run("read_file", path="last")).data["text"] == "On rivers"


def test_settings_survive_a_bad_saved_value(bench):
    bench.store.save_settings({"theme": "dark"})
    bench.store._run("INSERT OR REPLACE INTO settings VALUES ('tts_rate', '99')")
    loaded = bench.store.load_settings()
    assert loaded.theme == "dark" and loaded.tts_rate == 1.0
    with pytest.raises(ValueError):
        bench.store.save_settings({"openai_base_url": "file:///x"})
