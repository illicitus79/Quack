import quack_log


def failure(error):
    try:
        raise error
    except Exception as caught:
        return caught


def test_log_keeps_system_messages_but_not_possible_user_text(tmp_path, monkeypatch):
    path = tmp_path / "quack.log"
    monkeypatch.setattr(quack_log, "LOG_PATH", path)
    quack_log.log_error("turn", failure(RuntimeError("Ollama stopped responding. See http://example.test/x")))
    quack_log.log_error("turn", failure(ValueError("my secret note")))
    text = path.read_text(encoding="utf-8")
    assert "Ollama stopped responding. See [URL]" in text
    assert "ValueError" in text and "my secret note" not in text.replace('failure(ValueError("my secret note"))', "")
    assert "test_log.py" in text


def test_disabled_log_writes_nothing(tmp_path, monkeypatch):
    path = tmp_path / "quack.log"
    monkeypatch.setattr(quack_log, "LOG_PATH", path)
    monkeypatch.setattr(quack_log, "enabled", False)
    quack_log.log_error("turn", failure(RuntimeError("x")))
    assert not path.exists()


def test_log_rotates(tmp_path, monkeypatch):
    path = tmp_path / "quack.log"
    path.write_text("x" * (quack_log.MAX_BYTES + 1), encoding="utf-8")
    monkeypatch.setattr(quack_log, "LOG_PATH", path)
    quack_log.log_error("turn", failure(OSError("disk")))
    assert path.stat().st_size < 1000
    assert (tmp_path / "quack.log.1").stat().st_size > quack_log.MAX_BYTES
