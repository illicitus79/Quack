from quack_history import load_history, save_history


def test_round_trip_and_clear(tmp_path):
    path = tmp_path / "history.json"
    history = [{"role": "user" if n % 2 == 0 else "assistant", "content": f"message {n}"} for n in range(10)]
    save_history(history, path)
    assert load_history(path) == history[-8:]
    save_history([], path)
    assert not path.exists()
    save_history([], path)
    assert load_history(path) == []


def test_damaged_files_are_ignored(tmp_path):
    path = tmp_path / "history.json"
    for content in ("{", '{"role": "user"}', '[{"role": "system", "content": "x"}, 3, {"role": "user"}]'):
        path.write_text(content, encoding="utf-8")
        assert load_history(path) == []
