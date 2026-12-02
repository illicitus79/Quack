import queue
import sqlite3
import threading
import tkinter as tk

from quack_audio import Microphone, Speech, audio_is_ready
from quack_chat import MODEL, OllamaChat
from quack_hands_free import PAUSE_SECONDS, HandsFreeListener
from quack_notebook import Notebook


PAPER = "#f5f1e7"
WHITE = "#fffdf7"
INK = "#153127"
MUTED = "#456255"
BORDER = "#cbd4c7"
LIME = "#e7f795"
WAVE = "#416651"
BODY = ("Bahnschrift", 11)
LABEL = ("Consolas", 10)


class Quack:
    def __init__(self, root):
        self.root = root
        self.chat = OllamaChat()
        self.notebook = Notebook()
        self.notebook_window = None
        self.microphone = Microphone()
        self.speech = Speech()
        self.events = queue.Queue()
        self.status = tk.StringVar()
        self.speak_enabled = tk.BooleanVar(value=True)
        self.audio_ready = audio_is_ready()
        self.recording = False
        self.click_recording = False
        self.press_event_time = 0
        self.capture_timer = None
        self.hands_free_enabled = False
        self.hands_free_listener = None
        self.hands_free_speaking = False
        self.resume_timer = None
        self.busy = False
        self.empty = True
        self.closed = threading.Event()
        self.build()
        self.set_ready()
        self.root.after(40, self.poll)

    def build(self):
        root = self.root
        root.title("Quack")
        root.geometry("670x690")
        root.minsize(520, 590)
        root.configure(background=PAPER)
        root.protocol("WM_DELETE_WINDOW", self.close)
        root.bind("<Escape>", self.cancel_capture)

        shell = tk.Frame(root, bg=PAPER, padx=25, pady=19)
        shell.pack(fill="both", expand=True)
        header = tk.Frame(shell, bg=PAPER)
        header.pack(fill="x", pady=(0, 12))
        title = tk.Frame(header, bg=PAPER)
        title.pack(side="left")
        tk.Label(title, text="Quack", font=("Georgia", 29, "bold"), fg=INK, bg=PAPER).pack(anchor="w")
        tk.Label(title, text=MODEL, font=LABEL, fg=MUTED, bg=PAPER).pack(anchor="w")
        self.new_chat = self.button(header, "New chat", self.clear_chat)
        self.new_chat.pack(side="right", anchor="s", pady=(20, 0))
        self.hands_free_button = self.button(header, "Start hands-free", self.toggle_hands_free)
        self.hands_free_button.pack(side="right", anchor="s", padx=(0, 8), pady=(20, 0))

        self.deck = tk.Frame(shell, bg=INK, padx=15, pady=10)
        self.deck.pack(fill="x", pady=(0, 14))
        self.talk = tk.Canvas(
            self.deck, width=84, height=76, bg=INK, highlightcolor=LIME,
            highlightbackground=INK, highlightthickness=2, takefocus=True, cursor="hand2",
        )
        self.talk.pack(side="left", padx=(0, 11))
        self.talk.bind("<KeyPress-space>", self.start_capture)
        self.talk.bind("<KeyRelease-space>", self.release_talk)
        caption = tk.Frame(self.deck, bg=INK)
        caption.pack(side="left", fill="x", expand=True)
        self.talk_title = tk.Label(caption, font=("Bahnschrift", 20), fg=WHITE, bg=INK)
        self.talk_title.pack(anchor="w")
        self.talk_hint = tk.Label(caption, font=LABEL, fg="#c4d6c6", bg=INK)
        self.talk_hint.pack(anchor="w")
        self.meter = tk.Canvas(self.deck, width=78, height=48, bg=INK, highlightthickness=0)
        self.meter.pack(side="right", padx=(4, 3))
        self.meter_bars = []
        for i, size in enumerate((7, 15, 27, 39, 24, 13, 7)):
            x = 8 + 10 * i
            self.meter_bars.append(self.meter.create_line(
                x, 24 - size / 2, x, 24 + size / 2, fill=WAVE, width=3, capstyle=tk.ROUND,
            ))
        for widget in (self.deck, self.talk, caption, self.talk_title, self.talk_hint, self.meter):
            widget.configure(cursor="hand2")
            widget.bind("<ButtonPress-1>", self.start_capture)
            widget.bind("<ButtonRelease-1>", self.release_talk)

        pane = tk.Frame(shell, bg=WHITE, highlightbackground=BORDER, highlightthickness=1)
        pane.pack(fill="both", expand=True)
        bar = tk.Frame(pane, bg=WHITE, padx=12, pady=7)
        bar.pack(fill="x")
        tk.Label(bar, text="Conversation", bg=WHITE, fg=MUTED, font=LABEL).pack(side="left")
        tk.Checkbutton(
            bar, text="Speak replies", variable=self.speak_enabled, font=BODY,
            bg=WHITE, fg=INK, activebackground=WHITE, activeforeground=INK,
            selectcolor=WHITE, highlightbackground=WHITE,
        ).pack(side="right")
        self.button(bar, "Notes & lists", self.open_notebook).pack(side="right", padx=(0, 8))
        tk.Frame(pane, bg=BORDER, height=1).pack(fill="x")
        thread = tk.Frame(pane, bg=WHITE)
        thread.pack(fill="both", expand=True)
        scrollbar = tk.Scrollbar(thread)
        scrollbar.pack(side="right", fill="y")
        self.transcript = tk.Text(
            thread, wrap="word", font=("Bahnschrift", 12), bg=WHITE, fg=INK,
            relief="flat", highlightthickness=0, padx=16, pady=15,
            state="disabled", cursor="arrow", yscrollcommand=scrollbar.set, spacing1=2, spacing3=3,
        )
        self.transcript.pack(side="left", fill="both", expand=True)
        scrollbar.configure(command=self.transcript.yview)
        self.transcript.tag_configure("YOU", font=("Consolas", 10, "bold"), foreground=MUTED)
        self.transcript.tag_configure("QUACK", font=("Consolas", 10, "bold"), foreground="#387361")
        self.transcript.tag_configure("NOTICE", foreground="#80502f")
        self.show_empty()

        composer = tk.Frame(shell, bg=PAPER)
        composer.pack(fill="x", pady=(12, 0))
        self.entry = tk.Entry(
            composer, font=("Bahnschrift", 12), bg=WHITE, fg=INK, insertbackground=INK,
            relief="flat", disabledbackground=PAPER, disabledforeground=MUTED,
            highlightbackground=BORDER, highlightcolor=INK, highlightthickness=1,
        )
        self.entry.pack(side="left", fill="x", expand=True, ipady=8)
        self.entry.bind("<Return>", self.send_typed)
        self.send = self.button(composer, "Send", self.send_typed, filled=True)
        self.send.pack(side="right", fill="y", padx=(8, 0))
        tk.Label(
            shell, textvariable=self.status, anchor="w", justify="left", wraplength=480,
            bg=PAPER, fg=MUTED, font=BODY,
        ).pack(fill="x", pady=(8, 0))

    def button(self, parent, label, command, filled=False):
        return tk.Button(
            parent, text=label, command=command, font=BODY, padx=14, pady=5,
            fg=WHITE if filled else INK, bg=INK if filled else WHITE,
            activebackground=LIME, activeforeground=INK, relief="flat", borderwidth=0,
            highlightbackground=BORDER, highlightcolor=INK, highlightthickness=1,
            disabledforeground="#718277", cursor="hand2",
        )

    def update_controls(self):
        state = "disabled" if self.busy or self.recording else "normal"
        for widget in (self.send, self.new_chat, self.entry):
            widget.configure(state=state)
        self.hands_free_button.configure(
            text="Stop hands-free" if self.hands_free_enabled else "Start hands-free",
            state="normal" if self.audio_ready and not self.recording else "disabled",
            background=INK if self.hands_free_enabled else WHITE,
            foreground=WHITE if self.hands_free_enabled else INK,
        )
        listening = self.recording or self.hands_free_listener is not None
        fill = WHITE if listening else LIME
        if self.busy or not self.audio_ready or (self.hands_free_enabled and not listening):
            fill = "#b3c9b5"
        self.talk.delete("all")
        self.talk.create_oval(9, 5, 75, 71, fill=fill, outline="")
        self.talk.create_rectangle(37, 21, 47, 42, fill=INK, outline="")
        self.talk.create_oval(37, 17, 47, 27, fill=INK, outline="")
        self.talk.create_oval(37, 37, 47, 47, fill=INK, outline="")
        self.talk.create_arc(31, 24, 53, 53, start=180, extent=180, style="arc", width=2, outline=INK)
        self.talk.create_line(42, 52, 42, 59, fill=INK, width=2)
        self.talk.create_line(36, 59, 48, 59, fill=INK, width=2)
        if self.hands_free_enabled:
            title = "Hands-free"
            if self.hands_free_listener is None:
                hint = "Microphone paused"
            elif self.hands_free_speaking:
                hint = f"Pause for {PAUSE_SECONDS} seconds to send"
            else:
                hint = "Listening for speech"
        elif self.recording:
            title = "Listening"
            hint = "Click again to send  ·  Esc to cancel" if self.click_recording else "Release to send  ·  Esc to cancel"
        else:
            title = "Talk"
            hint = "Click to start, or hold to talk"
        self.talk_title.configure(text=title)
        self.talk_hint.configure(text=hint)
        self.draw_meter()

    def draw_meter(self):
        level = self.microphone.level if self.recording else 0
        if self.hands_free_listener is not None:
            level = self.hands_free_listener.microphone.level
        bars = min(len(self.meter_bars), round(level / 450))
        for index, bar in enumerate(self.meter_bars):
            self.meter.itemconfigure(bar, fill=LIME if index < bars else WAVE)

    def set_ready(self, message=None):
        self.busy = False
        if self.hands_free_enabled and self.hands_free_listener is None and self.resume_timer is None:
            self.resume_timer = self.root.after(450, self.start_hands_free_listener)
        self.status.set(message or (
            "Ready" if self.audio_ready else "Voice setup needed. Close Quack and rerun Start Quack.cmd, or type a message."
        ))
        self.update_controls()

    def show_empty(self):
        self.empty = True
        self.transcript.configure(state="normal")
        self.transcript.delete("1.0", "end")
        self.transcript.insert("end", "Use Talk, start hands-free, or type a message below.", "YOU")
        self.transcript.configure(state="disabled")

    def append(self, role, text):
        self.transcript.configure(state="normal")
        if self.empty:
            self.transcript.delete("1.0", "end")
            self.empty = False
        if role == "NOTICE":
            self.transcript.insert("end", text + "\n\n", role)
        else:
            self.transcript.insert("end", role + "\n", role)
            self.transcript.insert("end", text + "\n\n")
        self.transcript.configure(state="disabled")
        self.transcript.see("end")

    def clear_chat(self):
        self.stop_hands_free_listener()
        self.chat.clear()
        self.show_empty()
        self.set_ready()

    def open_notebook(self):
        if self.notebook_window is None or not self.notebook_window.window.winfo_exists():
            self.notebook_window = NotebookWindow(self)
        self.notebook_window.refresh()
        self.notebook_window.window.lift()

    def toggle_hands_free(self):
        if self.hands_free_enabled:
            self.hands_free_enabled = False
            self.stop_hands_free_listener()
            if not self.busy:
                self.status.set("Hands-free stopped.")
        elif self.audio_ready and not self.recording:
            self.hands_free_enabled = True
            if not self.busy:
                self.start_hands_free_listener()
        self.update_controls()

    def start_hands_free_listener(self):
        self.resume_timer = None
        if not self.hands_free_enabled or self.busy or self.hands_free_listener is not None:
            return
        listener = HandsFreeListener(self.events.put)
        try:
            listener.start()
        except Exception:
            self.hands_free_enabled = False
            self.set_ready("Could not open the default microphone. Check Windows sound and microphone permissions.")
            return
        self.hands_free_listener = listener
        self.status.set("Listening. Select Stop hands-free or press Esc to turn off the microphone.")
        self.update_controls()

    def stop_hands_free_listener(self):
        if self.resume_timer is not None:
            self.root.after_cancel(self.resume_timer)
            self.resume_timer = None
        if self.hands_free_listener is not None:
            listener, self.hands_free_listener = self.hands_free_listener, None
            try:
                listener.close()
            except Exception as error:
                self.append("NOTICE", f"Could not close the microphone cleanly. {error}")
        self.hands_free_speaking = False

    def start_capture(self, event):
        pointer = event.type == tk.EventType.ButtonPress
        if self.busy or self.hands_free_enabled or not self.audio_ready:
            return "break"
        if self.recording:
            if self.click_recording and pointer:
                self.stop_capture()
            return "break"
        self.press_event_time = event.time
        self.talk.focus_set()
        try:
            self.microphone.start()
        except Exception:
            self.set_ready("Could not open the default microphone. Check Windows sound and microphone permissions.")
            return "break"
        if pointer:
            try:
                self.deck.grab_set()
            except tk.TclError:
                pass
        self.recording = True
        self.click_recording = False
        self.status.set("The bars show your microphone input level.")
        self.capture_timer = self.root.after(30_000, self.stop_capture)
        self.update_controls()
        return "break"

    def release_talk(self, event):
        if not self.recording or self.click_recording:
            return "break"
        if event.type == tk.EventType.ButtonRelease and (event.time - self.press_event_time) % (2**32) < 350:
            if self.deck.grab_current() == self.deck:
                self.deck.grab_release()
            self.click_recording = True
            self.update_controls()
            return "break"
        return self.stop_capture()

    def release_capture(self):
        self.recording = False
        self.click_recording = False
        if self.deck.grab_current() == self.deck:
            self.deck.grab_release()
        if self.capture_timer is not None:
            self.root.after_cancel(self.capture_timer)
            self.capture_timer = None

    def stop_capture(self, _event=None):
        if not self.recording:
            return "break"
        self.release_capture()
        try:
            audio = self.microphone.finish()
        except Exception:
            self.set_ready("Could not read the microphone recording. Try again.")
            return "break"
        if audio is None:
            self.set_ready("The recording was too short. Speak before you send.")
        elif self.microphone.peak < 80:
            self.set_ready("No microphone signal. Check the mic mute switch and Windows input level.")
        else:
            self.start_turn(audio=audio)
        return "break"

    def cancel_capture(self, _event=None):
        if self.hands_free_enabled:
            self.toggle_hands_free()
        elif self.recording:
            self.release_capture()
            try:
                self.microphone.close()
            finally:
                self.set_ready("Recording canceled.")

    def send_typed(self, _event=None):
        if self.busy or self.recording:
            return "break"
        text = self.entry.get().strip()
        if text:
            self.entry.delete(0, "end")
            self.start_turn(text=text)
        return "break"

    def start_turn(self, *, text=None, audio=None):
        self.busy = True
        self.stop_hands_free_listener()
        self.status.set("Transcribing…" if audio else "Reading message…")
        self.update_controls()
        speak = self.audio_ready and self.speak_enabled.get()
        threading.Thread(target=self.run_turn, args=(text, audio, speak), daemon=True).start()

    def run_turn(self, text, audio, speak):
        try:
            if audio is not None:
                text = self.speech.transcribe(audio)
                if not text:
                    self.events.put(("ready", "No speech detected. Watch the input bars while speaking and try again."))
                    return
            if self.closed.is_set():
                return
            self.events.put(("YOU", text))
            answer = self.notebook.reply(text)
            if answer is None:
                self.events.put(("status", "Waiting for Granite…"))
                answer = self.chat.reply(text)
                self.events.put(("QUACK", answer))
            else:
                self.events.put(("notebook_reply", answer))
        except Exception as error:
            self.events.put(("NOTICE", str(error)))
            self.events.put(("ready", "Try again or type a message."))
            return
        if speak and not self.closed.is_set():
            self.events.put(("status", "Speaking…"))
            try:
                self.speech.say(answer)
            except Exception as error:
                self.events.put(("NOTICE", f"Could not play the reply. {error}"))
        self.events.put(("ready", None))

    def poll(self):
        if self.recording or self.hands_free_listener is not None:
            self.draw_meter()
        while True:
            try:
                event, value = self.events.get_nowait()
            except queue.Empty:
                break
            if event == "status":
                self.status.set(value)
            elif event == "ready":
                self.set_ready(value)
            elif event == "notebook_reply":
                self.append("QUACK", value)
                if self.notebook_window is not None and self.notebook_window.window.winfo_exists():
                    self.notebook_window.refresh()
            elif event.startswith("hands_free_"):
                listener, result = value
                if listener is not self.hands_free_listener:
                    continue
                if event == "hands_free_turn":
                    self.start_turn(audio=result)
                elif event == "hands_free_speech":
                    self.hands_free_speaking = True
                    self.update_controls()
                else:
                    self.toggle_hands_free()
                    self.append("NOTICE", result)
                    self.status.set("Hands-free detection stopped. You can still use Talk.")
            else:
                self.append(event, value)
        self.root.after(40, self.poll)

    def close(self):
        self.closed.set()
        try:
            self.stop_hands_free_listener()
        finally:
            try:
                self.microphone.close()
            finally:
                self.chat.close()
                self.root.destroy()


