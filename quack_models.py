import os
import subprocess
import sys
from pathlib import Path

from quack_config import DEFAULT_PIPER_VOICE, MODEL_DIR, PROJECT, QWEN_MODELS, WHISPER_MODELS


PIPER_VOICES = (DEFAULT_PIPER_VOICE, "en_US-lessac-medium", "en_US-amy-medium", "en_US-ryan-high")
WHISPER_FILES = ("config.json", "model.bin", "tokenizer.json")


def expressive_python(device):
    return PROJECT / ".venv-expressive" / device.lower() / "Scripts" / "python.exe"


def whisper_path(name):
    if name and not any(separator in name for separator in ("/", "\\", ":")) and name not in (".", ".."):
        folder = MODEL_DIR / name
        if all((folder / file).is_file() for file in WHISPER_FILES):
            return folder
    return None


def whisper_choices():
    models = list(WHISPER_MODELS)
    if MODEL_DIR.is_dir():
        models.extend(sorted(folder.name for folder in MODEL_DIR.iterdir()
                             if folder.name not in models and whisper_path(folder.name)))
    return models


def piper_voices():
    return {
        path.stem: path for path in sorted(MODEL_DIR.rglob("*.onnx"))
        if path.with_suffix(".onnx.json").is_file()
    }


def piper_choices():
    return list(dict.fromkeys((*PIPER_VOICES, *piper_voices())))


def qwen_path(engine):
    return MODEL_DIR / "qwen" / QWEN_MODELS[engine].split("/", 1)[1]


def qwen_downloaded(engine):
    path = qwen_path(engine)
    return (path / ".quack-ready").is_file() and (path / "config.json").is_file()


def qwen_runtime_ready(device):
    python = expressive_python(device)
    return python.is_file() and (python.parent.parent / ".quack-ready").is_file()


def download_whisper(name):
    if name not in WHISPER_MODELS:
        raise ValueError("Select one of the supported Whisper downloads.")
    from faster_whisper.utils import download_model

    destination = MODEL_DIR / name
    download_model(name, output_dir=str(destination), use_auth_token=False)
    if not all((destination / file).is_file() for file in WHISPER_FILES):
        raise RuntimeError("Whisper download is incomplete.")


def download_piper(name):
    if name not in PIPER_VOICES:
        raise ValueError("Select one of the supported Piper downloads.")
    from piper.download_voices import download_voice

    MODEL_DIR.mkdir(parents=True, exist_ok=True)
    download_voice(name, MODEL_DIR)
    if name not in piper_voices():
        raise RuntimeError("Piper download is incomplete.")


def download_qwen(engine):
    from huggingface_hub import snapshot_download

    path = qwen_path(engine)
    snapshot_download(QWEN_MODELS[engine], local_dir=path, token=False,
                      allow_patterns=["*.safetensors", "*.json", "*.txt", "*.model", "*.tiktoken"])
    tokenizer = path / "speech_tokenizer"
    if not (path / "config.json").is_file() or not any(path.glob("*.safetensors")) or not any(tokenizer.glob("*.safetensors")):
        raise RuntimeError("Qwen model download is incomplete.")
    (path / ".quack-ready").touch()


def install_qwen_runtime(device):
    python = expressive_python(device)
    environment = python.parent.parent
    if not python.is_file():
        console_python = Path(sys.executable).with_name("python.exe")
        _setup_process([str(console_python), "-m", "venv", str(environment)])
    marker = environment / ".quack-ready"
    marker.unlink(missing_ok=True)
    torch_index = "https://download.pytorch.org/whl/" + ("cu128" if device == "CUDA" else "cpu")
    _setup_process([str(python), "-m", "pip", "install", "--index-url", torch_index, "torch", "torchaudio"])
    # Later Gradio releases can force pip to backtrack against Qwen's pinned Transformers dependencies.
    _setup_process([str(python), "-m", "pip", "install", "qwen-tts==0.1.1", "gradio==6.17.3"])
    check = "import torch; from qwen_tts import Qwen3TTSModel; "
    if device == "CUDA":
        check += "assert torch.cuda.is_available(), 'CUDA requires a supported NVIDIA GPU and driver'"
    _setup_process([str(python), "-c", check])
    marker.touch()


def _setup_process(args):
    result = subprocess.run(args, stdin=subprocess.DEVNULL, capture_output=True, text=True,
                            encoding="utf-8", errors="replace", timeout=2400,
                            creationflags=subprocess.CREATE_NO_WINDOW,
                            env={**os.environ, "PYTHONIOENCODING": "utf-8"})
    if result.returncode:
        details = (result.stderr or result.stdout).strip().splitlines()[-5:]
        raise RuntimeError("Qwen setup failed. " + " ".join(details))
