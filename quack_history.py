"""Keep the current conversation between sessions, when the setting asks for it."""
import json
import os

from quack_config import PROJECT


HISTORY_PATH = PROJECT / "data" / "chat_history.json"
MAX_MESSAGES = 8  # The same number the chat keeps in memory.


def load_history(path=None):
    try:
        saved = json.loads((path or HISTORY_PATH).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    if not isinstance(saved, list):
        return []
    history = [
        {"role": message["role"], "content": message["content"]}
        for message in saved
        if isinstance(message, dict) and message.get("role") in ("user", "assistant")
        and isinstance(message.get("content"), str)
    ]
    return history[-MAX_MESSAGES:]


def save_history(history, path=None):
    """Write the conversation, or remove the file when there is none."""
    path = path or HISTORY_PATH
    if not history:
        path.unlink(missing_ok=True)
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(history[-MAX_MESSAGES:], ensure_ascii=False), encoding="utf-8")
    os.replace(temporary, path)
