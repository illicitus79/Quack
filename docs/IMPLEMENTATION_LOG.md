# Implementation log

Tracks the work from [IMPROVEMENTS.md](IMPROVEMENTS.md) on the `dev` branch. Each entry is added in the same commit as the change.

## Where things stand

All items in the plan are implemented on `dev`, plus two found during testing (B4, B5). Nothing has been pushed or merged.

**Still to check by hand, on both PCs:** a real microphone turn, hands-free and wake mode, spoken "stop" during a reply, the tray menu, the hotkey, and starting at sign-in. Then run the plan's release checklist on the N150.

**On the small PC:** every optional feature is off after updating. Leave **Let the chat model read matching notebook entries** off with `granite3.1-moe:3b`.

## Measurements

Main PC, default settings, original code against the finished branch. The N150 has not been measured.

| Measure | Before | After |
| --- | --- | --- |
| Start to window, existing notebook (median of 12) | 370 ms | 386 ms |
| Memory, idle window | 51–52 MB | 52 MB |
| Idle CPU (two 30 s runs) | 6.8–12.5 ms per second | 1.0–1.6 ms per second |

End to end with `granite3.1-moe:3b`, Whisper `tiny.en` on CPU and synthesized speech: notes, lists, reminders, delete with "yes", the time and a chat question all worked.

Upgrading a copy of the main PC's notebook (database version 0 to 2) left every existing value unchanged and wrote the backup.

## Test environment

