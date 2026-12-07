"""Measure where the time goes between a turn being sent and the reply being heard.

Only numbers are recorded, never what was said. Run `python quack_timing.py` for a report.
"""
import io
import json
import statistics
import sys
import threading
import time
import wave
from datetime import datetime

from quack_config import PROJECT


TIMING_PATH = PROJECT / "data" / "reply_speed.jsonl"
MAX_BYTES = 256 * 1024


def wav_seconds(data):
    try:
        with wave.open(io.BytesIO(data), "rb") as wav:
            return wav.getnframes() / wav.getframerate()
    except (wave.Error, EOFError, ZeroDivisionError):
        return 0.0


class ReplyTimer:
    """Collect the moments of one spoken reply. Safe to call from the chat and speech threads."""

    def __init__(self, *, pause=0.0, clock=time.perf_counter):
        self.clock = clock
        self.started = clock()
        self.pause = pause  # Silence waited for before the turn was sent.
        self.heard = None
        self.generation = {}
        self.from_model = False  # False for answers Quack wrote itself, such as notebook replies.
        self.sentences = []
        self.lock = threading.Lock()

    def _sentence(self, index):
        while len(self.sentences) <= index:
            self.sentences.append({})
        return self.sentences[index]

    def _mark(self, index, **values):
        with self.lock:
            self._sentence(index).update(values)

    def transcribed(self):
        self.heard = self.clock()

    def text_ready(self, sentence):
        """The chat model has finished writing the next sentence."""
        with self.lock:
            self.sentences.append({"text": self.clock(), "chars": len(sentence)})

    def synthesis_started(self, index, sentence):
        with self.lock:
            entry = self._sentence(index)
            now = self.clock()
            entry.setdefault("text", now)  # Local answers are written all at once.
            entry.setdefault("chars", len(sentence))
            entry["voice_from"] = now

    def synthesized(self, index, wav, voice_timing=None):
        self._mark(index, voice_to=self.clock(), audio=wav_seconds(wav), load=(voice_timing or {}).get("load", 0.0))

    def first_audio(self, index, load=0.0):
        """A streamed sentence is ready to start playing. Its length is not known yet."""
        self._mark(index, voice_to=self.clock(), audio=0.0, load=load)

    def streamed(self, index, audio_seconds, generate_seconds):
        values = {"audio": audio_seconds}
        if generate_seconds is not None:
            values["generate"] = generate_seconds
        self._mark(index, **values)

    def playing(self, index):
        self._mark(index, play_from=self.clock())

    def played(self, index):
        self._mark(index, play_to=self.clock())

    def record(self):
        """Return the measurements, or None if nothing was played."""
        with self.lock:
            sentences = [entry for entry in self.sentences if "play_from" in entry]
        if not sentences:
            return None
        heard = self.heard or self.started
        first = sentences[0]
        detail, gap_text, gap_voice, gap_total = [], 0.0, 0.0, 0.0
        previous_text, previous_end = heard, None
        for entry in sentences:
            wait = 0.0
            if previous_end is not None:
                wait = max(0.0, entry["play_from"] - previous_end)
                late_text = max(0.0, entry["text"] - previous_end)
                late_voice = max(0.0, entry["voice_to"] - max(previous_end, entry["text"]))
                gap_total += wait
                gap_text += min(wait, late_text)
                gap_voice += min(wait, late_voice)
            detail.append({
                "chars": entry["chars"],
                "text_s": round(max(0.0, entry["text"] - previous_text), 2),
                "voice_s": round(entry["voice_to"] - entry["voice_from"], 2),
                "audio_s": round(entry["audio"], 2),
                "silence_s": round(wait, 2),
            })
            previous_text, previous_end = entry["text"], entry.get("play_to", entry["play_from"])
        audio = sum(item["audio_s"] for item in detail)
        # Loading the voice model says nothing about its speed. A streamed sentence reports its whole
        # generation time, because the wait for its first audio is only part of that.
        synthesis = sum(entry.get("generate", entry["voice_to"] - entry["voice_from"] - entry.get("load", 0.0))
                        for entry in sentences)
        return {
            "pause_s": round(self.pause, 2),
            "hearing_s": round(heard - self.started, 2),
            "text_s": round(max(0.0, first["text"] - heard), 2),
            "voice_s": round(first["voice_to"] - first["voice_from"], 2),
            "voice_load_s": round(first.get("load", 0.0), 2),
            "first_sound_s": round(self.pause + first["play_from"] - self.started, 2),
            "gap_s": round(gap_total, 2),
            "gap_text_s": round(gap_text, 2),
            "gap_voice_s": round(gap_voice, 2),
            "audio_s": round(audio, 2),
            "voice_per_audio_s": round(max(0.0, synthesis) / audio, 2) if audio else None,
            **self.generation,
            "sentences": detail,
        }


