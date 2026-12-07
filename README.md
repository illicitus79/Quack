# Quack

Quack is a local voice assistant for Windows. Talk to an Ollama model, hear its replies, and keep a notebook of saved notes and lists on your PC.

## Features

- **Hands-free chat.** A pause of about two seconds ends your turn. Quack resumes listening for conversation after the reply finishes.
- **Spoken replies.** With **Speak replies** on, Quack starts reading completed sentences while Ollama generates the rest. Select **Pause** and **Resume** to keep your place, or **Stop reply** to end narration. While a reply is active, the microphone listens for the spoken commands “pause,” “continue,” and “stop.” Say “Quack, stop” if speaker audio makes the shorter command hard to recognize.
- **Speaker echo.** If Quack's voice gets into the microphone, enable **Filter speaker echo for spoken reply controls** under **Settings → Setup options**. Quack uses a short in-memory playback reference and checks overlapping clips when the microphone keeps hearing speech. If your voice is still drowned out, lower **Reply volume (%)** in the same tab. Press **Esc** or click **Stop reply** to stop playback immediately.
- **Live reply text.** Quack shows completed sentences as they arrive, with spoken replies on or off. Turn off **Show reply text sentence by sentence** under **Settings → Setup options** to display only finished replies.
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
4. Choose **Hands-free**, speak, and pause to send your turn. Choose **Manual** or press **Esc** to stop automatic listening.

Quack connects to Ollama at `http://127.0.0.1:11434`. If Ollama is closed, Quack starts a local server for the session.

## Wake and sleep

Select **Wake mode**. Quack shows **Asleep** and checks spoken phrases locally. Say **“Hey Quack”** to wake it, or say **“Hey Quack, what time is it?”** as one turn. While awake, speak normally and pause to send each turn. Say **“Go to sleep”** on its own to return to **Asleep**. Use **Manual** or **Esc** to stop automatic listening. The two phrases are editable in **Settings → Wake & sleep**.

The microphone indicator shows when the mic is on, off, or paused between turns. In wake mode, **Asleep** means Quack is listening for the wake phrase.

Quack plays a short rising chime when it wakes and a falling chime when it goes to sleep. Enable **Play quiet music while awake** under **Settings → Wake & sleep** for a soft ambient loop between turns. The music defaults to off. Its separate volume control ranges from 1% to 5%, with 2% selected initially. Spoken replies use their normal volume.

While sleeping, Quack keeps the microphone active to detect your wake phrase. Other speech is dropped after local recognition before it reaches the conversation, notebook, or Ollama. This mode uses Whisper to recognize the words at the start of an utterance, so a short pause is needed to finish checking the wake phrase. Quack opens in manual mode each time.

**Strict wake detection** is on by default in **Settings → Wake & sleep**. It checks for the exact wake phrase at the start of speech without giving the phrase to Whisper as a hint. Turning it off makes the wake phrase more likely to be recognized in noise and can increase false wakes.

## Model & Audio Center

Open **Settings → Model & audio** to check Ollama, Whisper, and speech readiness together.

- **Ollama assistant.** Pick an installed local model. Use `ollama pull MODEL` to add another model, then choose **Refresh models**.
- **Whisper transcription.** Pick a downloaded model or use **Download model**. Tiny English is the lightweight default. Larger models take more memory and can slow down wake-phrase recognition. CPU is the default. CUDA requires a compatible NVIDIA GPU and CTranslate2's CUDA dependencies. **Test microphone** shows input levels from the Windows default microphone for three seconds without saving audio. [faster-whisper GPU setup](https://github.com/SYSTRAN/faster-whisper#gpu)
- **Piper speech.** Choose **Piper** for lightweight speech. Download voices from the picker, or put a Piper `.onnx` and its matching `.onnx.json` under `models/`.
- **Qwen expressive speech.** Select **Qwen3-TTS 1.7B CustomVoice** for emotion presets or a custom instruction such as “Speak with warm, gentle reassurance.” Select a speaker and device, then use **Install runtime** and **Download model**. The optional 0.6B model uses its speaker's default delivery. Qwen models require substantially more memory and can be slow on CPU. CUDA uses a separate PyTorch installation and requires a supported NVIDIA GPU and driver. [Qwen3-TTS model and voice instructions](https://huggingface.co/Qwen/Qwen3-TTS-12Hz-1.7B-CustomVoice)

For Qwen 1.7B, select **Automatic** under **Voice style** to choose a delivery for each completed sentence. Quack uses local text cues from the sentence, the current turn, and the preceding reply sentence. It keeps the selected speaker and uses a neutral delivery for unclear cues. Say “Say that again, slower” to hear the previous reply at a slower pace while **Automatic** and **Speak replies** are on. Choose any other voice style for a fixed delivery. Piper and Qwen 0.6B keep their current voice behavior.

