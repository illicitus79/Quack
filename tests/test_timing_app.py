"""A spoken chat reply through the real app code, with a fake model, voice and speaker."""
import json
import time
from dataclasses import replace

import quack
import quack_timing
from quack_audio import pcm_to_wav
from quack_chat import _generation_stats
from tests.test_gui import app  # noqa: F401  (the temporary-data app fixture)

SPEECH = pcm_to_wav(bytes(3200), 16000).getvalue()  # A tenth of a second.


def test_ollama_counters():
    assert _generation_stats({"eval_count": 30, "eval_duration": 2_000_000_000, "load_duration": 500_000_000}) == {
        "tokens": 30, "tokens_per_s": 15.0, "model_load_s": 0.5,
    }
    assert _generation_stats({}) == {}


def test_spoken_reply_is_timed(app, tmp_path, monkeypatch):  # noqa: F811
    log = tmp_path / "speed.jsonl"
    monkeypatch.setattr(quack_timing, "TIMING_PATH", log)
    app.settings = replace(app.settings, show_reply_timing=True)
    app.voice_ready = True

    def reply(text, *, on_sentence=None, **_options):
        for sentence in ("One thing.", "And another."):
            time.sleep(0.05)
            on_sentence(sentence)
        app.chat.last_stats = {"tokens_per_s": 12.5}
        return "One thing. And another."

    def to_wav(text, **_options):
        time.sleep(0.1)
        return SPEECH

    def play(playback, wav, text, on_start=None):
        on_start()
        time.sleep(0.02)

    monkeypatch.setattr(app.chat, "reply", reply)
    monkeypatch.setattr(app.speech, "to_wav", to_wav)
    monkeypatch.setattr(app.speech, "prepare_playback", lambda: None)
    monkeypatch.setattr(quack.ReplyPlayback, "play", play)
    app.start_turn(text="Tell me two things")
    deadline = time.monotonic() + 10
    while app.busy and time.monotonic() < deadline:
        app.root.update()
        time.sleep(0.01)

    record = json.loads(log.read_text(encoding="utf-8"))
    assert record["source"] == "chat" and record["tokens_per_s"] == 12.5 and not record["interrupted"]
    assert [item["chars"] for item in record["sentences"]] == [10, 12]
    assert record["voice_s"] >= 0.09 and record["first_sound_s"] >= 0.14
    assert record["gap_voice_s"] > 0  # The second sentence was not voiced in advance.
    assert "First sound after" in app.transcript.get("1.0", "end")
    assert "thing" not in log.read_text(encoding="utf-8")
