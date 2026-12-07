# Implementation log

Tracks the work from [IMPROVEMENTS.md](IMPROVEMENTS.md) on the `dev` branch. Each entry is added in the same commit as the change.

## Test environment

- Main PC: Windows 11, RTX 3060 Ti 8 GB, Python 3.13 in `.venv`, Ollama 0.40.20.
- Chat models tried: `hermes3:8b` (daily model on the main PC), `granite3.1-moe:3b` (the small PC's model), `qwen3.5:4b` (installed, thinks by default).
- **Not covered here:** nothing has been run on the N150 itself. Use the release checklist in the plan before relying on it there.

## Status

| ID | Item | Status |
| --- | --- | --- |
| R3 | Automated tests | Done |

## Decisions and notes

### R3. Automated tests

- Added `tests/` with pytest covering the planner, notebook commands, wake gate, reply commands, sentence splitting, expression cues and settings loading. No microphone, Ollama or models are needed.
- Written first, against the unchanged code (32 passed), so later items are checked against existing behavior.
- **Decision:** pytest lives in `requirements-dev.txt`, not `requirements.txt`. The small PC never needs it to run Quack. To run the tests: `.venv\Scripts\python.exe -m pip install -r requirements-dev.txt`, then `.venv\Scripts\python.exe -m pytest`.
