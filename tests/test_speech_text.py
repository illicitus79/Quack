import pytest

from quack_chat import ReplyStream, split_sentences
from quack_expression import sentence_tone, wants_slower_repeat
from quack_playback import _reply_command
from quack_wake import WakeGate, words


def test_split_sentences():
    assert list(split_sentences("It costs $3.50 today. Dr. Smith said hi! Version 2.0 is out.")) == [
        "It costs $3.50 today.", "Dr. Smith said hi!", "Version 2.0 is out.",
    ]


def test_reply_stream_emits_completed_sentences_and_drops_trailer():
    sentences = []
    stream = ReplyStream(sentences.append)
    assert not stream.feed("Hello there. How are")
    assert sentences == ["Hello there."]
    assert stream.feed(" you?\nRecap: greeting")
    stream.finish(stream.text.strip())
    assert sentences == ["Hello there.", "How are you?"]


def test_wake_gate():
    gate = WakeGate("Hey Quack", "Go to sleep")
    assert gate.hear("what time is it") == (None, "")
    assert gate.hear("Hey Quack, what time is it?") == ("wake", "what time is it?")
    assert gate.hear("tell me a joke") == (None, "tell me a joke")
    assert gate.hear("Go to sleep.") == ("sleep", "")
    with pytest.raises(ValueError):
        WakeGate("same", "same")


@pytest.mark.parametrize("text, command", [
    ("Quack, stop.", "stop"), ("pause", "pause"), ("continue", "resume"),
    ("stop stop stop", "stop"), ("please stop the car", None),
])
def test_reply_command(text, command):
    assert _reply_command(words(text)) == command


def test_expression():
    assert wants_slower_repeat("Can you say that again, slower?")
    assert not wants_slower_repeat("Drive slower.")
    assert sentence_tone("Congratulations on the new job!") == "Cheerful"
    assert sentence_tone("The shop opens at nine.") == "Neutral"


def test_long_answers_are_voiced_a_line_or_sentence_at_a_time():
    from quack_chat import speech_pieces

    answer = "Here are your notes:\n1. Buy milk\n2. Call the bank. Ask about fees."
    assert list(speech_pieces(answer)) == ["Here are your notes:", "1. Buy milk", "2. Call the bank.", "Ask about fees."]
    assert list(speech_pieces("alpha beta, gamma delta epsilon", limit=14)) == ["alpha beta,", "gamma delta", "epsilon"]
    assert list(speech_pieces("x" * 25, limit=10)) == ["x" * 10, "x" * 10, "x" * 5]
    assert list(speech_pieces("  \n ")) == []
