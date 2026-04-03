# Development Guide — 89-Times RetroTV Game Generator

This document is aimed at contributors and anyone who wants to extend the app.
For end-user setup, see [README.md](README.md).

---

## Architecture overview

```
┌─────────────────────────────────────────────────────┐
│  main.py  (Textual App)                             │
│  ┌──────────────────────────────────────────────┐  │
│  │  ui.py — MainView                            │  │
│  │  ┌─────────────┐  ┌──────────┐  ┌────────┐  │  │
│  │  │  StatusBar  │  │OutputView│  │ Input  │  │  │
│  │  └─────────────┘  └──────────┘  └────────┘  │  │
│  │         ↑              ↑             │       │  │
│  │         └──── handle_command() ◄────┘       │  │
│  └────────────────────┬─────────────────────────┘  │
│                       │ (background thread)         │
│  ┌────────────────────▼────────────────────────┐   │
│  │  backend_client.py — BackendClient          │   │
│  │  POST /v1/chat/completions → LLM server     │   │
│  └────────────────────┬────────────────────────┘   │
│                       │                             │
│  ┌────────────────────▼────────────────────────┐   │
│  │  library.py — GameLibrary                   │   │
│  │  ~/.retrotv/games/<Name>.{py,json}          │   │
│  └─────────────────────────────────────────────┘   │
│                                                     │
│  Supporting modules                                 │
│  • commands.py  — HELP_TEXT, CommandHistory         │
│  • config.py    — Config dataclass + TOML loader    │
│  • retro.tcss   — Textual CSS theme                 │
│                                                     │
│  Reference game                                     │
│  • breakout_80s.py — standalone Pygame Breakout     │
└─────────────────────────────────────────────────────┘
```

### Data flow in brief

1. `main.py` mounts `MainView` and runs a health check against the backend.
2. `MainView.on_input_submitted()` calls `handle_command()` on every Enter.
3. `handle_command()` dispatches to inline handlers (help, list, load, …) or
   spawns a background thread for generation.
4. The thread calls `BackendClient.generate_game()`, which POSTs to the LLM
   server and strips markdown fences from the response.
5. On success, `_on_script_ready()` (back on the main thread via
   `call_from_thread`) saves the script via `GameLibrary`, then launches it
   with `subprocess.Popen`.

---

## Setting up a dev environment

```bash
# Clone
git clone https://github.com/your-org/89-Times.git
cd 89-Times

# Create and activate virtual environment
python -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate

# Install runtime + dev dependencies
pip install -r requirements.txt
pip install pytest pytest-asyncio  # test runner (not yet in requirements.txt)

# Quick sanity check — all modules should compile cleanly
python -m py_compile main.py ui.py backend_client.py commands.py config.py library.py breakout_80s.py
```

