import asyncio
import json
import time

import pytest
from conftest import FakePlatform
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from suzaris.assistant import Assistant
from suzaris.server import create_app
from suzaris.voice.tts import Audio

TOKEN = "t" * 32
ORIGIN = {"origin": "app://suzaris"}


@pytest.fixture
def client(home, monkeypatch):
    assistant = Assistant(FakePlatform(), voice=False, indexing=False)

    async def synthesize(text, *rest):
        return Audio(b"RIFF", "audio/wav")

    monkeypatch.setattr(assistant.speaker, "synthesize", synthesize)
    with TestClient(create_app(assistant, TOKEN)) as test_client:
        test_client.assistant = assistant
        yield test_client


class Window:
    def __init__(self, ws):
        self.ws, self.seen, self._id = ws, [], 0
        ws.send_text(json.dumps({"token": TOKEN}))
        self.until("hello")

    def until(self, kind, **match):
        for _ in range(200):
            message = self.ws.receive_json()
            self.seen.append(message)
            if message["type"] == kind and all(message.get(k) == v for k, v in match.items()):
                return message
        raise AssertionError(f"No {kind} arrived")

    def send(self, method, **params):
        self._id += 1
        self.ws.send_text(json.dumps({"id": self._id, "method": method, "params": params}))
        return self._id

    def call(self, method, **params):
        return self.until("result", id=self.send(method, **params))


@pytest.mark.parametrize("headers,first", [
    ({"origin": "https://evil.example"}, {"token": TOKEN}), ({}, {"token": TOKEN}), (ORIGIN, {"token": "wrong"}),
    (ORIGIN, []), (ORIGIN, {"token": None}),
])
def test_strangers_are_turned_away(client, headers, first):
    with pytest.raises(WebSocketDisconnect):
        with client.websocket_connect("/ws", headers=headers) as ws:
            ws.send_text(json.dumps(first))
            ws.receive_json()


def test_a_weak_token_is_refused(home):
    with pytest.raises(RuntimeError):
        create_app(object(), "short")


def test_text_turn_acts_speaks_and_is_saved(client):
    with client.websocket_connect("/ws", headers=ORIGIN) as ws:
        window = Window(ws)
        window.send("turn.text", text="open chrome")
        done = window.until("turn.end")
        assert done["text"] == "Google Chrome is open." and not done["error"]
        end = window.until("audio.end")
        window.call("playback.end", turn=end["turn"])
        assert window.call("commands.recent")["value"][0]["text"] == "open chrome"
        assert window.call("activity.list")["value"][0]["status"] == "done"
        states = [m["value"] for m in window.seen if m["type"] == "state"]
        assert states[0] == "thinking" and "speaking" in states


@pytest.mark.parametrize("approved", [True, False])
def test_delete_waits_for_the_answer(client, home, approved, monkeypatch):
    target = home / "Documents/old.txt"
    target.write_text("x")
    monkeypatch.setattr("send2trash.send2trash", lambda p: target.unlink())
    with client.websocket_connect("/ws", headers=ORIGIN) as ws:
        window = Window(ws)
        run = window.send("tool.run", name="delete_item", args={"path": "documents/old.txt"})
        question = window.until("confirm")["item"]
        assert target.exists() and question["danger"]
        window.send("confirm.answer", id=question["id"], approved=approved)
        assert window.until("result", id=run)["value"]["ok"] is approved
    assert target.exists() is not approved


def test_a_truthy_answer_is_not_a_yes(client, home):
    (home / "Documents/a.txt").write_text("x")
    with client.websocket_connect("/ws", headers=ORIGIN) as ws:
        window = Window(ws)
        run = window.send("tool.run", name="delete_item", args={"path": "documents/a.txt"})
        window.send("confirm.answer", id=window.until("confirm")["item"]["id"], approved="yes")
        assert window.until("result", id=run)["value"]["ok"] is False


def test_the_window_cannot_reach_other_methods(client):
    with client.websocket_connect("/ws", headers=ORIGIN) as ws:
        window = Window(ws)
        assert "error" in window.call("_a.store")
        assert "error" in window.call("tool.run", name="run_system_command", args={"command": "network_info"})
        assert "error" in window.call("settings.set", changes={"theme": "purple"})
        assert "error" in window.call("settings.set", changes={"api_key": "x"})
        assert window.call("settings.set", changes={"theme": "dark"})["value"]["theme"] == "dark"


def test_keys_never_reach_the_window(client, monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-secret-value")
    with client.websocket_connect("/ws", headers=ORIGIN) as ws:
        window = Window(ws)
        hello = window.call("hello")["value"]
        assert hello["ai"]["has_key"]["anthropic"] is True and "sk-secret" not in json.dumps(window.seen)


def test_due_reminder_is_announced_once(client):
    client.assistant.store.add_reminder("stand up", time.time() - 1)
    with client.websocket_connect("/ws", headers=ORIGIN) as ws:
        window = Window(ws)
        assert window.until("reminder")["text"] == "stand up"
        window.until("audio")
    assert not client.assistant.store.due_reminders()


def test_new_request_replaces_the_running_one(client, monkeypatch):
    async def slow(self, *args):
        args[0] == "first" and await asyncio.sleep(30)
        args[4].text = "second answer"

    monkeypatch.setattr("suzaris.assistant.Agent.run", slow)
    with client.websocket_connect("/ws", headers=ORIGIN) as ws:
        window = Window(ws)
        window.send("turn.text", text="first")
        window.until("turn.start")
        window.send("turn.text", text="second")
        assert window.until("turn.end")["interrupted"] is True
        assert window.until("turn.end")["text"] == "second answer"
