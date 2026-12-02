# Quack

Quack is a local voice assistant for Windows. Talk to an Ollama model, hear its replies, and keep a notebook of saved notes and lists on your PC.

## Features

- **Hands-free chat.** A pause of about two seconds ends your turn. Quack pauses the microphone while preparing and speaking its reply, then resumes listening.
- **Wake mode.** Say a wake phrase to begin a hands-free conversation and a sleep phrase to return to waiting for the next wake phrase.
- **Push-to-talk and typed chat.** Click Talk twice to start and send, hold and release it, or type a message. Spoken replies can be switched off.
- **Persistent notes and lists.** Save, find, and read entries by voice or text. Browse them in the **Notes & lists** window.
- **Selectable models.** Choose an installed Ollama assistant, a Whisper transcription model, and a Piper or Qwen speech voice in **Settings**.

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

## Wake and sleep

Select **Start wake mode**. The app starts in **Sleeping** and checks spoken phrases locally. Say **“Hey Quack”** to wake it, or say **“Hey Quack, what time is it?”** as one turn. While awake, speak normally and pause to send each turn. Say **“Go to sleep”** on its own to return to **Sleeping**. Use **Stop wake mode** or **Esc** to switch off the listening mode. The two phrases are editable in **Settings → Wake & sleep**.

While sleeping, Quack keeps the microphone active to detect your wake phrase. Other speech is dropped after local recognition before it reaches the conversation, notebook, or Ollama. This mode uses Whisper to recognize the words at the start of an utterance, so a short pause is needed to finish checking the wake phrase. Quack opens in manual mode each time.

## Model and voice settings

- **Ollama assistant.** Pick one of the local models listed in **Settings → Assistant & microphone**. Use `ollama pull MODEL` for another Ollama model, then refresh the picker.
- **Whisper transcription.** Pick a downloaded model or use **Download Whisper model**. Tiny English is the lightweight default. Larger models take more memory and can slow down wake-phrase recognition. CPU is the default. CUDA requires a compatible NVIDIA GPU and CTranslate2's CUDA dependencies. [faster-whisper GPU setup](https://github.com/SYSTRAN/faster-whisper#gpu)
- **Piper speech.** Choose a voice in **Settings → Voice & expression**. Piper is the lightweight default. You can download more voices from the picker, or place a Piper `.onnx` and its matching `.onnx.json` under `models/` to have Quack discover them.
- **Qwen expressive speech.** Select **Qwen3-TTS 1.7B CustomVoice** for emotion presets or a custom instruction such as “Speak with warm, gentle reassurance.” Select a speaker and device, use **Install Qwen runtime** and **Download Qwen model**, then apply. The optional 0.6B model uses its speaker's default delivery. Qwen models require substantially more memory and can be slow on CPU. CUDA uses a separate PyTorch installation and requires a supported NVIDIA GPU and driver. [Qwen3-TTS model and voice instructions](https://huggingface.co/Qwen/Qwen3-TTS-12Hz-1.7B-CustomVoice)

Settings are saved locally when you select **Apply settings**. Model downloads are explicit. Quack runs speech and transcription locally after setup.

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
