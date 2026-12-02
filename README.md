# Quack

Quack is a local voice assistant for Windows. Talk to an Ollama model, hear its replies, and keep a notebook of saved notes and lists on your PC.

## Features

- **Hands-free chat.** A pause of about two seconds ends your turn. Quack pauses the microphone while preparing and speaking its reply, then resumes listening.
- **Push-to-talk and typed chat.** Click Talk twice to start and send, hold and release it, or type a message. Spoken replies can be switched off.
- **Persistent notes and lists.** Save, find, and read entries by voice or text. Browse them in the **Notes & lists** window.

## Requirements

- 64-bit Windows and Python 3.12 with the `py` launcher. [Python for Windows](https://www.python.org/downloads/windows/)
- Ollama for Windows. Quack uses `granite3.1-moe:3b` for chat. [Ollama for Windows](https://ollama.com/download/windows)
- A microphone and audio output for voice chat. The bundled speech setup is for English.

## Quick start

1. Clone or download this repository and open the project folder.
2. Start Ollama, then download the chat model in PowerShell.

   ```powershell
   ollama pull granite3.1-moe:3b
   ```

3. Double-click **Start Quack.cmd**. The first launch needs an internet connection to install the Python speech dependencies and download the Whisper model and Piper voice.
4. Choose **Start hands-free**, speak, and pause to send your turn. Choose **Stop hands-free** or press **Esc** to stop listening.

Quack connects to Ollama at `http://127.0.0.1:11434`. If Ollama is closed, Quack starts a local server for the session.

## Notebook commands

Say or type any of these in the main window.

| Action | Example |
| --- | --- |
| Save a note | “Take a note that the bins go out on Tuesday.” |
| Search notes | “Find my notes about the bins.” |
| Read a note | “Read my latest note.” |
| Create a named list | “Create a list called weekend errands.” |
| Add a list item | “Add stamps to my weekend errands list.” |
| Read a list | “What’s on my weekend errands list?” |
| Find saved lists | “Show my lists.” |

Adding an item creates the named list if it does not exist. In typed commands, commas separate multiple items. The **Notes & lists** window shows all saved notes and list items.

## Local data

After setup, transcription, chat, and speech playback run locally. Audio and the current chat transcript are kept in memory. Saved notes and lists live in `data/notebook.sqlite3` and survive **New chat** and app restarts. Git ignores the notebook, downloaded speech models, and virtual environment.

## Troubleshooting

- **Voice setup failed.** Run `& '.\Setup Quack.cmd'` from PowerShell in the project folder to see the error. Typed chat is available while speech setup is incomplete.
- **The microphone is quiet.** Check the input in **Settings → System → Sound** and allow desktop apps to use the microphone in **Settings → Privacy & security → Microphone**.
- **The model is missing.** Run `ollama pull granite3.1-moe:3b` with Ollama running, then try again.

Quack uses Tkinter for the desktop interface, faster-whisper for transcription, and Piper for speech synthesis. [faster-whisper](https://github.com/SYSTRAN/faster-whisper) · [Piper](https://github.com/OHF-Voice/piper1-gpl)