**Preview voice** uses the voice settings currently shown in the form. **Apply settings** saves them for regular use. Quack shows the active setup step and model download bytes when reported. If setup fails, use **Retry**, **Open log**, or **Copy log**. Setup diagnostics are stored locally in `data/setup.log`, and errors during use in `data/quack.log`. Both exclude conversation and notebook contents.

Use **Settings → Setup options** to turn off automatic Ollama checks, detailed progress and retry, local logging, microphone tests, or voice previews individually. These choices are saved on this PC. Quack only opens a test microphone or loads a preview voice when you start that test. Your current chat, Whisper, and speech models stay selected until you change them.

For a CUDA Qwen voice, **Settings → Setup options** offers two independent performance controls. **Run Ollama on CPU when using a Qwen CUDA voice** frees GPU memory for speech synthesis. **Prepare one Qwen CUDA sentence ahead during playback** starts synthesizing the next complete sentence while the current one plays. Both options default to off, and the first Qwen reply still includes the cost of loading the voice.

On supported NVIDIA GPUs, **Install Qwen CUDA acceleration** adds a faster runtime to Quack's existing CUDA environment. Then select **Use accelerated Qwen CUDA synthesis** and apply. Acceleration keeps the same Qwen model, speaker, and voice instructions. The first utterance also initializes the CUDA graphs. Quack retries with standard synthesis if the accelerated runtime fails.

On an NVIDIA GPU, **Use the compressed 4-bit voice** runs a smaller copy of Qwen 1.7B that starts speaking sooner and leaves room for the chat model on the same GPU. It is off by default and needs a separately built engine. See [Compressed voice](docs/COMPRESSED_VOICE.md).

Settings are saved locally when you select **Apply settings**. Model downloads are explicit. Quack runs speech and transcription locally after setup.

## Reply speed

Quack records where the time goes in each spoken reply: your pause, transcription, the model writing each sentence, the voice synthesizing it, and any silence between sentences. Only numbers are saved, in `data/reply_speed.jsonl`. To see a report, run this in the project folder:

```powershell
.venv\Scripts\python.exe quack_timing.py
```

Turn on **Settings → Extras → Show reply timing in the conversation** to see a one-line summary after each reply. The recording follows the log switch under **Setup options**.

## Asking about your notebook

By default the chat model cannot see saved data. Turn on **Settings → Extras → Let the chat model read matching notebook entries** to ask questions such as “When do the bins go out?” Quack finds entries that share most of the question’s words, shows them under **From your notebook**, and passes only those to the model. It cannot change anything. Small models can add details that are not in the entry, so check the answer against what is shown.

## Tray, notifications and hotkey

These are off by default. Turn them on under **Settings → Extras**.

- **Keep running in the tray when closed.** Closing the window leaves a duck icon in the notification area, and reminders still appear. Click it to open Quack, or right-click it to quit. Hands-free and wake mode stop while the window is hidden, and the speech models are released until next used.
- **Start Quack when I sign in.** Adds Quack to your Windows startup programs.
- **Also show reminders as Windows notifications.** The reminder popup still appears.
- **Push-to-talk hotkey.** Press Ctrl+Alt+Space (editable) in any program to start talking, and again to send.

## Notebook commands

Say or type any of these in the main window.

| Action | Example |
| --- | --- |
| Save a note | “Take a note that the bins go out on Tuesday.” |
| Save a note under a topic | “Save a note under Travel: Pack a charger.” |
| List all notes by topic | “Show all my notes by topic.” / “Bring up my notes.” / “What are my notes?” |
| Read notes in a topic | “Show my notes under Travel.” |
| List saved topics | “Show my note topics.” |
| Find and read notes | “Is there any note related to point of sale?” / “What does my note about the bins say?” |
| File a matching note under a topic | “File my note about the bins under Home.” |
| Read a note | “Read my latest note.” |
| Read notes by date | “Show my notes from this week.” (also today, yesterday, last week, this month) |
| Change a note | “Change my note about the bins to say the bins go out on Monday.” then “Yes.” |
| Delete a note | “Delete my note about the bins.” / “Delete my latest note.” then “Yes.” |
| Create a named list | “Create a list called weekend errands.” |
| Rename a list | “Rename my weekend errands list to Saturday.” |
| Add a list item | “Add stamps to my weekend errands list.” |
| Edit or remove an item | “Rename stamps to postage on my weekend errands list.” / “Remove postage from my weekend errands list.” |
| Check off an item | “Check off stamps on my weekend errands list.” |
| Reopen an item | “Uncheck stamps on my weekend errands list.” |
| Clear checked items | “Clear checked items from my weekend errands list.” then “Yes.” |
| Read unchecked items | “What’s left on my weekend errands list?” |
| Read a list | “What’s on my weekend errands list?” |
| Find saved lists | “Show my lists.” |
| Add a task | “Add a task to book a hotel.” |
| Add a task with a deadline | “Add a task to send the form due Friday at 5 PM.” |
| Show tasks | “Show my tasks.” / “Show open tasks.” |
| Complete or reopen a task | “Mark task 2 done.” / “Reopen task 2.” |
| Delete a task | “Delete task 2.” then “Yes.” |
| Set a reminder | “Remind me in 20 minutes to check the laundry.” / “Set a reminder at 3.45 PM on coming Tuesday about my call.” |
| Use everyday times | “Remind me tomorrow to call mum.” / “…in half an hour…” / “…tonight at 8…” / “…on December 12…” |
| Repeat a reminder | “Remind me every Monday at 9 to water the plants.” (also every day, weekday, week or month) |
| Snooze | “Snooze.” / “Snooze reminder 1 for half an hour.” |
| View or cancel a reminder | “Show my reminders.” / “Cancel reminder 1.” |