def summary(record):
    """One line for the status bar."""
    parts = [f"First sound after {record['first_sound_s']:.1f} s"]
    stages = [("pause", record["pause_s"]), ("hearing", record["hearing_s"]),
              ("writing", record["text_s"]), ("voice", record["voice_s"])]
    parts.append(" + ".join(f"{name} {value:.1f}" for name, value in stages if value >= 0.05))
    if record["gap_s"] >= 0.3:
        parts.append(f"silence between sentences {record['gap_s']:.1f} s")
    if record["voice_per_audio_s"] is not None:
        parts.append(f"voice needs {record['voice_per_audio_s']:.2f} s per spoken second")
    return " · ".join(parts)


def save(record, context, path=None):
    path = path or TIMING_PATH
    entry = {"at": f"{datetime.now():%Y-%m-%d %H:%M:%S}", **context, **record}
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        if path.is_file() and path.stat().st_size > MAX_BYTES:
            path.replace(path.with_suffix(".jsonl.1"))
        with path.open("a", encoding="utf-8") as output:
            output.write(json.dumps(entry) + "\n")
    except OSError:
        pass  # Measuring must never break a reply.


def load(path=None):
    records = []
    try:
        lines = (path or TIMING_PATH).read_text(encoding="utf-8").splitlines()
    except OSError:
        return records
    for line in lines:
        try:
            records.append(json.loads(line))
        except ValueError:
            continue
    return records


def diagnose(records):
    """Say in plain words which stage costs the most."""
    middle = {name: statistics.median(record[name] for record in records)
              for name in ("pause_s", "hearing_s", "text_s", "voice_s", "gap_text_s", "gap_voice_s")}
    stages = {"waiting for your pause to end": middle["pause_s"], "transcribing you": middle["hearing_s"],
              "writing the first sentence": middle["text_s"], "voicing the first sentence": middle["voice_s"]}
    slowest = max(stages, key=stages.get)
    lines = [f"Before the first sound, the most time goes to {slowest} ({stages[slowest]:.1f} s)."]
    speeds = [record["voice_per_audio_s"] for record in records if record.get("voice_per_audio_s") is not None]
    if speeds:
        speed = statistics.median(speeds)
        keeps_up = "keeps ahead of playback" if speed < 0.9 else "cannot keep ahead of playback, so replies stall"
        lines.append(f"The voice needs {speed:.2f} s to make 1 s of speech: it {keeps_up}.")
    if middle["gap_text_s"] + middle["gap_voice_s"] >= 0.3:
        cause = "the chat model writing" if middle["gap_text_s"] > middle["gap_voice_s"] else "voice synthesis"
        lines.append(f"Silence between sentences is mostly waiting for {cause}.")
    return "\n".join(lines)


def report(records, last=15):
    if not records:
        return "No spoken replies have been timed yet. Turn on Speak replies and ask something."
    records = records[-last:]
    columns = (("first", "first_sound_s"), ("pause", "pause_s"), ("hear", "hearing_s"), ("write", "text_s"),
               ("voice", "voice_s"), ("load", "voice_load_s"), ("silence", "gap_s"), ("audio", "audio_s"),
               ("voice/s", "voice_per_audio_s"), ("tok/s", "tokens_per_s"))
    lines = ["Seconds per reply:", f"{'time':9}" + "".join(f"{title:>9}" for title, _ in columns) + "  model"]
    for record in records:
        values = "".join(f"{record[key]:>9.2f}" if record.get(key) is not None else f"{'-':>9}" for _, key in columns)
        model = "(no model)" if record.get("source") == "local" else record.get("model", "")
        lines.append(f"{record.get('at', '')[11:]:9}{values}  {model}")
    lines += ["", "Latest reply, sentence by sentence:",
              f"{'':3}{'chars':>6}{'writing':>9}{'voicing':>9}{'speech':>8}{'silence before':>16}"]
    for number, item in enumerate(records[-1]["sentences"], 1):
        lines.append(f"{number:<3}{item['chars']:>6}{item['text_s']:>9.2f}{item['voice_s']:>9.2f}"
                     f"{item['audio_s']:>8.2f}{item['silence_s']:>16.2f}")
    # Pausing or stopping a reply stretches its silences, so leave those out of the verdict.
    return "\n".join([*lines, "", diagnose([item for item in records if not item.get("interrupted")] or records)])


if __name__ == "__main__":
    print(report(load(), int(sys.argv[1]) if len(sys.argv) > 1 else 15))
