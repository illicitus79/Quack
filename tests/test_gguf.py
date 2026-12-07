"""The compressed voice, with a stand-in engine in a real child process."""
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

import quack_gguf
from quack_gguf import CompressedVoice, StreamedAudio, missing_files

PROJECT = Path(quack_gguf.__file__).parent
# Speaks one chunk per word. "slow" pauses between chunks, "broken" fails.
FAKE_PROCESS = """
import sys, time
import numpy as np
import quack_gguf

class Voice:
    def stream(self, *, text, speaker, instruct=None, max_new_tokens):
        if text == "broken":
            raise ValueError("no such voice")
        for word in text.split():
            if text.startswith("slow"):
                time.sleep(0.1)
            yield np.full(240, 0.5, dtype=np.float32), 24000

def load(folder):
    if folder.name == "unloadable":
        raise OSError("missing library")
    return Voice()

quack_gguf._serve(sys.argv[1], quack_gguf._private_stdin(), load=load)
"""


class FakeVoice(CompressedVoice):
    def _launch(self):
        return subprocess.Popen(
            [sys.executable, "-u", "-c", FAKE_PROCESS, str(self.folder)], cwd=PROJECT,
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, encoding="utf-8",
        )


def read_all(audio):
    pieces = []
    while pcm := audio.readframes(480):
        pieces.append(pcm)
    return b"".join(pieces)


@pytest.fixture
def voice(tmp_path):
    voice = FakeVoice(tmp_path)
    yield voice
    voice.close()


def test_missing_files(tmp_path):
    assert len(missing_files(tmp_path)) == len(quack_gguf.NEEDED_FILES)
    for name in quack_gguf.NEEDED_FILES:
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / name).touch()
    assert missing_files(tmp_path) == []


def test_streams_sentences_from_one_process(voice):
    first = voice.stream("one two three", "Vivian", None)
    process = voice.process.pid
    second = voice.stream("four five", "Vivian", "Warmly.")
    assert len(read_all(first)) == 3 * 480 and len(read_all(second)) == 2 * 480
    assert first.seconds == pytest.approx(0.03) and first.generate is not None and first.error is None
    assert first.load > 0 and voice.process.pid == process and not voice.failed


def test_cancel_stops_generating_and_keeps_the_model(voice):
    slow = voice.stream("slow " + "word " * 50, "Vivian", None)
    process = voice.process.pid
    voice.cancel()
    began = time.monotonic()
    assert len(read_all(voice.stream("quick reply", "Vivian", None))) == 2 * 480
    assert time.monotonic() - began < 2 and voice.process.pid == process
    assert slow.done


def test_cancelled_before_the_first_audio(voice):
    voice.stream("warm up", "Vivian", None)
    stop = threading.Event()
    threading.Timer(0.02, stop.set).start()
    assert voice.stream("slow words here", "Vivian", None, cancelled=stop) is None
    assert voice.stream("anything", "Vivian", None, cancelled=stop) is None
    assert not voice.failed


def test_unload_frees_the_process_and_the_next_sentence_reloads(voice):
    voice.stream("one", "Vivian", None)
    process = voice.process
    voice.unload()
    assert process.wait(5) is not None and voice.process is None
    assert read_all(voice.stream("two", "Vivian", None)) and not voice.failed


def test_a_failing_engine_is_reported(voice, tmp_path):
    with pytest.raises(RuntimeError, match="no such voice"):
        voice.stream("broken", "Vivian", None)
    assert "no such voice" in voice.failed

    unloadable = FakeVoice(tmp_path / "unloadable")
    try:
        with pytest.raises(RuntimeError, match="could not load"):
            unloadable.stream("hello", "Vivian", None)
    finally:
        unloadable.close()


def test_playback_stops_waiting_when_cancelled():
    stop = threading.Event()
    audio = StreamedAudio(stop)
    audio.feed(bytes(10))
    threading.Timer(0.05, stop.set).start()
    assert audio.readframes(480) == b""
