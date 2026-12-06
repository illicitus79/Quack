import os
import re
import subprocess
import sys
import threading
from pathlib import Path

from quack_config import DEFAULT_PIPER_VOICE, MODEL_DIR, PROJECT, QWEN_MODELS, WHISPER_MODELS
from quack_setup import download_snapshot, safe_detail


PIPER_VOICES = (DEFAULT_PIPER_VOICE, "en_US-lessac-medium", "en_US-amy-medium", "en_US-ryan-high")
WHISPER_FILES = ("config.json", "model.bin", "tokenizer.json")
WHISPER_DOWNLOAD_FILES = (*WHISPER_FILES, "preprocessor_config.json", "vocabulary.*")
QWEN_ACCELERATION_VERSION = "0.3.2"
_PIP_PROGRESS = re.compile(r"Progress (\d+) of (\d+)")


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
    return (path / ".quack-ready").is_file() and _qwen_files_present(path)


def _qwen_files_present(path):
    return ((path / "config.json").is_file() and any(path.glob("*.safetensors"))
            and any((path / "speech_tokenizer").glob("*.safetensors")))


def qwen_runtime_ready(device):
    python = expressive_python(device)
    return python.is_file() and (python.parent.parent / ".quack-ready").is_file()


def qwen_acceleration_ready():
    packages = expressive_python("CUDA").parent.parent / "Lib" / "site-packages"
    return ((packages / f"faster_qwen3_tts-{QWEN_ACCELERATION_VERSION}.dist-info").is_dir()
            and (packages / "faster_qwen3_tts" / "__init__.py").is_file())


def download_whisper(name, report=None):
    if name not in WHISPER_MODELS:
        raise ValueError("Select one of the supported Whisper downloads.")
    publisher = "mobiuslabsgmbh" if name == "large-v3-turbo" else "Systran"
    download_snapshot(f"{publisher}/faster-whisper-{name}", MODEL_DIR / name, WHISPER_DOWNLOAD_FILES, report)
    if whisper_path(name) is None:
        raise RuntimeError("Whisper download is incomplete.")


def download_piper(name, report=None):
    if name not in PIPER_VOICES:
        raise ValueError("Select one of the supported Piper downloads.")
    locale, speaker, quality = name.split("-")
    folder = f"{locale.split('_')[0]}/{locale}/{speaker}/{quality}"
    files = [f"{folder}/{name}{extension}" for extension in (".onnx", ".onnx.json")]
    download_snapshot("rhasspy/piper-voices", MODEL_DIR, files, report)
    if name not in piper_voices():
        raise RuntimeError("Piper download is incomplete.")


def download_qwen(engine, report=None):
    path = qwen_path(engine)
    download_snapshot(QWEN_MODELS[engine], path, ["*.safetensors", "*.json", "*.txt", "*.model", "*.tiktoken"], report)
    if not _qwen_files_present(path):
        raise RuntimeError("Qwen model download is incomplete.")
    (path / ".quack-ready").touch()


def install_qwen_runtime(device, report=None, log=None):
    python = expressive_python(device)
    environment = python.parent.parent
    if not python.is_file():
        console_python = Path(sys.executable).with_name("python.exe")
        _setup_process([str(console_python), "-m", "venv", str(environment)], "Creating the Python environment", report, log)
    marker = environment / ".quack-ready"
    marker.unlink(missing_ok=True)
    torch_index = "https://download.pytorch.org/whl/" + ("cu128" if device == "CUDA" else "cpu")
    pip = [str(python), "-m", "pip", "install"]
    mode = _pip_progress_mode(pip) if report is not None else "off"
    pip += ["--progress-bar", mode]
    _setup_process([*pip, "--index-url", torch_index, "torch", "torchaudio"], f"Installing PyTorch for {device}", report, log)
    # Later Gradio releases can force pip to backtrack against Qwen's pinned Transformers dependencies.
    _setup_process([*pip, "qwen-tts==0.1.1", "gradio==6.17.3"], "Installing Qwen speech dependencies", report, log)
    check = "import torch; from qwen_tts import Qwen3TTSModel; "
    if device == "CUDA":
        check += "assert torch.cuda.is_available(), 'CUDA requires a supported NVIDIA GPU and driver'"
    _setup_process([str(python), "-c", check], f"Validating the Qwen {device} runtime", report, log)
    marker.touch()


def install_qwen_acceleration(report=None, log=None):
    if not qwen_runtime_ready("CUDA"):
        raise RuntimeError("Install the Qwen CUDA runtime first.")
    python = str(expressive_python("CUDA"))
    package = f"faster-qwen3-tts=={QWEN_ACCELERATION_VERSION}"
    _setup_process([python, "-m", "pip", "install", "--no-deps", "--only-binary=:all:", package],
                   "Installing Qwen CUDA acceleration", report, log)
    _setup_process([python, "-c", "from faster_qwen3_tts import FasterQwen3TTS"],
                   "Checking Qwen CUDA acceleration", report, log)


def _pip_progress_mode(pip):
    try:
        help_text = subprocess.run([*pip, "--help"], stdin=subprocess.DEVNULL, capture_output=True,
                                   text=True, errors="replace", timeout=20,
                                   creationflags=subprocess.CREATE_NO_WINDOW).stdout
    except (OSError, subprocess.TimeoutExpired):
        return "off"
    match = re.search(r"(?m)^[ \t]*--progress-bar\b[^\n]*(?:\n[ \t]+[^ \t\n-][^\n]*)*", help_text)
    return "raw" if match and re.search(r"\braw\b", match[0]) else "off"


def _setup_process(args, stage, report, log):
    if report is not None:
        report(stage + "…")
    if log is not None:
        log(stage)
    detail = ""
    with subprocess.Popen(args, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                          encoding="utf-8", errors="replace", creationflags=subprocess.CREATE_NO_WINDOW,
                          env={**os.environ, "PYTHONIOENCODING": "utf-8", "NO_COLOR": "1"}) as process:
        timed_out = threading.Event()

        def expire():
            if process.poll() is None:
                timed_out.set()
                # Windows venv launchers can leave their Python child holding the output pipe.
                try:
                    subprocess.run(["taskkill", "/PID", str(process.pid), "/T", "/F"],
                                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                   creationflags=subprocess.CREATE_NO_WINDOW, timeout=15)
                except (OSError, subprocess.SubprocessError):
                    pass
                finally:
                    if process.poll() is None:
                        process.kill()

        timer = threading.Timer(2400, expire)
        timer.daemon = True
        timer.start()
        try:
            for line in process.stdout:
                line = line.strip()
                progress = _PIP_PROGRESS.fullmatch(line)
                if progress:
                    current, total = map(int, progress.groups())
                    if report is not None and total:
                        report(f"{stage} · Current download", current, total)
                elif line:
                    if log is not None:
                        log(line)
                    if not detail or line.startswith("ERROR:") or not detail.startswith("ERROR:"):
                        detail = line
                    if report is not None and line.startswith(("Downloading ", "Installing collected packages:")):
                        report(stage + "…")
            code = process.wait()
        finally:
            timer.cancel()
    if timed_out.is_set():
        raise RuntimeError(f"{stage} timed out.")
    if code:
        tail = "See the setup log for details." if log is not None else safe_detail(detail)
        raise RuntimeError(f"{stage} failed (exit {code}). {tail}".rstrip())
