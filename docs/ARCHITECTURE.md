# Architecture

```mermaid
flowchart LR
  UI["React window<br>sandboxed"] -- "10 named IPC calls" --> Shell["Electron shell<br>window, tray, keys"]
  Shell -- "starts, passes port + token + keys" --> Core
  UI -- "WebSocket on 127.0.0.1<br>origin + token checked" --> Core["Python assistant"]
  Core --> Voice["Voice<br>Silero, Whisper, Piper"]
  Core --> Agent["Agent loop"]
  Agent --> Provider["AI provider"]
  Agent --> Gate["Tool gate<br>validate, approve, run, record"]
  Gate --> Windows["Windows, files, web"]
```

## Where things are

| Folder | Contents |
| --- | --- |
| `desktop/` | Electron main process and preload bridge |
| `frontend/src/animations/` | The 3D core and the waveform |
| `frontend/src/hooks/useAssistant.ts` | All interface state and actions |
| `backend/suzaris/assistant.py` | Turns, speaking, approvals and reminders |
| `backend/suzaris/ai/` | Agent loop, providers, prompt, offline commands |
| `backend/suzaris/automation/` | Tool gate, tools, Windows adapter |
| `backend/suzaris/voice/` | Listening, wake phrase, recognition, speech |
| `backend/suzaris/file_manager/` | File index and document text |
| `backend/suzaris/security/` | Path rules |

The Python code sits in one `suzaris` package instead of loose folders, so names such as `ai` and `security` can't clash with other packages.

## A spoken request

1. The window captures the microphone with echo cancellation and streams 16 kHz audio to the backend.
2. Silero finds speech. Whisper transcribes it on the computer. Unless the microphone is already open for you, the text must start with "Hey SUZARIS" or it is dropped.
3. The agent sends the request, recent turns and tool list to the AI provider.
4. The provider asks for tools. The gate runs each one and returns what really happened, errors included. This repeats until there is an answer, up to 12 steps.
5. Text streams back. Each finished sentence is spoken while the rest is still being written.

No ready-made wake-word model knows the name SUZARIS. Whisper is given the name as a hint, and the match allows sound-alike spellings.

**Interrupting.** Speech during a reply lowers the volume at once. If the words match what SUZARIS is saying, it is an echo and the volume returns. Otherwise the reply stops and your words become the next request.

## Security model

The AI's output, file contents and web text are all treated as untrusted.

- **Tool gate** (`registry.py`). Every action, spoken or clicked, goes through `ToolRunner.run`. Arguments are validated, then code decides whether to ask. Approval text is written by code.
- **Risk levels.** `READ` never asks. `ACT` asks only if this request has already read outside text. `CONFIRM` always asks. A tool can also ask for specific arguments, such as opening an `.exe`.
- **Approvals.** Only an explicit yes counts. A spoken yes must be the whole answer and can't overlap SUZARIS's own voice.
- **History.** Text from files and web pages is left out of later requests and isn't saved.
- **Window.** Context isolation, sandbox, no Node, a strict content policy, no navigation, and microphone access for our own page only.
- **Backend.** Listens on 127.0.0.1, on a random port, with a new 256-bit token each run. Other web pages fail the origin check.
- **Keys.** Encrypted with Windows DPAPI, passed to the backend through its environment, never sent to the window.

Not covered: malware already running as your Windows user can read what you can read.

## Extending it

**A tool.** Add an `Args` class and a handler in `automation/tools.py`:

```python
class FlipArgs(Args):
    times: int = Field(1, ge=1, le=10)

@add("flip_coin", Risk.READ, FlipArgs, "Flip a coin", "Flip a coin one or more times.")
def flip_coin(a: FlipArgs) -> ToolResult:
    return ToolResult(f"I got {random.choices(['heads', 'tails'], k=a.times)}.")
```

Raise `AutomationError` with a speakable sentence when something fails. The AI sees the new tool automatically.

**An AI provider.** Subclass `Provider`, yield `TextDelta` then one `Reply`, and register it in `ai/providers.py` and `config.py`.

**A voice engine.** Subclass `Engine` in `voice/tts.py` and add it to `Speaker.engines`.