class NotebookWindow:
    def __init__(self, owner):
        self.notebook = owner.notebook
        self.names = []
        self.window = tk.Toplevel(owner.root, bg=PAPER, padx=18, pady=16)
        self.window.title("Quack · Notes & lists")
        self.window.geometry("620x450")
        self.window.minsize(470, 320)
        self.window.transient(owner.root)
        self.window.bind("<Escape>", owner.cancel_capture)
        tk.Label(self.window, text="Notes & lists", font=("Georgia", 22, "bold"), bg=PAPER, fg=INK).pack(anchor="w", pady=(0, 12))

        panel = tk.Frame(self.window, bg=PAPER)
        panel.pack(fill="both", expand=True)
        sidebar = tk.Frame(panel, bg=WHITE, highlightbackground=BORDER, highlightthickness=1)
        sidebar.pack(side="left", fill="y", padx=(0, 10))
        names_scroll = tk.Scrollbar(sidebar)
        names_scroll.pack(side="right", fill="y")
        self.navigation = tk.Listbox(
            sidebar, width=18, font=BODY, bg=WHITE, fg=INK, selectbackground=INK,
            selectforeground=WHITE, exportselection=False, relief="flat", borderwidth=0,
            highlightbackground=BORDER, yscrollcommand=names_scroll.set,
        )
        self.navigation.pack(side="left", fill="both", expand=True, padx=5, pady=6)
        self.navigation.bind("<<ListboxSelect>>", self.show_selection)
        names_scroll.configure(command=self.navigation.yview)

        reader = tk.Frame(panel, bg=WHITE, highlightbackground=BORDER, highlightthickness=1)
        reader.pack(side="right", fill="both", expand=True)
        self.title = tk.Label(reader, font=("Bahnschrift", 15), bg=WHITE, fg=INK)
        self.title.pack(anchor="w", padx=12, pady=(9, 2))
        text_scroll = tk.Scrollbar(reader)
        text_scroll.pack(side="right", fill="y")
        self.body = tk.Text(
            reader, wrap="word", bg=WHITE, fg=INK, font=BODY, state="disabled",
            relief="flat", highlightthickness=0, padx=12, pady=9, yscrollcommand=text_scroll.set,
        )
        self.body.pack(side="left", fill="both", expand=True)
        text_scroll.configure(command=self.body.yview)

    def refresh(self):
        selected = self.navigation.curselection()
        previous = self.names[selected[0] - 1] if selected and selected[0] else None
        try:
            self.names = self.notebook.lists()
        except (OSError, sqlite3.Error):
            self.show_content("Notebook unavailable", "Quack couldn’t open the local notebook.")
            return
        self.navigation.delete(0, "end")
        self.navigation.insert("end", "All notes", *self.names)
        index = self.names.index(previous) + 1 if previous in self.names else 0
        self.navigation.selection_set(index)
        self.show_selection()

    def show_selection(self, _event=None):
        selected = self.navigation.curselection()
        if not selected:
            return
        index = selected[0]
        try:
            if index == 0:
                title, content = "All notes", self.notebook.notes()
                self.show_content(title, "\n\n".join(content) or "You haven’t saved any notes yet.")
            else:
                title = self.names[index - 1]
                loaded = self.notebook.read_list(title)
                items = loaded[1] if loaded is not None else []
                self.show_content(title, "\n".join(f"• {item}" for item in items) or "This list is empty.")
        except (OSError, sqlite3.Error):
            self.show_content("Notebook unavailable", "Quack couldn’t read the local notebook.")

    def show_content(self, title, text):
        self.title.configure(text=title)
        self.body.configure(state="normal")
        self.body.delete("1.0", "end")
        self.body.insert("end", text)
        self.body.configure(state="disabled")


if __name__ == "__main__":
    root = tk.Tk()
    Quack(root)
    root.mainloop()
