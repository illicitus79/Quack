import pytest

from quack_chat import OllamaChat, ollama_address


class FakeChat(OllamaChat):
    def __init__(self, *responses, **kwargs):
        super().__init__(**kwargs)
        self.payloads = []
        self.responses = list(responses)

    def ensure_server(self):
        pass

    def _request(self, path, payload=None, timeout=90):
        self.payloads.append(payload)
        return self.responses.pop(0)


def answer(text, done_reason="stop"):
    return {"message": {"content": text}, "done_reason": done_reason}


def test_chat_requests_turn_thinking_off():
    chat = FakeChat(answer("Hello."))
    assert chat.reply("Hi") == "Hello."
    assert chat.payloads[0]["think"] is False


def test_history_keeps_the_last_four_exchanges():
    chat = FakeChat(*(answer(f"Reply {number}.") for number in range(6)))
    for number in range(6):
        chat.reply(f"Message {number}")
    assert len(chat.history) == 8
    assert chat.history[0]["content"] == "Message 2"


def test_date_is_sent_only_with_date_questions():
    chat = FakeChat(answer("Monday."), answer("Ha."))
    chat.reply("Is it the weekend yet?")
    assert chat.payloads[0]["messages"][-1]["content"].startswith("Today is ")
    assert chat.history[0]["content"] == "Is it the weekend yet?"
    chat.reply("Tell me a joke.")
    assert chat.payloads[1]["messages"][-1]["content"] == "Tell me a joke."


@pytest.mark.parametrize("value, url, local", [
    ("", "http://127.0.0.1:11434", True),
    ("0.0.0.0", "http://127.0.0.1:11434", True),
    ("0.0.0.0:8080", "http://127.0.0.1:8080", True),
    (":11500", "http://127.0.0.1:11500", True),
    ("localhost:11434/", "http://localhost:11434", True),
    ("192.168.1.20", "http://192.168.1.20:11434", False),
    ("https://ollama.example", "https://ollama.example:443", False),
    ("[::1]:11434", "http://[::1]:11434", True),
    ("nonsense:port", "http://127.0.0.1:11434", True),
])
def test_ollama_address(value, url, local):
    assert ollama_address(value) == (url, local)


def test_remote_server_is_not_started_locally(monkeypatch):
    monkeypatch.setenv("OLLAMA_HOST", "192.168.1.20")
    chat = OllamaChat()
    monkeypatch.setattr(chat, "_reachable", lambda: False)
    with pytest.raises(RuntimeError, match="192.168.1.20"):
        chat.ensure_server()
    assert chat.owned_server is None


def test_notebook_entries_go_with_that_turn_only():
    chat = FakeChat(answer("Tuesday."))
    chat.reply("When do my bin notes say?", entries=["Note: Bins go out Tuesday."])
    system, sent = chat.payloads[0]["messages"]
    assert "could not check" not in system["content"]
    assert "- Note: Bins go out Tuesday." in sent["content"] and sent["content"].endswith("When do my bin notes say?")
    assert chat.history[0]["content"] == "When do my bin notes say?"