If you use [uv](https://github.com/astral-sh/uv):

```bash
uv venv
source .venv/bin/activate
uv pip install -r requirements.txt
uv pip install pytest pytest-asyncio
```

---

## Running tests

Tests live in a `tests/` directory at the project root (to be created).

```bash
pytest tests/
```

Run with verbose output:

```bash
pytest -v tests/
```

Run a single test file:

```bash
pytest tests/test_backend_client.py
```

---

## Module reference

### `main.py`

| Item | Purpose |
|------|---------|
| `Main(App)` | Textual application class. Sets `CSS_PATH = "retro.tcss"`, registers the `ctrl+d` dark-mode binding, and runs `BackendClient().is_server_running()` on mount to show an offline warning. |
| `on_mount()` | Called once after the UI renders. Update the status bar here for any other startup checks. |

**Touch when:** adding application-level key bindings, changing the CSS file
path, or adding extra startup checks.

---

### `ui.py`

| Item | Purpose |
|------|---------|
| `StatusBar(Static)` | One-line bar docked to the top. Updated via `MainView.update_status()`. |
| `OutputView(VerticalScroll)` | Scrollable log area. `add_output(text)` mounts a new `Label`. |
| `MainView(Vertical)` | Root container. Owns `CommandHistory`, `GameLibrary`, and all command-dispatch logic. |
| `handle_command(command)` | Central dispatcher — inspect this first when adding a new command. |
| `_generate_game(game_name, difficulty)` | Runs in a background thread; calls `BackendClient`. |
| `_on_script_ready(game_name, script)` | Called on the main thread after generation succeeds. |
| `_run_script(script)` | Writes the script to a temp file and launches it with `subprocess.Popen`. |

**Touch when:** adding new commands, changing output formatting, altering how
games are launched, or adding progress indicators.

---

### `backend_client.py`

| Item | Purpose |
|------|---------|
| `BackendClient.SYSTEM_PROMPT` | The system message sent with every generation request. Change this to steer the model's output style. |
| `generate_game(game_name, difficulty)` | Builds the payload, POSTs to `/v1/chat/completions`, returns the cleaned script string or `None`. |
| `_strip_code_fence(text)` | Removes `` ```python … ``` `` wrappers that models often add despite being told not to. |
| `is_server_running()` | GETs `/health` with a 5-second timeout. Used by `main.py` at startup. |

Configuration (`backend_url`, `model`, `timeout`, `temperature`, `max_tokens`)
is injected via a `Config` instance loaded from `~/.retrotv/config.toml`.

**Touch when:** changing the prompt, adding streaming support, targeting a
different API endpoint, or wiring in multiple model profiles.

---

### `commands.py`

| Item | Purpose |
|------|---------|
| `HELP_TEXT` | `dict[str, str]` mapping command syntax to a description. Add entries here when you add commands to `handle_command()`. |
| `CommandHistory` | Deque-backed history (50 entries). `push()` on submit; `prev()` / `next()` on arrow keys. |

**Touch when:** adding new commands or changing history capacity.

---

### `config.py`

| Item | Purpose |
|------|---------|
| `Config` | Dataclass with fields: `backend_url`, `model`, `timeout` (120 s), `temperature` (0.7), `max_tokens` (4096). |
| `load_config()` | Reads `~/.retrotv/config.toml`; writes an example file on first run; falls back to defaults on parse errors. Uses `tomllib` (Python 3.11+ stdlib) or `tomli` for older Pythons. |
| `save_config(config)` | Serialises a `Config` back to the TOML file. |

**Touch when:** adding new configuration keys or changing defaults.

---

### `library.py`

| Item | Purpose |
|------|---------|
| `GameLibrary` | Persists scripts to `~/.retrotv/games/`. Each entry is two files: `<Name>.py` (the script) and `<Name>.json` (metadata: name, created timestamp, description). |
| `save_game(name, script)` | Writes both files, overwrites if the name already exists. |
| `load_game(name)` | Returns the script text or `None`. |
| `list_games()` | Returns metadata dicts sorted newest-first. |
| `delete_game(name)` | Removes both files; returns `True` if the game existed. |

**Touch when:** changing the persistence format, adding tags/ratings to
metadata, or moving the storage location.

---

### `breakout_80s.py`

A self-contained, runnable Breakout clone used as both a playable demo and a
reference template for new built-in games. It illustrates the expected patterns:
module-level constants, class-based game objects (`Paddle`, `Ball`, `Brick`),
a single `while running:` game loop, and no external assets.

---

### `retro.tcss`

Textual CSS file defining the CRT aesthetic:

- Background: `#000000` (black)
- Primary text: `#00ff41` (phosphor green)
- Dim text / borders: `#003300` (dark green)
- `StatusBar` is docked to the top at height 1
- `Input` has a tall border that brightens on focus

---

## Adding a new pre-built game

1. **Create the game file** in the project root following the breakout template:

   ```bash
   cp breakout_80s.py snake_80s.py
   # … edit snake_80s.py …
   ```

   Requirements:
   - Use only `pygame` (no external assets, no third-party libs)
   - Export no side effects at import time — keep everything inside `if __name__ == "__main__":` or a `main()` function so it can be imported for testing
   - Follow the `Paddle / Ball / Brick` class pattern where practical

2. **Wire it into `handle_command()`** (optional — for a named shortcut):

   In `ui.py`, add a branch before the `_GENERATE_VERBS` block:

   ```python
   # ── snake (built-in) ─────────────────────────────────────────────
   if lower in ("snake", "run snake", "play snake"):
       output.add_output("> Launching built-in Snake…")
       subprocess.Popen(["python", str(Path(__file__).parent / "snake_80s.py")])
       return
   ```

3. **Update `HELP_TEXT`** in `commands.py`:

   ```python
   "play snake": "Launch the built-in Snake game",
   ```

4. Add a test in `tests/test_builtins.py` that imports the module and checks it
   does not raise on import.

---

## Changing the LLM prompt

The system message lives as a class attribute in `backend_client.py`:

```python
class BackendClient:
    SYSTEM_PROMPT = (
        "You are a game designer with expertise in retro 80s-style games. "
        "Generate a complete, self-contained Pygame game using only built-in Pygame "
        "modules and no external assets. …"
        "Output only the Python script — no explanation, no markdown fences."
    )
```

The per-request user message is built in `generate_game()`:

```python
user_content = (
    f"Create a {game_name} game in Pygame. "
    "No external assets. No markdown. Output the full Python script only."
)
if difficulty:
    user_content += f" Difficulty level: {difficulty}. …"
```

**Tips for better generation:**

- Add a concrete example game loop skeleton to the system prompt — most models
  follow examples better than abstract instructions.
- Instruct the model to include `if __name__ == "__main__": main()` so every
  generated script is importable in tests.
- Increase `max_tokens` in `~/.retrotv/config.toml` if scripts are being
  truncated (default is 4096; a full game can require 6000–8000).
- Lower `temperature` (e.g. `0.3`) for more deterministic, syntactically valid
  output; raise it (`0.9`) for more creative but sometimes broken games.
- The `_strip_code_fence()` method handles `` ```python … ``` `` wrapping.
  If your model uses a different convention, extend that regex.

---

## Changing the UI theme

All styling is in `retro.tcss`. Textual uses a CSS-like syntax; the
[Textual CSS reference](https://textual.textualize.io/guide/CSS/) documents
every property.

Key selectors and what they control:

```css
Screen          { background / base text colour }
StatusBar       { top bar background and text }
OutputView      { scrollable log area; scrollbar colours }
OutputView Label{ colour of each printed line }
Input           { prompt background, text colour, border }
Input:focus     { border colour when the prompt is active }
Footer          { Textual footer bar }
```

To switch to an amber phosphor theme, change the green values:

```css
/* amber swap */
Screen   { color: #ffb000; }
StatusBar { background: #331a00; color: #ffb000; }
Input    { color: #ffb000; border: tall #331a00; }
/* … etc … */
```

Reload the app to see changes; no Python restart is required if you are using
Textual's live-reload mode (`textual run --dev main.py`).

---

## Known limitations / tech debt

| # | Issue | Notes |
|---|-------|-------|
| 1 | **Blocking HTTP call in thread** | `generate_game()` runs in a `threading.Thread` but uses `requests` (blocking). If the server is very slow the thread stays alive until `timeout`. Switching to `httpx` with `asyncio` would let Textual handle cancellation cleanly. |
| 2 | **No streaming** | The full script is buffered server-side before being returned. A streaming (`stream=True`) implementation would show tokens arriving in real time, which better suits the retro teletype aesthetic. |
| 3 | **No game saving on first launch** | The library saves scripts after generation. If the subprocess crashes or the user closes the window, the script is still saved. However, there is no way to re-run a game in the same session without `load <name>`. |
| 4 | **`breakout_80s.py` uses module-level globals** | `paddle`, `ball`, and `bricks` are module-level variables referenced inside methods, making the file harder to test and import safely. Refactoring into a `Game` class would fix this. |
| 5 | **`_run_script` leaks temp files** | `NamedTemporaryFile(delete=False)` writes scripts to `/tmp` without cleanup. Add a `threading.Thread` that waits for the `Popen` process to exit and then calls `os.unlink`. |
| 6 | **No TOML library < Python 3.11** | `config.py` falls back silently to defaults when `tomllib`/`tomli` is unavailable. Adding `tomli` to `requirements.txt` as a conditional dependency (`; python_version < "3.11"`) would fix this. |
| 7 | **`timeout` may need tuning per hardware** | The default 120 s timeout works well for mid-range hardware. Very slow machines or large models may need a higher value — set `timeout = 300` in `~/.retrotv/config.toml`. |

---

## Commit conventions

Keep commit messages short and prefixed:

| Prefix | Use for |
|--------|---------|
| `feat:` | New user-visible functionality |
| `fix:` | Bug fixes |
| `docs:` | README, DEVELOPMENT, docstrings, comments |
| `test:` | Adding or fixing tests |
| `refactor:` | Internal restructuring without behaviour change |
| `chore:` | Dependency bumps, CI config, tooling |

Example:

```
feat: add streaming output for game generation
fix: strip code fences when model uses triple backtick without lang tag
docs: document add-new-game workflow in DEVELOPMENT.md
test: add round-trip test for GameLibrary save/load
```
