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
