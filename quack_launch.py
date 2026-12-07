"""Checks used by the .cmd launchers. Exit code 0 means nothing needs doing."""
import hashlib
import sys
from pathlib import Path


REQUIREMENTS = Path(__file__).resolve().parent / "requirements.txt"
STAMP = Path(sys.prefix) / "quack-requirements.sha256"


def fingerprint(path=REQUIREMENTS):
    # Line endings differ between a clone and a ZIP download.
    return hashlib.sha256(b"\n".join(path.read_bytes().split())).hexdigest()


def requirements_installed(stamp=STAMP, requirements=REQUIREMENTS):
    try:
        return stamp.read_text(encoding="ascii").strip() == fingerprint(requirements)
    except OSError:
        return False


def record_requirements(stamp=STAMP, requirements=REQUIREMENTS):
    stamp.write_text(fingerprint(requirements), encoding="ascii")


def speech_ready():
    """Setup only downloads the default models, so either they or the selected ones will do."""
    from quack_audio import audio_is_ready, playback_ready, transcription_ready
    from quack_config import load_settings

    settings = load_settings()
    return (transcription_ready(settings) and playback_ready(settings)) or audio_is_ready()


def main(command):
    if command == "speech":
        return 0 if speech_ready() else 1
    if command == "requirements":
        return 0 if requirements_installed() else 1
    if command == "record":
        record_requirements()
        return 0
    raise SystemExit(f"Unknown launcher check: {command}")


if __name__ == "__main__":
    sys.exit(main(*sys.argv[1:]))
