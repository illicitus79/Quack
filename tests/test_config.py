import json

from quack_config import Settings, load_settings, save_settings


def test_missing_or_broken_file_gives_defaults(tmp_path):
    assert load_settings(tmp_path / "none.json") == Settings()
    (tmp_path / "bad.json").write_text("{", encoding="utf-8")
    assert load_settings(tmp_path / "bad.json") == Settings()


def test_invalid_and_unknown_values_are_ignored(tmp_path):
    path = tmp_path / "settings.json"
    path.write_text(json.dumps({
        "wake_phrase": "Apple Pie", "reply_volume": 500, "whisper_device": "TPU",
        "awake_music": "yes", "something_new": 1,
    }), encoding="utf-8")
    assert load_settings(path) == Settings(wake_phrase="Apple Pie")


def test_round_trip(tmp_path):
    settings = Settings(chat_model="hermes3:8b", reply_volume=12)
    save_settings(settings, tmp_path / "settings.json")
    assert load_settings(tmp_path / "settings.json") == settings
