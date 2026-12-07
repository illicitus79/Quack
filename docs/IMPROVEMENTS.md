# Quack improvement plan

This document lists improvements to Quack found in a full review of the code in December 2026, ranked by value. Each item names the problem, where it is in the code, the proposed change, and how it would affect the small PC.

Quack runs on two machines:

| Machine | Hardware | Role |
| --- | --- | --- |
| Main PC | NVIDIA RTX 3060 Ti 8 GB. Chat `hermes3:8b`, Whisper `tiny.en` on CUDA, Qwen3-TTS 1.7B voice | Development, Qwen CUDA voices |
| Small PC | Intel N150 (4 cores, integrated graphics, no CUDA), 12 GB RAM. Chat `granite3.1-moe:3b` | Everyday use on CPU only |

Progress is tracked in [IMPLEMENTATION_LOG.md](IMPLEMENTATION_LOG.md).

**No change may make the small PC slower, heavier, or break it after an update.** The ground rules below apply to every item in this plan.

## Ground rules for the small PC

1. **The default experience stays as light as it is today.** The small PC uses the defaults: `granite3.1-moe:3b` on CPU, Whisper `tiny.en` on CPU, Piper `en_US-lessac-low`, and the 2048-token chat context. No improvement may change these defaults.
2. **Anything that adds memory, CPU time, or an extra model call ships off by default.** It gets a switch under **Settings → Setup options**, like the existing Qwen CUDA options. The small PC keeps its current behavior unless the switch is turned on there.
3. **No extra Ollama calls on the normal reply path.** On the N150, each extra call to the chat model adds noticeable delay to a turn. Wherever possible, handle requests with local code (regex or arithmetic) first, and call the model only as an opt-in fallback, with a timeout.
4. **Keep Ollama's prompt cache intact.** Ollama reuses the processed start of a conversation when the system prompt and history are unchanged. Text that changes every turn, such as the current time, must not be placed at the start of the system prompt, or the whole history is processed again on every turn. That costs little on the GPU machine and a lot on the N150.
5. **Updates must never fail on import.** `Start Quack.cmd` only runs `pip install` when speech is not ready ([Start Quack.cmd:5](../Start%20Quack.cmd#L5)), so a new package added to `requirements.txt` is **not installed** on an existing machine. If `quack.py` imports it, Quack does not open. See [R1](#r1-new-dependencies-are-not-installed-on-existing-machines). Until R1 is fixed, new packages must be optional and imported inside the function that uses them, with a fallback when missing.
6. **New packages must have Windows wheels for Python 3.12.** Setup installs with `--only-binary=:all:`. A package that needs a compiler fails to install.
7. **Database changes are additive and forward-only.** Each machine has its own `data/notebook.sqlite3`. A schema change adds tables or columns that are nullable or have a default, so the previous version of Quack can still read and write the database if one machine updates later than the other. Existing migrations are never edited. Fixes go in a new migration. See [R2](#r2-the-database-has-no-schema-versioning).
8. **New settings need safe defaults.** `load_settings` ignores unknown keys and wrong types ([quack_config.py:87](../quack_config.py#L87)), so new fields are safe to add. Each new field must default to today's behavior.
9. **Check on the small PC before merging.** Use the [release checklist](#release-checklist-for-the-small-pc) at the end of this document.

## Summary

Effort: **S** is under a day, **M** is one to three days, **L** is more than three days.
Small-PC impact: **Lighter** means the small PC gets faster or uses less, **None** means no measurable change, **Opt-in** means a cost that applies only when the switch is turned on.

| ID | Improvement | Effort | Small-PC impact | Default |
| --- | --- | --- | --- | --- |
| [B1](#b1-what-time-is-it-gets-a-made-up-answer) | Answer time and date questions locally | S | Lighter | On |
| [B2](#b2-spoken-lists-merge-into-one-item) | Split spoken list items correctly | S–M | None (opt-in fallback) | On, model fallback off |
| [B3](#b3-typed-notes-keep-a-lowercase-start) | Capitalize typed notes | S | None | On |
| [B4](#b4-thinking-models-answer-twice) | Stop thinking models from answering twice | S | Lighter | On |
| [B5](#b5-the-small-model-rewrites-dictated-notes) | Stop note cleanup from rewriting dictation | S | None | On |
| [N1](#n1-delete-and-edit-notes-and-tasks) | Delete and edit notes and tasks | M | None | On |
| [N2](#n2-understand-more-time-phrases) | Understand more time phrases | M | None | On |
| [N3](#n3-repeating-reminders-and-snooze) | Repeating reminders and snooze | M | None | On |
| [N4](#n4-note-dates) | Note dates | S | None | On |
| [N5](#n5-clear-checked-items) | Clear checked items from a list | S | None | On |
| [A1](#a1-let-the-chat-model-read-the-notebook) | Let the chat model read the notebook | L | Opt-in | Off |
| [A2](#a2-keep-chat-history-across-restarts) | Keep chat history across restarts | S | None | Off |
| [A3](#a3-respect-ollama_host) | Respect `OLLAMA_HOST` | S | None | On |
| [P1](#p1-reduce-idle-wakeups) | Reduce idle wakeups | S | Lighter | On |
| [P2](#p2-cheaper-microphone-level-meter) | Cheaper microphone level meter | S | Lighter | On |
| [P3](#p3-open-the-database-once) | Prepare the database once | S | Lighter | On |
| [R1](#r1-new-dependencies-are-not-installed-on-existing-machines) | Install new dependencies on update | S | None | On |
| [R2](#r2-the-database-has-no-schema-versioning) | Database schema versioning | S | None | On |
| [R3](#r3-there-are-no-tests) | Automated tests | M | None | — |
| [R4](#r4-two-copies-of-quack-can-run-at-once) | Allow only one running copy | S | None | On |
| [R5](#r5-the-launcher-checks-readiness-with-default-settings) | Fix the launcher readiness check | S | None | On |
| [R6](#r6-the-virtual-environment-sees-global-packages) | Isolate the virtual environment | S | None | On |
| [R7](#r7-split-quackpy) | Split `quack.py` | M | None | — |
| [R8](#r8-runtime-error-log) | Runtime error log | S | None | On |
| [U1](#u1-keep-running-in-the-tray) | Keep running in the tray, start at sign-in | M | Opt-in | Off |
| [U2](#u2-windows-notifications-for-reminders) | Windows notifications for reminders | S | None | Off |
| [U3](#u3-global-push-to-talk-hotkey) | Global push-to-talk hotkey | S | None | Off |

---

## 1. Bugs

All three were reproduced. See the [appendix](#appendix-reproduced-results).

### B1. "What time is it?" gets a made-up answer

**Problem.** The README uses "Hey Quack, what time is it?" as its example wake request. No local command handles it, so it goes to Ollama. The system prompt ([quack_chat.py:17](../quack_chat.py#L17)) does not include the date or time, so the model guesses.

**Proposal.** Answer time, date, and weekday questions in local code before the notebook and the chat model. For example: "What time is it?", "What's the date?", "What day is it today?". Use the PC's local time and the same format as `format_when`.

Optionally, add **today's date only** (not the time) at the **end** of the system prompt so the model can answer questions such as "How many days until Friday?" The date changes once a day, so Ollama's prompt cache is lost only once a day ([rule 4](#ground-rules-for-the-small-pc)).

**Small PC.** Lighter: these questions skip the model completely.

### B2. Spoken lists merge into one item

**Problem.** "Add milk, eggs and bread to my shopping list" saves `milk` and `eggs and bread`. The split at [quack_notebook.py:435](../quack_notebook.py#L435) only breaks on commas. Whisper often leaves commas out of short phrases, so "add milk eggs and bread" saves one item.

**Proposal.**

1. Locally, split on commas and on a final "and" when the phrase already contains a comma ("milk, eggs and bread" → three items).
2. With no commas, keep the phrase as one item, as today. Items such as "salt and pepper" or "fish and chips" then stay intact.
3. Optional fallback, **off by default**: **Split spoken list items with the chat model**. It sends only phrases without commas that contain "and", with the same JSON-schema call that note cleanup uses, a short `num_predict`, and a timeout. If the call fails, the phrase is saved as one item.

**Small PC.** None by default. The fallback adds one short model call only when enabled.

### B3. Typed notes keep a lowercase start

**Problem.** "Take a note that the bins go out on Tuesday" saves "the bins go out on Tuesday." Only dictated notes go through model cleanup.

**Proposal.** Capitalize the first letter locally before saving. Do not change the rest of the text. Do not route typed notes through the model.

**Small PC.** None.

### B4. Thinking models answer twice

**Problem.** `qwen3.5` models think by default and Quack does not turn that off for chat. Measured with `qwen3.5:4b`: all 384 reply tokens went to hidden thinking, the answer came back empty, and Quack generated the reply a second time through its length-limit recovery.

**Proposal.** Send `think: false` with chat requests, as note cleanup already does. Models without thinking accept it.

**Small PC.** None for `granite3.1-moe:3b`, which does not think. Lighter if a thinking model is ever selected there.

### B5. The small model rewrites dictated notes

**Problem.** Found while testing `granite3.1-moe:3b`: note cleanup saved "the bins go out on Tuesday" as "The bins will be emptied on Tuesday", reworded "ask Priya whether…" to "Inquire Priya about…", and once appended "Existing topics: Home, Travel." to the note. The existing check only compared numbers and AM/PM.

**Proposal.** Accept the model's text only if it adds no new content words, drops at most one, and keeps every negation. Otherwise save the transcript.

**Small PC.** None. The check is a few lines of local code, with no extra model call.

---

## 2. Notebook features

### N1. Delete and edit notes and tasks

**Problem.** Notes can only be added. The notes view is plain text with no actions ([quack.py:1101](../quack.py#L1101)). The Tasks view hides the Remove button ([quack.py:1133](../quack.py#L1133)). "Delete my note about the bins" and "Delete task 1" both go to the chat model, which cannot act on them.

**Proposal.**

- **Voice and text:** "Delete my note about the bins", "Edit my note about the bins to say…", "Delete task 2", "Delete my latest note". Reuse the single-match rule of `file_note`: if more than one note matches, ask for a more specific phrase.
- **Confirmation:** say what will be deleted and wait for "yes" in the next turn, or offer an undo for the next turn. Deleting by voice without a check is risky when Whisper mishears.
- **Notes & lists window:** show notes as selectable entries (like list items) with **Edit** and **Delete**, and add **Delete** to the Tasks view.
- Consider a soft delete (a `deleted_at` column) so a mistaken deletion can be restored. This needs [R2](#r2-the-database-has-no-schema-versioning) first.

**Small PC.** None.

### N2. Understand more time phrases

**Problem.** These all fail with "Give me a time such as…" ([quack_planner.py:115](../quack_planner.py#L115)):

| Phrase | Result today |
| --- | --- |
| "Remind me tomorrow to call mum" | Fails: day without a time |
| "Friday" | Fails: day without a time |
| "in half an hour" / "in an hour and a half" | Fails |
| "tonight at 8" / "this evening" / "tomorrow morning" | Fails |
| "December 12 at 9 AM" / "12/12 at 9am" | Fails: only ISO dates such as 2026-12-12 work |
| "next week" | Fails |

**Proposal.**

- A day without a time uses a default time, **9 AM**, and the reply says so ("Reminder set for Tuesday at 9:00 AM"). Make the default time a setting.
- Add "half an hour", "an hour and a half", and "quarter of an hour".
- Add morning (9 AM), afternoon (2 PM), evening (6 PM), and tonight (8 PM), each overridable by an explicit time.
- Add month names ("December 12", "12th of December"). Day/month order for numeric dates (12/11) depends on the region, so either read the Windows regional format or support month names only.
- Add every case to the planner tests ([R3](#r3-there-are-no-tests)) before changing the parser.

**Small PC.** None. This is plain Python.

### N3. Repeating reminders and snooze

**Problem.** Reminders are one-time only. "Remind me every Monday at 9 to water the plants" fails. The reminder popup only offers **Dismiss**.

**Proposal.**

- Add a nullable `repeat` column to `reminders` (`daily`, `weekdays`, `weekly:<day>`, `monthly:<day>`), added in a new migration ([R2](#r2-the-database-has-no-schema-versioning)). When a repeating reminder is dismissed, schedule its next occurrence instead of marking it done.
- Add **Snooze 10 minutes** and **Snooze 1 hour** to the reminder popup, plus the voice command "Snooze reminder 1 for 15 minutes".

**Small PC.** None.

### N4. Note dates

**Problem.** Notes have no timestamp ([quack_notebook.py:13](../quack_notebook.py#L13)). "Latest note" relies on the row id, and the Notes & lists window cannot show when a note was saved.

**Proposal.** Add a nullable `created_at` column in a migration. New notes record the time, existing notes stay blank. Show the date in the window, and allow "Show my notes from this week."

**Small PC.** None.

### N5. Clear checked items

**Proposal.** Add "Clear checked items from my shopping list" and a **Clear checked items** entry in **Manage list**, with a confirmation.

**Small PC.** None.

---

## 3. Assistant capability

### A1. Let the chat model read the notebook

**Problem.** The chat model has no access to saved data. The prompt tells it to say it "could not check" ([quack_chat.py:24](../quack_chat.py#L24)). Notebook requests only work when they match a regex in [quack_notebook.py](../quack_notebook.py) or [quack_planner.py](../quack_planner.py). Phrasings that miss a pattern fall through to a model that cannot help.

**Proposal.** Two options, both **off by default**:

1. **Context lookup (cheaper).** When a message mentions notes, lists, tasks, or reminders and no command matched, search the notebook locally and add up to about five short matches to that turn's prompt. The model can then answer read-only questions ("When do the bins go out?"). Add the matches at the end of the prompt, after the history, so the cached start stays valid ([rule 4](#ground-rules-for-the-small-pc)).
2. **Tool calls (more capable).** Give the model Ollama tools (`search_notes`, `add_list_items`, `complete_task`, `add_reminder`). Check that the selected model supports tools (`ollama show <model>` lists its capabilities). A 3B model can choose tools unreliably, so writes should confirm before saving.

**Small PC.** Opt-in. Option 1 adds a few hundred prompt tokens to matching turns. Option 2 can add a second model call per turn. Measure first-reply latency on the N150 before recommending either there.

### A2. Keep chat history across restarts

**Problem.** The last eight messages are kept in memory ([quack_chat.py:302](../quack_chat.py#L302)) and lost on restart.

**Proposal.** A setting, **Remember the conversation between sessions**, off by default. It saves the history to `data/` on close and restores it on start. **New chat** still clears it. Keep the eight-message limit so the 2048-token context does not grow.

**Small PC.** None. A small file read at start.

### A3. Respect OLLAMA_HOST

**Problem.** The Ollama address is hardcoded to `127.0.0.1:11434` ([quack_chat.py:123](../quack_chat.py#L123)), so Quack ignores a different port or a server on another machine.

**Proposal.** Read `OLLAMA_HOST` when set, and keep the current default. Start a local server only when the host is local.

**Small PC.** None. This also allows the small PC to use Ollama on the main PC over the local network, if that is ever wanted.

---

## 4. Performance (benefits the small PC most)

### P1. Reduce idle wakeups

**Problem.** The UI loop runs every 40 ms even when nothing is happening ([quack.py:915](../quack.py#L915)), 25 times per second. The reminder thread opens the database every second ([quack.py:420](../quack.py#L420)). Both matter most if Quack runs all day ([U1](#u1-keep-running-in-the-tray)).

**Proposal.**

- Poll every 40 ms only while recording, listening, or replying. When idle, poll every 250 ms. The UI must still pick up events from worker threads, and Tk is not safe to call from them.
- In the reminder thread, read the next pending due time once, sleep until then (at most 60 seconds), and wake early when a reminder is added or changed.

**Small PC.** Lighter: fewer idle CPU wakeups and less disk activity.

### P2. Cheaper microphone level meter

**Problem.** Each audio callback computes the peak level in a Python loop over every sample ([quack_audio.py:128](../quack_audio.py#L128)). In hands-free mode this runs continuously.

**Proposal.** Compute it with NumPy, which is already installed. The result is the same and the work is far smaller.

**Small PC.** Lighter, mainly in hands-free and wake mode.

### P3. Open the database once

**Problem.** Every database call re-runs the full schema script and registers the SQL functions again ([quack_notebook.py:155](../quack_notebook.py#L155)).

**Proposal.** Run the schema and migrations once at startup ([R2](#r2-the-database-has-no-schema-versioning)). Each connection then only registers its functions.

**Small PC.** Lighter, especially combined with P1.

---

## 5. Reliability and code health

### R1. New dependencies are not installed on existing machines

**Problem.** `Start Quack.cmd` runs setup only when speech is not ready ([Start Quack.cmd:5](../Start%20Quack.cmd#L5)). After an update adds a package to `requirements.txt`, the small PC does not install it. If the code imports it at startup, Quack does not open.

**Proposal.** In `Setup Quack.cmd`, save a hash of `requirements.txt` to `.venv\quack-requirements.sha256` after a successful install. In `Start Quack.cmd`, run setup again when the hash differs. Without internet, show the message and still open Quack if the old packages still work.

**Do this before any improvement that adds a package.**

**Small PC.** None. A one-time install after updates that change dependencies.

### R2. The database has no schema versioning

**Problem.** The schema is created with `CREATE TABLE IF NOT EXISTS` only ([quack_notebook.py:13](../quack_notebook.py#L13)). There is no way to add a column to an existing table, which [N1](#n1-delete-and-edit-notes-and-tasks), [N3](#n3-repeating-reminders-and-snooze), and [N4](#n4-note-dates) need.

**Proposal.**

- Store the version in `PRAGMA user_version`. Version 0 is today's schema.
- Keep an ordered list of migrations. Each runs once, inside a transaction, and raises the version by one.
- Back up the database (`notebook.sqlite3.bak-v<old>`) before running a migration.
- **Never edit or reorder a migration once it exists.** A fix goes in a new migration.
- Follow [rule 7](#ground-rules-for-the-small-pc): add tables or columns that are nullable or have defaults. Do not rename or drop columns, so the older version of Quack keeps working.
- If the database version is higher than the code knows about, open it without migrating and show a notice suggesting an update. Do not modify it.

**Small PC.** None.

### R3. There are no tests

**Problem.** About 4,600 lines with no tests. Most of the behavior lives in regex parsers that are easy to break while tuning phrases: notebook commands, the planner, the wake gate, reply commands, sentence splitting, and settings loading.

**Proposal.** Add pytest (development only, not in `requirements.txt`) with tests for:

- `parse_when` with a fixed `now`, including every phrase in [N2](#n2-understand-more-time-phrases).
- `Notebook.reply` against a temporary database, one test per command in the README table.
- `WakeGate.hear`, `_reply_command`, `wants_slower_repeat`, `sentence_tone`.
- `split_sentences` and `ReplyStream` (abbreviations, decimals, numbered lists, trailers).
- `load_settings` with missing, unknown, and invalid fields.
- Migrations: an old database upgrades and keeps its data.

None of these need a microphone, Ollama, or models, so they run in seconds on either machine.

**Small PC.** None.

### R4. Two copies of Quack can run at once

**Problem.** Double-clicking **Start Quack.cmd** twice opens two copies. Both open the microphone and show reminder popups.

**Proposal.** Use a named Windows mutex through `ctypes` (no new package). A second launch brings the existing window to the front and exits.

**Small PC.** None.

### R5. The launcher checks readiness with default settings

**Problem.** `audio_is_ready()` checks the default Whisper model and Piper voice, not the selected ones. If `tiny.en` is removed after switching to another model, setup runs at every launch.

**Proposal.** Load the saved settings in the check, and fall back to the defaults when nothing is saved.

**Small PC.** None.

### R6. The virtual environment sees global packages

**Problem.** `Setup Quack.cmd` creates `.venv` with `--system-site-packages` ([Setup Quack.cmd:4](../Setup%20Quack.cmd#L4)). Packages installed globally on one machine but not the other can make the two machines behave differently or conflict with pinned versions.

**Proposal.** Create new environments without `--system-site-packages`. Rebuilding an existing `.venv` is a manual step that needs internet: document it, do not force it.

**Small PC.** None, but rebuild it once when convenient.

### R7. Split quack.py

**Problem.** [quack.py](../quack.py) is 1,286 lines and contains the main window, the Notes & lists window, and the reminder popup.

**Proposal.** Move `NotebookWindow` and `ReminderAlert` to their own modules, with no behavior change. Do this after [R3](#r3-there-are-no-tests) so the tests catch mistakes.

**Small PC.** None.

### R8. Runtime error log

**Problem.** Only setup writes a log. Errors during conversations appear once in the transcript and are lost, which makes problems on the small PC hard to diagnose afterwards.

**Proposal.** Write errors and stack traces (never conversation or notebook text) to a rotating `data/quack.log`, using the same pattern as `data/setup.log`. Respect the existing **local logging** switch.

**Small PC.** None. Writes happen only on errors.

---

## 6. Everyday use

### U1. Keep running in the tray

**Problem.** Reminders appear only while the Quack window is open. Closing it exits the app.

**Proposal.** Two settings, both **off by default**:

- **Keep Quack running in the notification area when closed.** Needs a small tray package (for example `pystray` with Pillow). Install it only when the setting is turned on, or require [R1](#r1-new-dependencies-are-not-installed-on-existing-machines) first.
- **Start Quack when I sign in**, which adds a shortcut to the Windows Startup folder.

**Small PC.** Opt-in. Running all day costs memory (the Python process, plus Whisper and Piper once loaded). Ship [P1](#p1-reduce-idle-wakeups), [P2](#p2-cheaper-microphone-level-meter), and [P3](#p3-open-the-database-once) first, and consider unloading the speech models after a period of inactivity.

### U2. Windows notifications for reminders

**Proposal.** An option to show reminders as Windows notifications as well as the popup, so they appear in the notification center. Use a lightweight method (Windows notification APIs through a small package or PowerShell) and keep the popup as the fallback.

**Small PC.** None. Work happens only when a reminder is due.

### U3. Global push-to-talk hotkey

**Problem.** Push-to-talk works only when the Talk button has keyboard focus.

**Proposal.** An optional system-wide hotkey (for example Ctrl+Alt+Space) through the Windows `RegisterHotKey` API with `ctypes` (no new package). Off by default, with a configurable key.

**Small PC.** None.

---

## Suggested order

1. **Safety first:** [R1](#r1-new-dependencies-are-not-installed-on-existing-machines), [R3](#r3-there-are-no-tests), [R2](#r2-the-database-has-no-schema-versioning). These protect the small PC against everything that follows.
2. **Quick wins:** [B1](#b1-what-time-is-it-gets-a-made-up-answer), [B3](#b3-typed-notes-keep-a-lowercase-start), [P1](#p1-reduce-idle-wakeups), [P2](#p2-cheaper-microphone-level-meter), [P3](#p3-open-the-database-once), [R4](#r4-two-copies-of-quack-can-run-at-once), [R5](#r5-the-launcher-checks-readiness-with-default-settings), [A3](#a3-respect-ollama_host).
3. **Notebook:** [N1](#n1-delete-and-edit-notes-and-tasks), [B2](#b2-spoken-lists-merge-into-one-item), [N2](#n2-understand-more-time-phrases), [N4](#n4-note-dates), [N5](#n5-clear-checked-items), [N3](#n3-repeating-reminders-and-snooze).
4. **Background running:** [U1](#u1-keep-running-in-the-tray), [U2](#u2-windows-notifications-for-reminders), [U3](#u3-global-push-to-talk-hotkey), [R8](#r8-runtime-error-log).
5. **Larger and optional:** [A1](#a1-let-the-chat-model-read-the-notebook), [A2](#a2-keep-chat-history-across-restarts), [R6](#r6-the-virtual-environment-sees-global-packages), [R7](#r7-split-quackpy).

## Release checklist for the small PC

Run on the N150 machine after pulling an update and before relying on it:

1. Launch with **Start Quack.cmd**. Quack opens, and any new requirements install (after [R1](#r1-new-dependencies-are-not-installed-on-existing-machines)).
2. Run the tests: `.venv\Scripts\python.exe -m pytest` (after [R3](#r3-there-are-no-tests)).
3. Check that the notebook opens and old notes, lists, tasks, and reminders are still there. If a migration ran, a backup file exists in `data/`.
4. Compare with the previous version, using the same model, prompt, and settings:
   - time from start to window ready,
   - time from end of speech to first spoken sentence,
   - memory of the Quack process in Task Manager, idle and after a reply,
   - CPU use while idle in Manual mode and in Wake mode.
5. Hands-free: speak a turn, check the pause detection, and say "stop" during a reply.
6. Wake mode: wake, ask a question, go to sleep.
7. Set a reminder one minute ahead and confirm the popup.
8. Confirm that every new option in **Settings → Setup options** is off.

If any measurement is clearly worse than before, the change waits until it is fixed or made opt-in.

## Appendix: reproduced results

Run against a temporary database on 7 December 2026, with `now` set to Monday 7 December 2026, 2:00 PM.

| Input | Result |
| --- | --- |
| `Remind me tomorrow to call mum` | "Give me a time such as…" |
| `Remind me every Monday at 9 to water plants` | "Give me a time such as…" |
| `Add milk, eggs and bread to my shopping list` | Items saved: `milk`, `eggs and bread` |
| `Take a note that the bins go out on Tuesday.` | Saved as "the bins go out on Tuesday." |
| `Delete my note about the bins` | Not handled, sent to the chat model |
| `Delete task 1` | Not handled, sent to the chat model |
| `Snooze reminder 1` | Not handled, sent to the chat model |
| `Clear my shopping list` | Not handled, sent to the chat model |
| `What time is it?` | Not handled, sent to the chat model (no clock) |
| `parse_when("in 20 minutes")` | 2:20 PM ✓ |
| `parse_when("at 3.45 PM on coming Tuesday")` | Tuesday 8 December, 3:45 PM ✓ |
| `parse_when("in 1 hour 30 minutes")` | 3:30 PM ✓ |
| `parse_when("tomorrow")`, `("friday")`, `("in half an hour")`, `("tonight at 8")`, `("December 12 at 9 AM")`, `("12/12 at 9am")`, `("next week")` | All fail |
| `split_sentences("It costs $3.50 today. Dr. Smith said hi! Version 2.0 is out.")` | Three correct sentences ✓ |
