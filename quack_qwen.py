import base64
import json
import os
import queue
import subprocess
import sys
import threading
import time

from quack_models import expressive_python, qwen_acceleration_ready, qwen_path


PREFIX = "QUACK_TTS "
RESPONSE_TIMEOUT = 240
CANCELLED = object()  # The caller stopped waiting. The answer is still on its way.


def _wait_for_response(answers, cancelled):
    if cancelled is None:
        return answers.get(timeout=RESPONSE_TIMEOUT)
    deadline = time.monotonic() + RESPONSE_TIMEOUT
    while not cancelled.is_set():
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise queue.Empty
        try:
            return answers.get(timeout=min(0.1, remaining))
        except queue.Empty:
            continue
    return CANCELLED


class QwenVoice:
    def __init__(self, settings, on_notice=None):
        self.settings = settings
        self.on_notice = on_notice
        wants_acceleration = settings.qwen_cuda_voice and settings.accelerated_qwen_cuda
        self.accelerated = wants_acceleration and qwen_acceleration_ready()
        if wants_acceleration and not self.accelerated and on_notice is not None:
            on_notice("Qwen CUDA acceleration is missing. Using standard speech synthesis.")
        self.process = None
        self.unwanted = 0  # Answers to cancelled requests that have not arrived yet.
        self.closed = False
        self.last_timing = {}  # Seconds the voice process spent loading and generating.

    def _start(self):
        if self.closed:
            raise RuntimeError("The voice engine has closed.")
        device = self.settings.qwen_device
        backend = "accelerated" if self.accelerated else "standard"
        process = subprocess.Popen(
            [str(expressive_python(device)), "-u", __file__, str(qwen_path(self.settings.speech_engine)), device, backend],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            creationflags=subprocess.CREATE_NO_WINDOW, text=True, encoding="utf-8",
            env={**os.environ, "PYTHONIOENCODING": "utf-8", "HF_HUB_OFFLINE": "1", "TRANSFORMERS_OFFLINE": "1"},
        )
        self.process = process
        self.unwanted = 0
        if self.closed:
            process.terminate()
            raise RuntimeError("The voice engine has closed.")
        self.answers = queue.Queue()
        threading.Thread(target=self._read, args=(process, self.answers), daemon=True).start()
        return process, self.answers

    @staticmethod
    def _read(process, answers):
        try:
            for line in process.stdout:
                if line.startswith(PREFIX):
                    answers.put(line[len(PREFIX):])
        finally:
            process.stdout.close()
            answers.put(None)

    def to_wav(self, text, *, context="", previous="", slower=False, cancelled=None):
        instruction = self.settings.voice_instruction(text, context=context, previous=previous, slower=slower)
        request = {"text": text, "speaker": self.settings.qwen_speaker, "instruct": instruction}
        try:
            return self._request_audio(request, cancelled)
        except RuntimeError:
            if not self.accelerated or self.closed or (cancelled is not None and cancelled.is_set()):
                raise
            self.accelerated = False
            self._stop()
            if self.on_notice is not None:
                self.on_notice("Qwen CUDA acceleration failed. Quack is retrying with standard speech synthesis.")
            return self._request_audio(request, cancelled)

    def _request_audio(self, request, cancelled):
        if cancelled is not None and cancelled.is_set():
            return None
        process = self.process
        if process is None or process.poll() is not None:
            process, answers = self._start()
        else:
            answers = self.answers
        try:
            process.stdin.write(json.dumps(request) + "\n")
            process.stdin.flush()
            # Answers come in order, so ones left over from a stopped reply arrive first.
            for remaining in range(self.unwanted + 1, 0, -1):
                response = _wait_for_response(answers, cancelled)
                if response is CANCELLED or response is None:
                    break
        except (OSError, ValueError, queue.Empty) as error:
            self._stop()
            raise RuntimeError("Qwen speech did not respond. Try Piper or a faster device.") from error
        if response is CANCELLED:
            # Let the voice finish that sentence. Closing it would mean loading the model again.
            self.unwanted = remaining
            return None
        self.unwanted = 0
        if cancelled is not None and cancelled.is_set():
            return None
        if response is None:
            self._stop()
            raise RuntimeError("Qwen speech closed before producing audio. Check available memory or try Piper.")
        result = json.loads(response)
        if "error" in result:
            raise RuntimeError(result["error"])
        self.last_timing = {"load": result.get("load", 0.0), "generate": result.get("generate", 0.0)}
        return base64.b64decode(result["wav"], validate=True)

    def _stop(self):
        process, self.process = self.process, None
        if process is not None:
            if process.poll() is None:
                process.terminate()
            try:
                process.stdin.close()
            except OSError:
                pass

    def close(self):
        self.closed = True
        self._stop()


def _serve(model_path, device, backend="standard"):
    protocol = sys.stdout
    sys.stdout = sys.stderr  # Library output is separate from the JSON protocol.
    model = None
    for line in sys.stdin:
        try:
            request = json.loads(line)
            began = time.perf_counter()
            loaded = model is not None
            if model is None:
                import torch

                cuda = device == "CUDA"
                if cuda and not torch.cuda.is_available():
                    raise RuntimeError("Qwen CUDA requires a supported NVIDIA GPU and driver.")
                dtype = (torch.bfloat16 if torch.cuda.is_bf16_supported() else torch.float16) if cuda else torch.float32
                if cuda and backend == "accelerated":
                    from faster_qwen3_tts import FasterQwen3TTS

                    model = FasterQwen3TTS.from_pretrained(
                        model_path, device="cuda:0", dtype=dtype, attn_implementation="sdpa",
                        max_seq_len=1024, local_files_only=True,
                    )
                else:
                    from qwen_tts import Qwen3TTSModel

                    model = Qwen3TTSModel.from_pretrained(
                        model_path, device_map="cuda:0" if cuda else "cpu", dtype=dtype,
                        attn_implementation="sdpa", local_files_only=True,
                    )
            import io
            import soundfile as sf

            generating = time.perf_counter()
            wavs, rate = model.generate_custom_voice(
                text=request["text"], language="English", speaker=request["speaker"], instruct=request["instruct"],
            )
            output = io.BytesIO()
            sf.write(output, wavs[0], rate, format="WAV", subtype="PCM_16")
            result = {
                "wav": base64.b64encode(output.getvalue()).decode("ascii"),
                "load": 0.0 if loaded else round(generating - began, 2),
                "generate": round(time.perf_counter() - generating, 2),
            }
        except Exception as error:
            result = {"error": f"Qwen speech failed: {error}"}
        print(PREFIX + json.dumps(result), file=protocol, flush=True)


if __name__ == "__main__":
    _serve(*sys.argv[1:])
