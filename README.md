# 89-Times — RetroTV Game Generator

```
  ██████╗ █████╗        ████████╗██╗███╗   ███╗███████╗███████╗
  ██╔══██╗╚════╝           ██╔══╝██║████╗ ████║██╔════╝██╔════╝
  ╚═════╝ ▓▓▓▓▓   ░░░░░    ║ ██╗ ██║██╔████╔██║█████╗  ███████╗
  > _     ▓▓▓▓▓   ░░░░░    ║ ╚═╝ ██║██║╚██╔╝██║██╔══╝  ╚════██║
  ▄▄▄▄▄▄▄▄▄▄▄▄▄▄▄▄▄▄▄▄▄    ╚════╝╚═╝╚═╝ ╚═╝ ╚═╝███████╗███████║
  [  RETRO TV  •  READY ]                       ╚══════╝╚══════╝
```

> **Type a command. Get a game. It's 1989 again.**

---

## What it does

89-Times is a terminal application that turns a plain-English command into a
playable retro Pygame game — no sprites, no assets, no fuss. Type something
like `run SpaceInvaders` into the CRT-green prompt, and the app forwards your
request to a locally-running LLM server. The model returns a complete,
self-contained Python/Pygame script which is saved to your personal game
library and launched immediately in a new window.

The interface is built with [Textual](https://textual.textualize.io/) and styled
to look like a green-on-black 1980s computer terminal, scanlines and all.

---

## Requirements

| Component | Version |
|-----------|---------|
| Python    | 3.14 (see `.python-version`) |
| Textual   | ≥ 8.2, < 9 |
| Pygame    | ≥ 2.5, < 3 |
| requests  | ≥ 2.31, < 3 |

A local OpenAI-compatible LLM server must be running before you launch the app
(see **Backend setup** below).

---

## Installation

```bash
# 1. Clone the repository
git clone https://github.com/your-org/89-Times.git
cd 89-Times

# 2. Create a virtual environment
python -m venv .venv
source .venv/bin/activate   # Windows: .venv\Scripts\activate

# 3. Install dependencies
pip install -r requirements.txt
# — or, if you use uv —
uv pip install -r requirements.txt
```

---

## Backend setup

89-Times expects a local OpenAI-compatible API server at
`http://localhost:8080` that accepts `POST /v1/chat/completions`.

Several projects expose this interface. Pick whichever fits your hardware:

**llama.cpp**
```bash
./llama-server -m path/to/model.gguf --host 0.0.0.0 --port 8080
```

**mlx-lm** (Apple Silicon)
```bash
mlx_lm.server --model mlx-community/Mistral-7B-Instruct-v0.3-4bit --port 8080
```

**lemonade** (AMD / ROCm)
```bash
lemonade serve --model <model-id> --port 8080
```

Any server that honours `POST /v1/chat/completions` with a `messages` array
(system + user roles) and returns the standard `choices[0].message.content`
response will work.

> **Tip:** Once the app starts it checks `/health` on the backend. If the
> server is unreachable you will see a warning in the status bar, but the app
> still opens so you can explore saved games.

### Ollama backend

[Ollama](https://ollama.ai) can be used as an alternative (or complementary)
backend.  This is especially useful when you want a larger model on a remote
server to repair code that a smaller local model produced.

1. Install and start Ollama:
   ```bash
   ollama serve                       # default: http://localhost:11434
   ollama pull qwen3:8b               # or any model you prefer
   ```

2. Enable it in `~/.retrotv/config.toml`:
   ```toml
   fix_backend = "ollama"             # route fix requests to Ollama

   [ollama]
   enabled     = true
   url         = "http://localhost:11434"
   model       = "qwen3:8b"
   # think     = true                 # for thinking-model support
   ```

3. In the app, manage Ollama models from the prompt:
   ```
   ollama status          # check connection
   ollama list            # list available models
   ollama pull qwen3:14b  # download a new model
   ```

**Routing rules:**

| Setting | Behaviour |
|---------|-----------|
| `fix_backend = "local"` (default) | All requests go to the primary `backend_url` server |
| `fix_backend = "ollama"` | Fix/debug-loop requests route to Ollama; generation stays local |
| `fallback_model = "ollama:qwen3:14b"` | The final fallback retry uses Ollama with the specified model |

The `ollama:` prefix works anywhere a model name is accepted — including
`fallback_model` in the config file.

---

## Running the app

```bash
python main.py
```

The terminal switches to the retro CRT interface. The status bar at the top
shows the backend state; the scrollable output area occupies the middle; the
`>_` prompt sits at the bottom.

### Command reference

| Command | What it does |
|---------|--------------|
| `run BreakOut` | Generate and immediately launch a BreakOut game |
| `create SpaceInvaders` | Same — `create`, `make`, `generate`, `play`, `new`, `start` all work |
| `run easy Tetris` | Generate with a difficulty hint (`easy`, `medium`, `hard`) |
| `list` | Show all games you have saved so far |
| `dataset list` | Show the local LoRA training dataset |
| `dataset analyze` | Analyze token lengths and projected chunking for training |
| `dataset train` | Start a LoRA training run with live progress in the UI |
| `dataset train resume` | Continue training from the latest saved adapter checkpoint |
| `dataset train status` | Show the current or most recent training status |
| `dataset train logs` | Tail the current or most recent training log |
| `dataset train stop` | Stop the active training run |
| `load BreakOut` | Re-launch a previously saved game without regenerating |
| `improve BreakOut` | Ask the model to improve a saved game, then replace it if the new version launches cleanly |
| `improve BreakOut with better enemy AI and score combos` | Same, but with extra direction for the improvement pass |
| `preview BreakOut` | Print the saved script to the output area |
| `delete BreakOut` | Remove a saved game from the library |
| `config` | Display current backend configuration |
| `ollama status` | Check Ollama server connection and config |
| `ollama list` | List models available on the Ollama server |
| `ollama pull qwen3:14b` | Download a model to the Ollama server |
| `help` | Show the full command list |

Use **↑ / ↓ arrow keys** to scroll through your command history.

Generation takes as long as your model needs — a status message will update
when the script arrives and the game window opens.

---

## Playing the demo game

A hand-crafted Breakout game is included as a standalone reference:

```bash
python breakout_80s.py
```

| Key | Action |
|-----|--------|
| ← Left arrow | Move paddle left |
| → Right arrow | Move paddle right |
| Space | Restart after game over |

The game runs at 800 × 600, 60 FPS, with a five-row brick grid in classic 80s
palette colours.

---

## Project structure

```
89-Times/
├── main.py            # Textual App entry point; loads CSS, checks backend on mount
├── ui.py              # MainView, OutputView, StatusBar — all TUI logic & command dispatch
├── backend_client.py  # HTTP client wrapping /v1/chat/completions; strips code fences
├── ollama_client.py   # Ollama native API client (/api/chat, /api/tags, /api/pull)
├── commands.py        # HELP_TEXT registry and CommandHistory (↑/↓ navigation)
├── config.py          # Config dataclass + TOML loader (~/.retrotv/config.toml)
├── library.py         # GameLibrary — save/load/list/delete scripts in ~/.retrotv/games/
├── breakout_80s.py    # Standalone reference Breakout game (Pygame, no assets)
├── retro.tcss         # Textual CSS — CRT green-on-black theme
├── requirements.txt   # Pinned runtime dependencies
└── design_document.md # Original design intent and future roadmap
```

---

## How it works

```
User types "run BreakOut"
    │
    ▼
ui.py — handle_command()
    │  parses verb + optional difficulty + game name
    │
    ▼  (background thread)
backend_client.py — generate_game()
    │  POSTs {"messages": [system_prompt, user_prompt]} to localhost:8080/v1/chat/completions
    │  strips markdown fences from the response
    │
    ▼  (back on main thread via call_from_thread)
library.py — save_game()
    │  writes ~/.retrotv/games/BreakOut.py + BreakOut.json
    │
    ▼
subprocess.Popen(["python", "/tmp/<uuid>.py"])
    └─► Pygame window opens with the generated game
```

Configuration (backend URL, model name, timeout, temperature, max_tokens) is
read from `~/.retrotv/config.toml`, which is written with sensible defaults on
first launch.

---

## Future enhancements

Items tracked in `design_document.md`:

- **Game library management** — save/load is done; a TUI browser is planned
- **User-adjustable game parameters** — difficulty flag exists; richer tuning (grid size, lives, speed multiplier) is next
- **Multi-LLM support** — Ollama backend supported; switch between models via `config.toml` without restarting
- **Streaming output** — show the generated script character-by-character as it arrives
- **Help command expansion** — context-sensitive tips and examples per command
- **Syntax highlighting** — Pygments integration for `preview <name>` output

---

## License

MIT — see `LICENSE` (placeholder; add your licence file).
