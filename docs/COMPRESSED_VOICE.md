# Compressed voice

An optional 4-bit copy of the Qwen3-TTS 1.7B CustomVoice model. It is small enough to share an 8 GB GPU with `hermes3:8b`, and it plays each sentence while still generating it. Speakers and voice styles work as before.

It needs an NVIDIA GPU. Leave it off on the small PC.

## Turn it on

The files are already in `F:\QuackVoice` on the main PC.

1. Close Quack and start it again with **Start Quack.cmd**.
2. Open **Settings → Model & audio**.
3. Under **Speech & expression**, check that **Speech model** is *Qwen3-TTS 1.7B CustomVoice* and **Qwen device** is *CUDA*.
4. Tick **Use the compressed 4-bit voice (faster)**.
5. Next to **Voice folder**, select **Browse** and choose `F:\QuackVoice`. The status should read *Compressed voice ready · Chat model runs on the GPU too*.
6. Optionally select **Preview voice**.
7. Select **Apply settings**.

You do not need to change **Run Ollama on CPU when using a Qwen CUDA voice**. It is ignored while the compressed voice is working and still applies if you turn this off.

To see the effect, turn on **Settings → Extras → Show reply timing in the conversation**.

**To turn it off,** untick the box and apply.

## What changes while it is on

| When | What happens |
| --- | --- |
| You say the wake phrase, or choose Hands-free | The voice and chat model start loading |
| You ask straight after waking | That reply waits a few seconds for the models |
| You say the sleep phrase | Both are unloaded and the GPU is free |
| You close Quack or hide it to the tray | Both are unloaded |
| Manual mode | Models load with the first reply. The chat model unloads after an hour unused |
| The engine fails or files are missing | Quack says so, uses the standard voice and moves chat to the CPU |

## Limits

- **GPU memory is tight.** About 0.4 GB stays free. With a game or another GPU-heavy program open, replies can become very slow. Say the sleep phrase first, or turn this off.
- **If Quack is killed** rather than closed, Ollama can keep the chat model on the GPU for up to an hour. `ollama stop hermes3:8b` frees it.
- **Long text is cut** into pieces of at most 300 characters, because the engine is built with room for about a minute of speech at a time.

## What is in the folder

| Path | Contents |
| --- | --- |
| `engine\qwentts_cpp` | Python wrapper and the compiled engine DLLs |
| `cuda` | NVIDIA's cuBLAS libraries |
| `models` | The 4-bit talker and tokenizer (1.4 GB) |
| `cache` | NVIDIA's compiled-kernel cache |
| `licenses` | Licences of the two engine projects |

About 2 GB in total. The voice process uses Quack's own Python and does not need PyTorch.

## Rebuilding the engine

Only needed for a new PC or a newer engine. There is no published Windows build.

**Sources**

- [qwentts-cpp-python](https://github.com/andimarafioti/qwentts-cpp-python) at `6f756c4`
- [qwentts.cpp](https://github.com/ServeurpersoCom/qwentts.cpp) at `6fae92914045cd83364d2845ceaa0f7969727319`, with submodules. The wrapper refuses other revisions.
- [Qwen3-TTS-GGUF](https://huggingface.co/Serveurperso/Qwen3-TTS-GGUF): `qwen-talker-1.7b-customvoice-Q4_K_M.gguf` and `qwen-tokenizer-12hz-Q4_K_M.gguf`

**Tools**

- Visual Studio 2026 with its C++ tools, CMake and Ninja
- CUDA 13.5 as [redistributable archives](https://developer.download.nvidia.com/compute/cuda/redist/), unpacked into one folder with no installer: `cuda_nvcc`, `cuda_cudart`, `cuda_crt`, `cccl`, `libnvvm`, `libnvptxcompiler`, `libnvfatbin`, `cuda_tileiras`, `libcublas`

**One change to the source,** in `qwentts.cpp\src\pipeline-tts.cpp`: in the `kv_cache_init` call for `pt->talker_kv`, change the cache length `4096` to `1024`. This saves about 600 MB of GPU memory. `MAX_TOKENS` in `quack_gguf.py` must stay below it.

**Build,** from a command prompt that has run `vcvars64.bat`:

```bat
python qwentts-cpp-python\scripts\build_native.py --source qwentts.cpp --build-dir build --backend cuda ^
  --cuda-compiler <cuda>/bin/nvcc.exe --cmake-arg=-GNinja ^
  --cmake-arg=-DCMAKE_CUDA_ARCHITECTURES=86 --cmake-arg=-DCUDAToolkit_ROOT=<cuda>
```

`86` is the RTX 30 series. Use the value for the GPU in that PC.

Then copy `__init__.py`, `_binding.py`, `models.py` and `lib\*.dll` from `qwentts-cpp-python\src\qwentts_cpp` into `engine\qwentts_cpp`, `cublas64_13.dll` and `cublasLt64_13.dll` into `cuda`, and the two model files into `models`.
