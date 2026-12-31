"""The local WebSocket server the desktop window talks to.

It listens on 127.0.0.1 only. Every connection must come from the app's own
origin and present the random token the desktop shell created for this run.
"""

from __future__ import annotations

import asyncio
import hmac
import json
import logging
import os
from contextlib import asynccontextmanager
from typing import Any, Literal

from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from pydantic import ValidationError

from . import __version__
from .ai.base import Prompt, ProviderError, Reply
from .assistant import Assistant
from .automation.registry import TurnContext
from .voice.tts import SpeechError

log = logging.getLogger(__name__)
ORIGINS = {"app://suzaris", "http://localhost:5173", "http://127.0.0.1:5173"}
MAX_AUDIO = 64_000

# What the window may ask the tool gate to run directly. Everything else goes through a conversation.
DIRECT_TOOLS = {"open_application", "open_path", "show_in_folder", "search_files", "search_file_contents",
                "create_note", "delete_note", "create_reminder", "cancel_reminder", "delete_item"}


class Api:
    """The methods the window can call. Nothing outside this class is reachable."""

    def __init__(self, assistant: Assistant):
        self._a = assistant
        self._methods = {name[4:].replace("__", "."): getattr(self, name) for name in dir(self) if
                         name.startswith("api_")}

    async def call(self, method: str, params: dict) -> Any:
        handler = self._methods.get(method)
        if handler is None:
            raise ValueError("Unknown method.")
        return await handler(**params)

    async def api_hello(self) -> dict:
        return self._a.hello()

    # Conversation
    async def api_turn__text(self, text: str) -> None:
        await self._a.submit(str(text), "text")

    async def api_turn__cancel(self) -> None:
        await self._a.cancel_turn()
        await self._a.settle()

    async def api_mic__activate(self) -> None:
        await self._a.activate_mic()

    async def api_mic__off(self) -> None:
        if self._a.listener:
            self._a.listener.reset()
            self._a.listener.close_window()
        await self._a.settle()

    async def api_confirm__answer(self, id: int, approved: bool) -> None:
        self._a.answer_confirm(int(id), approved is True)

    async def api_playback__end(self, turn: int) -> None:
        await self._a.playback_ended(int(turn))

    async def api_conversations__list(self) -> list:
        return self._a.store.conversations()

    async def api_conversations__open(self, id: int) -> list:
        await self._a.cancel_turn()
        self._a.conversation_id = int(id)
        await self._a.settle()
        return await self.api_conversations__turns(id)

    async def api_conversations__turns(self, id: int) -> list:
        return [{k: t[k] for k in ("id", "source", "user_text", "assistant_text", "created")}
                for t in self._a.store.turns(int(id))]

    async def api_conversations__new(self) -> None:
        await self._a.cancel_turn()
        self._a.conversation_id = None
        await self._a.settle()

    async def api_conversations__delete(self, id: int) -> None:
        if self._a.conversation_id == int(id):
            await self.api_conversations__new()
        self._a.store.delete_conversation(int(id))

    async def api_commands__recent(self) -> list:
        return self._a.store.recent_commands()

    async def api_activity__list(self) -> list:
        return self._a.store.activity()

    async def api_activity__clear(self) -> None:
        self._a.store.clear_activity()

    # Tools used from buttons, through the same checks as the assistant
    async def api_tool__run(self, name: str, args: dict) -> dict:
        if name not in DIRECT_TOOLS:
            raise ValueError("That action isn't available here.")
        turn = TurnContext()
        result = await self._a.runner.run(name, args, turn)
        return {"ok": result.ok, "message": result.message, "ui": result.ui}

    async def api_apps__list(self) -> list:
        return [app.name for app in await asyncio.to_thread(self._a.desk.apps)]

    async def api_notes__list(self) -> list:
        return self._a.store.notes()

    async def api_notes__update(self, id: int, text: str) -> None:
        if str(text).strip():
            self._a.store.update_note(int(id), str(text)[:10_000])

    async def api_reminders__list(self) -> list:
        return self._a.store.reminders()

    async def api_memories__list(self) -> list:
        return self._a.store.memories()

    async def api_memories__delete(self, id: int) -> None:
        self._a.store.forget(int(id))

    # System, voice and settings
    async def api_system__snapshot(self) -> dict:
        return await asyncio.to_thread(self._a.monitor.snapshot)

    async def api_system__processes(self) -> list:
        return await asyncio.to_thread(self._a.monitor.top_processes, 8)

    async def api_index__rebuild(self) -> None:
        self._a._spawn(self._a.rebuild_index())

    async def api_settings__set(self, changes: dict) -> dict:
        return await self._a.update_settings(changes)

    async def api_voice__list(self) -> dict:
        return await self._a.voices()

    async def api_voice__preview(self) -> None:
        await self._a.cancel_turn()
        await self._a.announce("Hello. I'm Suzaris, and this is how I sound.")

    async def api_ai__test(self) -> dict:
        provider = self._a.provider
        if provider is None:
            return {"ok": False, "message": self._a.ai_status()["problem"]}
        message = {"role": "user", "content": [{"type": "text", "text": "Reply with the single word: ready"}]}
        try:
            async for event in provider.stream(Prompt("You are a connection test.", "", [message], [])):
                if isinstance(event, Reply):
                    return {"ok": True, "message": f"Connected to {self._a.settings.effective_model}."}
        except ProviderError as error:
            return {"ok": False, "message": str(error)}
        return {"ok": False, "message": "The provider sent no reply."}


