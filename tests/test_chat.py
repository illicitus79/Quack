from quack_chat import OllamaChat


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
