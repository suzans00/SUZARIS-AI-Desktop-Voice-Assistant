import asyncio
import json

import pytest

from suzaris.ai.agent import Agent, TurnRecord, history
from suzaris.ai.anthropic_provider import AnthropicProvider
from suzaris.ai.base import Prompt, Provider, ProviderError, Reply, TextDelta
from suzaris.ai.local_intents import parse
from suzaris.ai.openai_compatible import GeminiProvider, OpenAICompatibleProvider, simple_schema
from suzaris.automation.registry import TurnContext


@pytest.mark.parametrize("said,tool,args", [
    ("open Google Chrome.", "open_application", {"name": "google chrome"}),
    ("Could you please launch notepad for me?", "open_application", {"name": "notepad"}),
    ("open github.com", "open_website", {"url": "github.com"}),
    ("open my downloads folder", "open_path", {"path": "downloads"}),
    ("Find my Python project.", "search_files", {"query": "python", "kind": "project", "newest_first": False}),
    ("Search for my latest PDF.", "search_files", {"query": "", "kind": "pdf", "newest_first": True}),
    ("find my EDUwatch project", "search_files", {"query": "eduwatch", "kind": "project", "newest_first": False}),
    ("What is the current time?", "get_time", {}),
    ("Create a new folder on my desktop.", "create_folder", {"name": "New Folder", "location": "desktop"}),
    ("create a folder called Tax Papers in my documents", "create_folder",
     {"name": "Tax Papers", "location": "documents"}),
    ("Search for information about artificial intelligence.", "look_up", {"query": "artificial intelligence"}),
    ("remind me to call mum in 20 minutes", "create_reminder", {"text": "call mum", "minutes_from_now": 20}),
    ("remind me in an hour to stretch", "create_reminder", {"text": "stretch", "minutes_from_now": 60}),
    ("take a note that the gate code is Blue", "create_note", {"text": "the gate code is Blue"}),
    ("what's 18% of 2450", "calculate", {"expression": "18% of 2450"}),
    ("what's the weather in Kathmandu today", "get_weather", {"place": "kathmandu"}),
    ("turn the volume up", "media_control", {"action": "volume_up"}),
    ("shut down the computer", "run_system_command", {"command": "shut_down"}),
])
def test_offline_commands(said, tool, args):
    assert parse(said) == (tool, args)


@pytest.mark.parametrize("said", ["why is the sky blue", "tell me a joke", "explain recursion"])
def test_offline_mode_does_not_guess(said):
    assert parse(said) is None


class Script(Provider):
    """Replays prepared replies and records what it was asked."""

    name = "script"

    def __init__(self, *replies):
        self.replies, self.prompts = list(replies), []

    async def stream(self, prompt):
        self.prompts.append(json.loads(json.dumps(prompt.messages)))
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        for part in reply:
            if part["type"] == "text":
                yield TextDelta(part["text"])
        yield Reply(reply)


def call(name, /, **args):
    return {"type": "tool_call", "id": f"c_{name}", "name": name, "args": args}


def say(text):
    return {"type": "text", "text": text}


async def go(bench, provider, text="hi", earlier=()):
    record, heard = TurnRecord(), []

    async def emit(delta):
        heard.append(delta)

    await Agent(bench.runner, provider).run(text, list(earlier), "sys", "ctx", record, TurnContext(), emit)
    record.seal()
    return record, "".join(heard)


async def test_agent_runs_steps_then_answers(bench, home):
    script = Script([call("create_folder", name="Trip")], [call("open_path", path="desktop/Trip")],
                    [say("Done, it's open.")])
    record, heard = await go(bench, script)
    assert heard == "Done, it's open." and (home / "Desktop/Trip").is_dir()
    assert bench.platform.calls == [("open", str((home / "Desktop/Trip").resolve()))]
    assert [m["role"] for m in record.messages] == ["user", "assistant", "user", "assistant", "user", "assistant"]


async def test_failures_reach_the_model_as_errors(bench):
    script = Script([call("open_application", name="photoshop")], [say("I couldn't find Photoshop.")])
    await go(bench, script)
    result = script.prompts[1][-1]["content"][0]
    assert result["is_error"] and json.loads(result["text"])["ok"] is False