- Main PC: Windows 11, RTX 3060 Ti 8 GB, Python 3.13 in `.venv`, Ollama 0.40.20.
- Chat models tried: `hermes3:8b` (daily model on the main PC), `granite3.1-moe:3b` (the small PC's model), `qwen3.5:4b` (installed, thinks by default).
- **Not covered here:** nothing has been run on the N150 itself. Use the release checklist in the plan before relying on it there.

## Status

| ID | Item | Status |
| --- | --- | --- |
| R3 | Automated tests | Done |
| B4 | Thinking models answer twice | Done |
| B5 | Note cleanup rewrites dictation | Done (new item) |
| R7 | Split quack.py | Done |
| R2 | Database schema versioning | Done |
| P3 | Prepare the database once | Done |
| R1 | Install new dependencies on update | Done |
| R5 | Launcher checks the selected models | Done |
| R6 | Isolate the virtual environment | Done |
| B1 | Time and date questions | Done |
| B3 | Capitalize typed notes | Done |
| P1 | Reduce idle wakeups | Done |
| P2 | Cheaper microphone level meter | **Reverted** (slowed spoken stop) |
| R4 | Only one running copy | Done |
| A3 | Respect OLLAMA_HOST | Done |
| N1 | Delete and edit notes and tasks | Done |
| B2 | Split spoken list items | Done |
| N2 | Understand more time phrases | Done |
| N4 | Note dates | Done |
| N5 | Clear checked items | Done |
| N3 | Repeating reminders and snooze | Done |
| R8 | Runtime error log | Done |
| U1 | Keep running in the tray | Done |
| U2 | Windows notifications for reminders | Done |
| U3 | Global push-to-talk hotkey | Done |
| A1 | Chat model reads the notebook | Done (off by default) |
| A2 | Keep chat history across restarts | Done (off by default) |
| FIX | Problems found reviewing my own changes | Fixed |
| FIX2 | Asking to see notes in other words | Fixed |
| T1 | Track reply speed | Done |
| V1 | Compressed voice, optional | Done |

## Decisions and notes

### R3. Automated tests

- Added `tests/` with pytest covering the planner, notebook commands, wake gate, reply commands, sentence splitting, expression cues and settings loading. No microphone, Ollama or models are needed.
- Written first, against the unchanged code (32 passed), so later items are checked against existing behavior.
- **Decision:** pytest lives in `requirements-dev.txt`, not `requirements.txt`. The small PC never needs it to run Quack. To run the tests: `.venv\Scripts\python.exe -m pip install -r requirements-dev.txt`, then `.venv\Scripts\python.exe -m pytest`.

### B4. Thinking models answer twice

- Chat requests now send `think: false`.
- Measured before: `qwen3.5:4b` used all 384 tokens thinking, returned nothing, and Quack generated the reply again. After: streaming reply test went from 5.1 s to 0.5 s.
- `hermes3:8b` and `granite3.1-moe:3b` do not think and accept the flag unchanged.
- **Decision:** thinking is always off rather than a setting. Quack's replies are short spoken answers with a 384-token budget, which leaves no room to reason.

### B5. Note cleanup rewrites dictation

- Added `quack_note_check.py`; the model's tidied note is used only when it is faithful to the dictation.
- Re-run on `granite3.1-moe:3b`: all rewrites are now rejected and its genuine grammar fixes are kept.
- **Decision:** the check is strict. A good edit is sometimes refused, and the cost is only that the note keeps your exact words. A wrong note is worse than an untidy one.

### R7. Split quack.py

- `NotebookWindow` moved to `quack_notebook_window.py` and `ReminderAlert` to `quack_reminder_alert.py`, unchanged. `quack.py` went from 1,286 to 955 lines.
- Added `tests/test_gui.py`, which opens every notebook view and the reminder popup against temporary data.
- **Decision:** done before the feature work rather than last, so new notebook and reminder features go straight into the smaller files.

### R2. Database schema versioning

- Added `quack_database.py`: the version is in `PRAGMA user_version`, migrations run in a transaction, and the database is copied to `notebook.sqlite3.bak-v<old>` before an upgrade.
- A database from a newer Quack is left unchanged and Quack shows a notice.
- **Decision:** migrations are an append-only tuple in code, with no migration framework or package. Note dates (N4) and repeating reminders (N3) each add their own entry.

### P3. Prepare the database once

- The schema now runs once per start instead of on every database call.
- Measured on the main PC: one reminder check went from 1.43 ms to 0.55 ms.
- Done in the same commit as R2 because both change the same connect path.

### R1. Install new dependencies on update

- `quack_launch.py` stores a fingerprint of `requirements.txt` inside `.venv`. `Start Quack.cmd` installs again when it differs.
- Without internet, packages already satisfied still pass. If an install fails, Quack opens anyway and retries next start.
- The first start after this update runs one quick `pip install` on each PC.
- Also: the launcher now calls `Setup Quack.cmd` by full path, which failed in shells that do not search the current folder.

### R5. Launcher checks the selected models

- The launcher now checks the models saved in Settings.
- **Decision (differs slightly from the plan):** it is satisfied if either the selected models or the defaults are ready. Setup only downloads the defaults, so rerunning it for a missing Qwen model would not help.

### R6. Isolate the virtual environment

- New environments no longer use `--system-site-packages`.
- Existing environments are left as they are. The main PC's `.venv` is already isolated (it is Python 3.13, not 3.12). To rebuild the small PC's, delete `.venv` and run `Start Quack.cmd` while online. This is optional.
- **Added:** setup falls back to `python` when the `py` launcher is missing, as it is on the main PC.

### B1. Time and date questions

- Added `quack_clock.py`: time, date and weekday questions are answered from the PC clock, with no model call.
- Other date-related questions ("Is it the weekend yet?") now send today's date with that one message.
- **Decision (differs from the plan):** the date is *not* in the system prompt. Tested there, `hermes3` announced the date in greetings. Parentheses around it confused granite. A plain sentence before the question worked on both and keeps Ollama's cache.
- **Limitation:** neither model counts days reliably. "How many days until Christmas?" gave 15, 21 and 45 in tests (correct: 18), so counting questions do not get the date and the model should say it cannot tell.

### B3. Capitalize typed notes

- Notes are saved with a capital first letter. Words with their own capitals (iPhone, eBay) are left alone. No model call.

### P1. Reduce idle wakeups

- The window polls every 40 ms only while recording, listening or replying, and every 250 ms when idle.
- The reminder thread sleeps until the next reminder is due (60 s at most) and wakes at once when one changes.
- Measured on the main PC: idle CPU fell from 2.86 to 0.52 ms per second.

### P2. Cheaper microphone level meter

**Reverted after you reported that "stop" no longer worked promptly.** With other threads busy, as during a spoken reply, the NumPy version stalled the audio callback for up to 62 ms at the 95th percentile (1136-sample blocks), against 0.17 ms for the original. I had only measured it idle. The original code is back. The note below is what was originally done.

- The level is computed with NumPy, with the same result.
- Measured on the main PC: 25.2 to 2.3 microseconds per audio block.

### R4. Only one running copy

- A second launch now brings the open window to the front and exits.
- Uses a named Windows mutex and event through `ctypes`, with no new package.

### A3. Respect OLLAMA_HOST

- Quack uses `OLLAMA_HOST` when set and `127.0.0.1:11434` otherwise. A `0.0.0.0` listen address is treated as this PC.
- A server on another machine is never started locally. Pointing the small PC at the main PC's Ollama is now possible, but your messages then travel over your network.

### N1. Delete and edit notes and tasks

- Voice and typed commands: delete a note (by phrase or latest), change a note, delete a task, delete a reminder.
- Notes & lists window: click a note to edit or delete it; Tasks now has a Delete button.
- **Decision:** a spoken "yes" confirms, instead of undo or a trash can. Whisper can mishear, so Quack reads the note back first. This also avoids a schema change that an older Quack would misread (it would show "deleted" notes again).
- **Decision:** cancelling a reminder needs no confirmation, as before.
- **Seen, not changed (existing behavior):** "Add note paper to my shopping list" saves a note, and "Add task manager to my apps list" adds a task. Add such items in the window.

### B2. Split spoken list items

- "milk, eggs and bread" now saves three items. Known pairs such as "salt and pepper" stay together.
- Optional model split for phrases without commas, in the new **Settings → Extras** tab, off by default.
- The model's answer is used only if every word survives in order and no known pair is broken.
- Live check, 8 phrases on each model: 15 of 16 correct. Granite split "fish and chips" (rejected by the check, kept whole); `hermes3` split "strawberry jam" in two.
- **Decision:** new optional switches go in an **Extras** tab because Setup options is full.

### N2. Understand more time phrases

- Days without a time, "half an hour", "an hour and a half", morning/afternoon/evening/tonight, "next week" and month names now work. The default time (9 AM) is in **Settings → Extras**.
- **Decision:** numeric dates (12/12) are refused with a message, because day/month order is ambiguous. Month names only.
- **Decision:** "tonight" said after 8 PM means an hour from now instead of failing.
- **Decision:** a day with no time is not treated as a deadline after words such as *from, for, about, last, every*, so "review the report from Monday" stays a plain task.
- **Behavior change:** "Add a task to send the form on Friday" now gets a 9 AM Friday deadline. Before, it was a task with no deadline.

### N4. Note dates

- Migration 1 adds `notes.created_at`. Older notes stay undated.
- The window shows each note's date, and notes can be read by today, yesterday, this week, last week or this month.
- The first start after updating backs up the notebook to `notebook.sqlite3.bak-v0`. The previous version of Quack can still use the upgraded notebook (tested).

### N5. Clear checked items

- By voice or text (with a "yes"), and in **Manage list → Clear checked items**.

### N3. Repeating reminders and snooze

- Migration 2 adds `reminders.repeat`. Daily, weekdays, weekly and monthly, by voice, text or the window.
- Snooze buttons in the popup, and "snooze" by voice (10 minutes unless you say otherwise).
- **Decision:** the time of day is stored in the repeat rule, so a snooze never shifts later occurrences. A monthly reminder on the 31st uses the last day of shorter months.
- **Note:** if you move the notebook back to the previous Quack, dismissing a repeating reminder there ends the series.
- Tasks do not repeat; "every Monday" in a task stays part of its text.

### R8. Runtime error log

- Errors are written to `data/quack.log` (256 KB, one backup), including ones that were silent before because the app has no console.
- **Decision:** the error message is logged only for system errors (Ollama, files, database). Other errors log their type and code location, because their message could quote your text.
- Controlled by the existing log switch under **Settings → Setup options**.

### U1. Keep running in the tray

- Tray icon (click to open, right-click to quit) and **Start Quack when I sign in**. Both off by default.
- **Decision:** built on Windows APIs (`quack_shell.py`) instead of `pystray` and Pillow, so nothing new is installed on either PC.
- **Decision:** hiding to the tray stops hands-free and wake mode and releases the speech models. A microphone that is on without a visible window is a surprise I did not want to ship.
- **Decision:** sign-in startup uses your account's registry `Run` entry rather than a Startup folder shortcut (simpler, same effect). Starting this way skips the `.cmd` package check; launch with `Start Quack.cmd` once after updates that add packages.

### U2. Windows notifications for reminders

- Optional notification alongside the popup, sent from the tray icon. Windows' Do Not Disturb can hide it, so the popup remains.

### U3. Global push-to-talk hotkey

- Ctrl+Alt+Space by default, editable, off by default. Press to talk, press again to send. Quack's window comes forward so you can see the microphone is on.
- Hotkeys without Ctrl, Alt or Win are refused, except F-keys.
- U1 to U3 are one commit because they share one thread and the same settings code.
- **Not tested by hand:** tray menu clicks, a real sign-in, and a real hotkey recording. The events behind them are tested.

### A1. Chat model reads the notebook

- Optional. Matching entries are found locally, shown on screen, and passed to the model with that question only.
- **Decision:** context lookup, not Ollama tool calls. All your models list tool support, but a 3B model that picks the wrong tool could change data, and a second model call per turn is slow on the N150. Everything stays read-only.
- **Decision:** an entry is attached only if it shares at least two thirds of the question's key words.
- **Warning from live tests:** `granite3.1-moe:3b` invented details ("next Tuesday" for an appointment that was not there; a sticker on the fridge). `hermes3:8b` was accurate. **I recommend leaving this off on the small PC.**
- Latency on the N150 is not measured.

### A2. Keep chat history across restarts

- The last eight messages are saved after each reply, shown again at the next start, and removed by **New chat** or by turning the setting off.
- **Decision:** the restored messages are shown on screen, so the model never remembers something you cannot see.

### FIX. Problems found reviewing my own changes

Each was reproduced with a failing test first (`tests/test_regressions.py`, `tests/test_gui.py`).

- "Remind me to take daily vitamins at 9" read "daily" as a repeat and failed. Adverbs now count only when used as a time.
- A task mentioning a past time ("what I started this morning") was refused. It is now saved as written.
- Hiding to the tray during a spoken reply left the reply-command microphone on. It now closes.

### FIX2. Asking to see notes in other words

- Reported by you: "Can you bring out all my notes?" went to the chat model, which said it had no access.
- "Bring up/out", "pull out", "display", "let me see", "can I see", "I want to see" and "what are my notes" now work for notes, and most of them for lists and tasks.
- **Decision:** the new wordings need "my/the" or "notes", so "give me a packing list" and "notes on photosynthesis" still go to the chat model.

### T1. Track reply speed

- Requested by you. Each spoken reply is timed stage by stage and sentence by sentence; `python quack_timing.py` reports it.
- Ollama's own counters give the writing speed. The voice process reports model loading separately, so a first-use load is not mistaken for slow synthesis.
- **Decision:** recording follows the existing log switch (numbers only, no words, negligible cost). The on-screen line is a new Extras option, off by default.
- **Not yet measured with your voice setup:** your open Quack was holding the GPU, so the numbers will come from your own replies.

### V1. Compressed voice

Requested by you after listening to the trial samples. Optional and off by default. [How to turn it on](COMPRESSED_VOICE.md).

- **Why:** the standard Qwen voice and `hermes3:8b` do not fit on the 8 GB GPU together, so chat ran on the CPU at about 7 tokens per second.
- **Decision:** one switch. While the compressed voice works, chat uses the GPU. If it fails, Quack goes back to the standard voice with chat on the CPU.
- **Decision:** models load on the wake phrase and unload on the sleep phrase.
- **Decision:** 4-bit only. The 8-bit copy spilled out of GPU memory; one reply took over 6 minutes.
- **Decision:** the engine and models live outside the project (`F:\QuackVoice`), because the engine is built by hand.
- **Found while building:** loading the engine hangs on Windows while a thread waits on a standard input pipe. The voice process moves the pipe first.
- Two related fixes, which also apply to the standard voice: stopping a reply no longer reloads the model, and long notebook answers are read a line at a time.

Measured on the main PC through the app, with silent playback and no microphone:

| Measure | Result |
| --- | --- |
| Question sent to first sound, models loaded | 1.0 s (chat), 0.3 s (notebook) |
| Question asked while waking | 4.3 s |
| Silence between sentences | none |
| Stop to end of reply | 0.06 s |
| GPU memory in use while awake | 7.8 of 8.0 GB |

**Not tested by hand:** real speakers and microphone, so also spoken "stop" and the echo filter with streamed audio.