def create_app(assistant: Assistant | None = None, token: str | None = None) -> FastAPI:
    secret = token or os.environ.get("SUZARIS_TOKEN", "")
    if len(secret) < 16:
        raise RuntimeError("SUZARIS_TOKEN must be set to a random value of at least 16 characters.")
    assistant = assistant or Assistant()
    api = Api(assistant)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        await assistant.start()
        yield
        await assistant.stop()

    app = FastAPI(title="SUZARIS", version=__version__, lifespan=lifespan, docs_url=None, redoc_url=None,
                  openapi_url=None)
    app.state.assistant = assistant

    @app.get("/health")
    async def health() -> dict[str, Literal["ok"]]:
        return {"status": "ok"}

    @app.websocket("/ws")
    async def socket(ws: WebSocket) -> None:
        if ws.headers.get("origin") not in ORIGINS:
            await ws.close(4403)
            return
        await ws.accept()
        try:
            first = json.loads(await asyncio.wait_for(ws.receive_text(), 5))
            offered = first.get("token") if isinstance(first, dict) else None
        except (asyncio.TimeoutError, ValueError, WebSocketDisconnect, KeyError):
            offered = None
        if not isinstance(offered, str) or not hmac.compare_digest(offered.encode(), secret.encode()):
            try:
                await ws.close(4401)
            except RuntimeError:
                pass
            return

        lock = asyncio.Lock()

        async def send(message: dict) -> None:
            async with lock:
                await ws.send_text(json.dumps(message, ensure_ascii=False))

        async def respond(request: dict) -> None:
            reply: dict[str, Any] = {"type": "result", "id": request.get("id")}
            try:
                reply["value"] = await api.call(str(request.get("method")), request.get("params") or {})
            except ValidationError as error:
                reply["error"] = error.errors()[0]["msg"]
            except (ValueError, TypeError, SpeechError) as error:
                reply["error"] = str(error)
            except Exception:
                log.exception("Request failed: %s", request.get("method"))
                reply["error"] = "Something went wrong. The log has the details."
            try:
                await send(reply)
            except Exception:
                pass  # The window closed before the answer was ready.

        running: set[asyncio.Task] = set()
        assistant.connect(send)
        try:
            await send({"type": "hello", "value": assistant.hello()})
            while True:
                message = await ws.receive()
                if message["type"] == "websocket.disconnect":
                    break
                if message.get("bytes"):
                    if assistant.listener and len(message["bytes"]) <= MAX_AUDIO:
                        await assistant.listener.feed(message["bytes"])
                    continue
                try:
                    request = json.loads(message.get("text") or "")
                except ValueError:
                    continue
                if isinstance(request, dict):
                    task = asyncio.create_task(respond(request))
                    running.add(task)
                    task.add_done_callback(running.discard)
        except WebSocketDisconnect:
            pass
        finally:
            assistant.disconnect(send)
            if not assistant._clients:
                await assistant.cancel_turn()

    return app