async def test_provider_failure_is_reported_not_hidden(bench):
    record, _ = await go(bench, Script(ProviderError("The key was rejected.")))
    assert record.error == "The key was rejected." and record.messages[-1]["role"] == "assistant"


async def test_offline_falls_back_to_built_in_commands(bench):
    record, heard = await go(bench, Script(ProviderError("Can't connect.", offline=True)), "open chrome")
    assert heard == "Google Chrome is open." and not record.error
    _, heard = await go(bench, None, "tell me a story")
    assert "need an AI provider" in heard


async def test_endless_tool_loops_stop(bench):
    record, _ = await go(bench, Script(*[[call("get_time")] for _ in range(40)]))
    assert "more steps" in record.error


def test_interrupted_turn_keeps_history_valid():
    record = TurnRecord(messages=[{"role": "user", "content": [say("x")]},
                                  {"role": "assistant", "content": [call("get_time")]}])
    record.seal()
    assert record.messages[2]["content"][0]["is_error"] and record.messages[-1]["role"] == "assistant"


def test_history_leaves_out_untrusted_text():
    part = {"type": "tool_result", "id": "1", "text": "private words", "untrusted": True}
    assert "private" not in json.dumps(history([{"messages": [{"role": "user", "content": [part]}]}]))


# Real provider code against a local stand-in server ------------------------------
def sse(events):
    return "".join(f"event: {e['type']}\ndata: {json.dumps(e)}\n\n" for e in events)


async def serve(handler):
    server = await asyncio.start_server(handler, "127.0.0.1", 0)
    return server, f"http://127.0.0.1:{server.sockets[0].getsockname()[1]}"


def responder(status, kind, body, seen):
    async def handle(reader, writer):
        head = await reader.readuntil(b"\r\n\r\n")
        length = int(next(line.split(b":")[1] for line in head.lower().split(b"\r\n") if b"content-length" in line))
        seen.append((head.decode(), json.loads(await reader.readexactly(length))))
        payload = body.encode()
        writer.write(f"HTTP/1.1 {status} X\r\ncontent-type: {kind}\r\ncontent-length: {len(payload)}\r\n"
                     "connection: close\r\n\r\n".encode() + payload)
        await writer.drain()
        writer.close()
    return handle


TOOLS = [{"name": "get_time", "description": "d", "input_schema": {"type": "object", "properties": {}}}]


async def collect(provider, messages):
    text, reply = "", None
    async for event in provider.stream(Prompt("sys", "ctx", messages, TOOLS)):
        if isinstance(event, TextDelta):
            text += event.text
        else:
            reply = event
    await provider.close()
    return text, reply


async def test_anthropic_streaming_and_tool_calls(monkeypatch):
    seen = []
    body = sse([
        {"type": "message_start", "message": {"id": "m", "type": "message", "role": "assistant", "content": [],
                                              "model": "claude", "stop_reason": None, "stop_sequence": None,
                                              "usage": {"input_tokens": 1, "output_tokens": 1}}},
        {"type": "content_block_start", "index": 0, "content_block": {"type": "text", "text": ""}},
        {"type": "content_block_delta", "index": 0, "delta": {"type": "text_delta", "text": "Checking. "}},
        {"type": "content_block_stop", "index": 0},
        {"type": "content_block_start", "index": 1,
         "content_block": {"type": "tool_use", "id": "t1", "name": "get_time", "input": {}}},
        {"type": "content_block_delta", "index": 1, "delta": {"type": "input_json_delta", "partial_json": "{}"}},
        {"type": "content_block_stop", "index": 1},
        {"type": "message_delta", "delta": {"stop_reason": "tool_use", "stop_sequence": None},
         "usage": {"output_tokens": 5}},
        {"type": "message_stop"},
    ])
    server, url = await serve(responder(200, "text/event-stream", body, seen))
    monkeypatch.setenv("ANTHROPIC_BASE_URL", url)
    async with server:
        text, reply = await collect(AnthropicProvider("k" * 20, "claude-x"), [
            {"role": "user", "content": [say("time?")]},
            {"role": "assistant", "content": [call("get_time")]},
            {"role": "user", "content": [{"type": "tool_result", "id": "c_get_time", "text": "{}", "is_error": False,
                                          "untrusted": True}]}])
    assert text == "Checking. " and reply.content[1] == {"type": "tool_call", "id": "t1", "name": "get_time", "args": {}}
    sent = seen[0][1]
    assert sent["messages"][1]["content"][0]["type"] == "tool_use"
    assert set(sent["messages"][2]["content"][0]) == {"type", "tool_use_id", "content", "is_error"}
    assert set(reply.raw[1]) <= {"type", "id", "name", "input", "caller"}


