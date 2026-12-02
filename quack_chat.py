import json
import os
import shutil
import subprocess
import threading
import time
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import ProxyHandler, Request, build_opener

from quack_config import DEFAULT_CHAT_MODEL

MODEL = DEFAULT_CHAT_MODEL
SYSTEM_PROMPT = (
    "You are Quack, a friendly voice assistant. Answer in natural spoken English, "
    "usually in one to three short sentences. Use plain text with no Markdown. "
    "The app handles notes and lists separately. You have no access to saved data. "
    "Never claim that you saved, changed, deleted, or retrieved anything. "
    "For help finding saved notes or lists, direct the user to Notes & lists in Quack."
)


class OllamaChat:
    def __init__(self, model=MODEL):
        self.model = model
        self.history = []
        self.opener = build_opener(ProxyHandler({}))
        self.owned_server = None
        self.server_lock = threading.Lock()
        self.closed = False

    def _request(self, path, payload=None, timeout=90):
        body = None if payload is None else json.dumps(payload).encode("utf-8")
        req = Request(
            f"http://127.0.0.1:11434{path}", data=body,
            headers={"Content-Type": "application/json"},
        )
        with self.opener.open(req, timeout=timeout) as response:
            return json.load(response)

    def _reachable(self):
        try:
            return bool(self._request("/api/version", timeout=1).get("version"))
        except (URLError, OSError, ValueError):
            return False

    def ensure_server(self):
        if self._reachable():
            return
        with self.server_lock:
            if self.closed:
                raise RuntimeError("The Ollama session has closed.")
            if self.owned_server is None or self.owned_server.poll() is not None:
                installed = Path(os.environ.get("LOCALAPPDATA", "")) / "Programs/Ollama/ollama.exe"
                executable = shutil.which("ollama") or (str(installed) if installed.is_file() else None)
                if executable is None:
                    raise RuntimeError("Ollama could not be found. Open Ollama and try again.")
                self.owned_server = subprocess.Popen(
                    [executable, "serve"], stdin=subprocess.DEVNULL,
                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                    creationflags=subprocess.CREATE_NO_WINDOW,
                    env={**os.environ, "OLLAMA_HOST": "127.0.0.1:11434", "OLLAMA_NO_CLOUD": "1"},
                )
        deadline = time.monotonic() + 10
        while not self.closed and time.monotonic() < deadline:
            if self._reachable():
                return
            time.sleep(0.25)
        raise RuntimeError("Could not reach local Ollama. Open Ollama and try again.")

    def list_models(self):
        self.ensure_server()
        models = self._request("/api/tags", timeout=8).get("models", [])
        local = set()
        for model in models:
            name = model.get("name") or model.get("model")
            if name and not name.lower().endswith(":cloud") and not (model.get("remote_host") or model.get("remote_model")):
                local.add(name)
        return sorted(local, key=str.casefold)

    def reply(self, text):
        self.ensure_server()
        user = {"role": "user", "content": text}
        messages = [{"role": "system", "content": SYSTEM_PROMPT}, *self.history, user]
        try:
            response = self._request("/api/chat", {
                "model": self.model, "messages": messages, "stream": False,
                "keep_alive": "5m",
                "options": {"num_ctx": 2048, "num_predict": 160},
            })
        except HTTPError as error:
            if error.code == 404:
                raise RuntimeError(f"Ollama could not find {self.model}. Select an installed model in Settings.") from error
            raise RuntimeError(f"Ollama returned HTTP {error.code}. Check Ollama and try again.") from error
        except (URLError, OSError) as error:
            raise RuntimeError("Ollama stopped responding. Try again once it is ready.") from error
        answer = response.get("message", {}).get("content", "").strip()
        if not answer:
            raise RuntimeError("Ollama returned an empty reply. Try again.")
        self.history = (self.history + [user, {"role": "assistant", "content": answer}])[-8:]
        return answer

    def clear(self):
        self.history.clear()

    def close(self):
        with self.server_lock:
            self.closed = True
            if self.owned_server is not None and self.owned_server.poll() is None:
                self.owned_server.terminate()
