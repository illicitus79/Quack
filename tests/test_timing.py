import quack_timing
from quack_audio import pcm_to_wav
from quack_timing import ReplyTimer


class Clock:
    now = 100.0

    def __call__(self):
        return self.now


def speech(seconds):
    return pcm_to_wav(bytes(int(16000 * seconds) * 2), 16000).getvalue()


def timed_reply():
    """Two sentences: the second is voiced late, leaving a silence."""
    clock = Clock()
    timer = ReplyTimer(pause=2.0, clock=clock)
    clock.now = 100.5
    timer.transcribed()
    clock.now = 102.5
    timer.text_ready("First sentence.")
    timer.synthesis_started(0, "First sentence.")
    clock.now = 103.0
    timer.text_ready("A second, longer sentence.")
    clock.now = 105.5
    timer.synthesized(0, speech(2.0), {"load": 1.0})
    timer.playing(0)
    timer.synthesis_started(1, "A second, longer sentence.")
    clock.now = 107.5
    timer.played(0)
    clock.now = 109.5
    timer.synthesized(1, speech(2.0))
    timer.playing(1)
    clock.now = 111.5
    timer.played(1)
    return timer


def test_record_splits_the_delay_into_stages():
    record = timed_reply().record()
    assert (record["pause_s"], record["hearing_s"], record["text_s"], record["voice_s"]) == (2.0, 0.5, 2.0, 3.0)
    assert record["first_sound_s"] == 7.5
    assert (record["gap_s"], record["gap_voice_s"], record["gap_text_s"]) == (2.0, 2.0, 0.0)
    assert record["voice_per_audio_s"] == 1.5  # (3 s + 4 s - 1 s loading) for 4 s of speech.
    assert record["sentences"][1] == {"chars": 26, "text_s": 0.5, "voice_s": 4.0, "audio_s": 2.0, "silence_s": 2.0}


def test_nothing_played_gives_no_record():
    timer = ReplyTimer()
    timer.text_ready("Never spoken.")
    assert timer.record() is None


def test_log_and_report_hold_no_words(tmp_path):
    path = tmp_path / "speed.jsonl"
    quack_timing.save(timed_reply().record(), {"model": "hermes3:8b", "source": "chat"}, path)
    text = path.read_text(encoding="utf-8")
    assert "sentence." not in text and "hermes3:8b" in text
    report = quack_timing.report(quack_timing.load(path))
    assert "voicing the first sentence (3.0 s)" in report
    assert "cannot keep ahead of playback" in report
    assert "mostly waiting for voice synthesis" in report
    assert quack_timing.report([]).startswith("No spoken replies")
    assert quack_timing.summary(timed_reply().record()).startswith("First sound after 7.5 s · pause 2.0 + hearing 0.5")