async def test_anthropic_bad_key_is_explained(monkeypatch):
    body = json.dumps({"type": "error", "error": {"type": "authentication_error", "message": "invalid"}})
    server, url = await serve(responder(401, "application/json", body, []))
    monkeypatch.setenv("ANTHROPIC_BASE_URL", url)
    async with server:
        with pytest.raises(ProviderError, match="rejected the API key"):
            await collect(AnthropicProvider("k" * 20, "claude-x"), [{"role": "user", "content": [say("x")]}])


async def test_openai_compatible_streaming(monkeypatch):
    chunks = [{"choices": [{"delta": {"content": "Hi. "}}]},
              {"choices": [{"delta": {"tool_calls": [{"index": 0, "id": "a", "function": {"name": "get_time",
                                                                                          "arguments": "{"}}]}}]},
              {"choices": [{"delta": {"tool_calls": [{"index": 0, "function": {"arguments": "}"}}]},
                            "finish_reason": "tool_calls"}]}]
    body = "".join(f"data: {json.dumps(c)}\n\n" for c in chunks) + "data: [DONE]\n\n"
    seen = []
    server, url = await serve(responder(200, "text/event-stream", body, seen))
    async with server:
        text, reply = await collect(OpenAICompatibleProvider("", "m", url), [{"role": "user", "content": [say("x")]}])
    assert text == "Hi. " and reply.content[-1]["args"] == {} and "authorization" not in seen[0][0].lower()


async def test_unreachable_server_counts_as_offline():
    with pytest.raises(ProviderError) as caught:
        await collect(OpenAICompatibleProvider("", "m", "http://127.0.0.1:9"), [])
    assert caught.value.offline




def gemini(url):
    provider = GeminiProvider("k", "gemini-x")
    provider.base_url = url
    return provider


async def test_gemini_signatures_survive_the_round_trip():
    signed = {"google": {"thought_signature": "SIG"}}
    chunk = {"choices": [{"delta": {"content": None, "tool_calls": [
        {"index": 0, "id": "a", "extra_content": signed, "function": {"name": "get_time", "arguments": "{}"}},
        {"index": 0, "id": "b", "function": {"name": "battery_status", "arguments": "{}"}}]}}]}
    seen = []
    server, url = await serve(responder(200, "text/event-stream", f"data: {json.dumps(chunk)}\n\n", seen))
    user = {"role": "user", "content": [say("x")]}
    async with server:
        _, reply = await collect(gemini(url), [user])
        assert [c["name"] for c in reply.content] == ["get_time", "battery_status"]
        results = [{"type": "tool_result", "id": c["id"], "text": "{}"} for c in reply.content]
        await collect(gemini(url), [user, {"role": "assistant", "content": reply.content},
                                    {"role": "user", "content": results}])
    assert "bearer k" in seen[0][0].lower()
    sent = seen[1][1]["messages"][2]
    assert sent["content"] == "" and sent["tool_calls"][0]["extra_content"] == signed
    assert "extra_content" not in sent["tool_calls"][1]


async def test_gemini_bad_key_is_explained():
    body = json.dumps([{"error": {"code": 400, "message": "API key not valid. Please pass a valid API key."}}])
    server, url = await serve(responder(400, "application/json", body, []))
    async with server:
        with pytest.raises(ProviderError, match="rejected the API key"):
            await collect(gemini(url), [{"role": "user", "content": [say("x")]}])


def test_schemas_use_only_widely_supported_parts(bench):
    text = json.dumps([simple_schema(s["input_schema"]) for s in bench.runner.schemas()])
    for risky in ("anyOf", "exclusiveMinimum", "additionalProperties", "maxLength", '[""', '"default"'):
        assert risky not in text
    search = next(s for s in bench.runner.schemas() if s["name"] == "search_files")
    assert simple_schema(search["input_schema"])["properties"]["modified_within_days"]["type"] == "number"
