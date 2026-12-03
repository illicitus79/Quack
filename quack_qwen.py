import base64
import json
import os
import queue
import subprocess
import sys
import threading

from quack_models import expressive_python, qwen_path


PREFIX = "QUACK_TTS "


class QwenVoice:
    def __init__(self, settings):
        self.settings = settings
        self.process = None
        self.closed = False

    def _start(self):
        if self.closed:
            raise RuntimeError("The voice engine has closed.")
        device = self.settings.qwen_device
        process = subprocess.Popen(
            [str(expressive_python(device)), "-u", __file__, str(qwen_path(self.settings.speech_engine)), device],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            creationflags=subprocess.CREATE_NO_WINDOW, text=True, encoding="utf-8",
            env={**os.environ, "PYTHONIOENCODING": "utf-8", "HF_HUB_OFFLINE": "1", "TRANSFORMERS_OFFLINE": "1"},
        )
        self.process = process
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

    def to_wav(self, text, *, context="", previous="", slower=False):
        process = self.process
        if process is None or process.poll() is not None:
            process, answers = self._start()
        else:
            answers = self.answers
        instruction = self.settings.voice_instruction(text, context=context, previous=previous, slower=slower)
        request = {"text": text, "speaker": self.settings.qwen_speaker, "instruct": instruction}
        try:
            process.stdin.write(json.dumps(request) + "\n")
            process.stdin.flush()
            response = answers.get(timeout=240)
        except (OSError, ValueError, queue.Empty) as error:
            self._stop()
            raise RuntimeError("Qwen speech did not respond. Try Piper or a faster device.") from error
        if response is None:
            self._stop()
            raise RuntimeError("Qwen speech closed before producing audio. Check available memory or try Piper.")
        result = json.loads(response)
        if "error" in result:
            raise RuntimeError(result["error"])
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


def _serve(model_path, device):
    protocol = sys.stdout
    sys.stdout = sys.stderr  # Library output is separate from the JSON protocol.
    model = None
    for line in sys.stdin:
        try:
            request = json.loads(line)
            if model is None:
                import torch
                from qwen_tts import Qwen3TTSModel

                cuda = device == "CUDA"
                if cuda and not torch.cuda.is_available():
                    raise RuntimeError("Qwen CUDA requires a supported NVIDIA GPU and driver.")
                dtype = (torch.bfloat16 if torch.cuda.is_bf16_supported() else torch.float16) if cuda else torch.float32
                model = Qwen3TTSModel.from_pretrained(
                    model_path, device_map="cuda:0" if cuda else "cpu", dtype=dtype,
                    attn_implementation="sdpa", local_files_only=True,
                )
            import io
            import soundfile as sf

            wavs, rate = model.generate_custom_voice(
                text=request["text"], language="English", speaker=request["speaker"], instruct=request["instruct"],
            )
            output = io.BytesIO()
            sf.write(output, wavs[0], rate, format="WAV", subtype="PCM_16")
            result = {"wav": base64.b64encode(output.getvalue()).decode("ascii")}
        except Exception as error:
            result = {"error": f"Qwen speech failed: {error}"}
        print(PREFIX + json.dumps(result), file=protocol, flush=True)


if __name__ == "__main__":
    _serve(*sys.argv[1:])
