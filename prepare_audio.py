import os

from quack_audio import MODEL_DIR, VOICE_NAME, VOICE_PATH, WHISPER_DIR, WHISPER_FILES, audio_is_ready


def prepare():
    os.environ["HF_HUB_DISABLE_XET"] = "1"
    os.environ["HF_HUB_DISABLE_TELEMETRY"] = "1"
    from huggingface_hub import hf_hub_download

    for name in WHISPER_FILES:
        if not (WHISPER_DIR / name).is_file():
            print(f"Downloading Whisper {name}...", flush=True)
            hf_hub_download("Systran/faster-whisper-tiny.en", name, local_dir=WHISPER_DIR)
    for name in (VOICE_NAME, VOICE_NAME + ".json"):
        if not (VOICE_PATH.parent / name).is_file():
            print(f"Downloading Piper {name}...", flush=True)
            folder = VOICE_PATH.parent.relative_to(MODEL_DIR).as_posix()
            hf_hub_download("rhasspy/piper-voices", f"{folder}/{name}", local_dir=MODEL_DIR)
    if not audio_is_ready():
        raise RuntimeError("Speech setup is incomplete. Rerun Setup Quack.cmd.")
    print("Quack voice setup is ready.", flush=True)


if __name__ == "__main__":
    prepare()
