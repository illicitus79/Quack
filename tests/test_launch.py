from quack_launch import record_requirements, requirements_installed


def test_requirements_stamp(tmp_path):
    requirements, stamp = tmp_path / "requirements.txt", tmp_path / "stamp"
    requirements.write_bytes(b"sounddevice\r\npiper-tts==1.8.0\r\n")
    assert not requirements_installed(stamp, requirements)
    record_requirements(stamp, requirements)
    assert requirements_installed(stamp, requirements)
    requirements.write_bytes(b"sounddevice\npiper-tts==1.8.0\n")
    assert requirements_installed(stamp, requirements)
    requirements.write_bytes(b"sounddevice\npiper-tts==1.9.0\n")
    assert not requirements_installed(stamp, requirements)


def test_selected_models_are_enough(monkeypatch):
    import quack_audio
    from quack_launch import speech_ready

    monkeypatch.setattr(quack_audio, "audio_is_ready", lambda: False)
    monkeypatch.setattr(quack_audio, "transcription_ready", lambda settings: True)
    monkeypatch.setattr(quack_audio, "playback_ready", lambda settings: True)
    assert speech_ready()
    monkeypatch.setattr(quack_audio, "playback_ready", lambda settings: False)
    assert not speech_ready()
