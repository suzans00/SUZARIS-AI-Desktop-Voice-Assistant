# SUZARIS

**Your Computer. Your Voice.** A voice assistant for Windows that opens your apps, finds your files, answers questions and talks back.

![Home screen](docs/images/home_light.png)

| Listening | Speaking, dark theme |
| --- | --- |
| ![Listening](docs/images/listening.png) | ![Speaking](docs/images/speaking_dark.png) |

## Install

You need Windows 10 or 11, [Node.js 22](https://nodejs.org), [Python 3.11 to 3.13](https://www.python.org/downloads/) and about 3 GB of free space.

```
npm install
npm run setup
npm run check
npm start
```

`npm run check` tries each part on your computer and names anything that isn't working.

The first start downloads the speech recognition model (about 150 MB) and the voice (about 65 MB). After that, listening and speaking work offline.

### Add an AI key

Open **Settings**, paste an Anthropic API key from [platform.claude.com](https://platform.claude.com) and press **Save**. It is encrypted with your Windows account. You can also put it in `.env` as `ANTHROPIC_API_KEY`.

**Free option:** choose **Google Gemini (free tier)** and paste a key from [aistudio.google.com/apikey](https://aistudio.google.com/apikey). No card is needed. Google may use free-tier requests, including the text of files you ask about, to improve its products.

To use OpenAI, Ollama or LM Studio, choose **OpenAI-compatible** and enter the server address and model. The model must support tool calling.

Without a key, everyday commands still work ("open Notepad", "find my latest PDF", "remind me to call Sam in 20 minutes"). Conversation does not.

## Things to say

- "Hey SUZARIS, open Visual Studio Code."
- "Find my Python project." / "Search for my latest PDF."
- "Explain the file I just opened."
- "Create a folder called Reports on my desktop, then move the budget file into it."
- "Tidy up my Downloads folder." / "Undo that."
- "What's the weather in Kathmandu?" / "How is my computer doing?"
- "Remember that I prefer short answers."

Talk over it to interrupt. Say "stop" to end a reply. Press **Ctrl + Shift + Space** to talk from any app.

## What it won't do on its own

The AI can only choose from a fixed list of tools. These rules are enforced in code, so nothing the AI says can change them:

- Deleting, tidying folders, running programs, shutting down, and reading the clipboard or screen always ask you first. No answer means no.
- System commands come from a fixed list. There is no way to run a command the AI writes.
- Deleted items go to the Recycle Bin. Moves and renames never overwrite, and can be undone.
- Files that look like passwords or keys are never read. System folders are never changed.
- After it reads a file, web article or the clipboard, any action in that same request needs your approval, in case the text contains hidden instructions.

[docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) explains how this works.

## What leaves your computer

| Goes out | To | When |
| --- | --- | --- |
| Your request, recent conversation, tool results and the text of files you ask about | Your AI provider | When you talk to it with a key set |
| A city name | Open-Meteo | Weather questions |
| A topic | Wikipedia | Look-ups |
| Reply text | Microsoft | Only if you choose the online voices |

Microphone audio, the file index and your notes stay on the computer. Notes and searches reach the AI provider only when you ask about them.

## Develop

| Command | What it does |
| --- | --- |
| `npm run dev` | The app with live reload |
| `npm test` | Backend and interface tests |
| `npm run test:voice` | Real speech in, real speech out |
| `npm run dist` | Windows installer, in `release/` |

The GitHub workflow in `.github/workflows/windows.yml` runs all of these on Windows and attaches the installer to each run.

The installer isn't code signed, so Windows SmartScreen warns on first run until you sign it with your own certificate.

## Known limits

- The wake phrase works while SUZARIS is running, including from the tray. It can't wake a closed app.
- File search skips the Windows folder, AppData and dependency folders such as `node_modules`.
- Text inside documents is searched only in Desktop, Documents, Downloads, Pictures, Music and Videos. Scanned PDFs have no text to search.
- "Closing" an app does the same as its X button, so an app with unsaved work may stay open and ask you.

## Licence

The code is MIT. Speech uses [faster-whisper](https://github.com/SYSTRAN/faster-whisper), [sherpa-onnx](https://github.com/k2-fsa/sherpa-onnx) and Piper voices. Each voice has its own terms in the `MODEL_CARD` file that downloads with it, and the voices include espeak-ng data (GPL). Check these before you sell or redistribute the app with voices bundled.