Quack creates a topic when you name it for the first time. For a note without a specified topic, the selected local Ollama model suggests one. Older notes and notes without a suggestion appear under **Uncategorized**. Saved topics appear beneath **All notes** in the **Notes & lists** sidebar. Use **Search notes** to find notes by text or topic. In chat, Quack shows the matching saved text and reads it aloud when **Speak replies** is on.

When you dictate a note, Quack uses the selected local Ollama model to tidy the grammar and punctuation before saving. If cleanup is unavailable, Quack saves the transcript. The reply shows the saved note and reads it aloud when **Speak replies** is on. To save dictated wording as transcribed, turn off **Clean up dictated notes before saving** under **Settings → Setup options**.

Adding an item creates the named list if it does not exist. Commas separate multiple items, and a list with commas can end in “and” (“milk, eggs and bread”). Without commas the phrase stays one item. To have the chat model split such phrases, turn on **Settings → Extras → Split spoken list items with the chat model**. In **Notes & lists**, click a checkbox or select an item and choose **Check off** or **Uncheck**. Use **Manage list** to rename a list, edit the selected item, or confirm deletion. **Tasks** and **Reminders** have their own sections in the same window. Click a note to **Edit** or **Delete** it. Before Quack changes or deletes anything on request, it reads it back and waits for “yes”; any other reply keeps it.

Quack understands days (“tomorrow”, “Friday”, “next week”, “December 12”), parts of the day (“this evening”, “tonight at 8”) and durations (“in half an hour”). A day without a time uses 9 AM; change it under **Settings → Extras**. Say months by name rather than as numbers.

Reminders are alerts in your PC’s local time. A repeating reminder moves to its next time when you dismiss it, and **Cancel** ends the whole series. The popup can snooze for 10 minutes or an hour without changing the usual time. Quack displays them in a desktop popup while it is running, including when minimized. A reminder that becomes due while Quack is closed appears the next time you open it. Task deadlines help organize tasks. Set a reminder separately when you want a popup.

## Local data

After setup, transcription, chat, and speech playback run locally. Audio and the current chat transcript are kept in memory. If you turn on **Settings → Extras → Remember the conversation between sessions**, the last few messages are saved to `data/chat_history.json` until you select **New chat** or turn it off. Saved notes, lists, tasks, and reminders live in `data/notebook.sqlite3` and survive **New chat** and app restarts. When an update changes the notebook’s structure, Quack first copies it to `data/notebook.sqlite3.bak-v<number>`. Git ignores the notebook, downloaded speech models, and virtual environment.

## Tests

```powershell
.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
.venv\Scripts\python.exe -m pytest
```

The tests use temporary data and need no microphone, models, or Ollama. They briefly add a tray icon.

## Troubleshooting

- **Voice setup failed.** Run `& '.\Setup Quack.cmd'` from PowerShell in the project folder to see the error. Typed chat is available while speech setup is incomplete.
- **The microphone is quiet.** Check the input in **Settings → System → Sound** and allow desktop apps to use the microphone in **Settings → Privacy & security → Microphone**.
- **The model is missing.** Run `ollama pull granite3.1-moe:3b` with Ollama running, then try again.

Quack uses Tkinter for the desktop interface, faster-whisper for transcription, and Piper for speech synthesis. [faster-whisper](https://github.com/SYSTRAN/faster-whisper) · [Piper](https://github.com/OHF-Voice/piper1-gpl)
