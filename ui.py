from __future__ import annotations

import subprocess
import tempfile
import threading

import re

from textual.app import ComposeResult
from textual.containers import Vertical, VerticalScroll
from textual.events import Key
from textual.widgets import Input, Label, Static

from backend_client import BackendClient
from commands import HELP_TEXT, CommandHistory
from library import GameLibrary

_DIFFICULTIES = {"easy", "medium", "hard"}
_GENERATE_VERBS = re.compile(
    r'^(run|start|create|make|generate|play|new)\b', re.IGNORECASE
)


class StatusBar(Static):
    """Retro status bar — top line of the terminal UI."""


class OutputView(VerticalScroll):
    def add_output(self, text: str) -> None:
        self.mount(Label(text))


class MainView(Vertical):

    def __init__(self, **kwargs) -> None:
        super().__init__(**kwargs)
        self._history = CommandHistory()
        self._library = GameLibrary()

    # ------------------------------------------------------------------ #
    # Layout
    # ------------------------------------------------------------------ #

    def compose(self) -> ComposeResult:
        yield StatusBar("◼ SYSTEM: READY  |  MODEL: llama.cpp", id="status_bar")
        yield OutputView(id="output_view")
        yield Input(placeholder=">_ ", id="prompt")

    # ------------------------------------------------------------------ #
    # Input events
    # ------------------------------------------------------------------ #

    def on_input_submitted(self, event: Input.Submitted) -> None:
        command = event.value.strip()
        if command:
            self._history.push(command)
            event.input.clear()
            self.handle_command(command)

    def on_key(self, event: Key) -> None:
        """Arrow-up / arrow-down navigate command history in the prompt."""
        prompt = self.query_one("#prompt", Input)
        if event.key == "up":
            entry = self._history.prev()
            if entry is not None:
                prompt.value = entry
                prompt.cursor_position = len(entry)
            event.prevent_default()
            event.stop()
        elif event.key == "down":
            entry = self._history.next()
            prompt.value = entry if entry is not None else ""
            prompt.cursor_position = len(prompt.value)
            event.prevent_default()
            event.stop()

    # ------------------------------------------------------------------ #
    # Command dispatch
    # ------------------------------------------------------------------ #

    def handle_command(self, command: str) -> None:
        lower = command.strip().lower()
        output = self.query_one("#output_view", OutputView)

        # ── help ──────────────────────────────────────────────────────
        if lower == "help":
            output.add_output("> Available commands:")
            for cmd, desc in HELP_TEXT.items():
                output.add_output(f">   {cmd:<45} {desc}")
            return

        # ── list ──────────────────────────────────────────────────────
        if lower == "list":
            games = self._library.list_games()
            if not games:
                output.add_output("> No saved games yet. Generate one with: run <GameName>")
            else:
                output.add_output(f"> {len(games)} saved game(s):")
                for g in games:
                    created = g.get("created", "")[:10]
                    output.add_output(f">   {g['name']:<30} saved {created}")
            return

        # ── load <name> ───────────────────────────────────────────────
        load_m = re.match(r'^load\s+(\w+)$', lower)
        if load_m:
            name = load_m.group(1).capitalize()
            script = self._library.load_game(name)
            if script is None:
                output.add_output(f"> ERROR: No saved game named '{name}'.")
            else:
                output.add_output(f"> Launching saved game: {name}")
                self._run_script(script)
                self.update_status(f"◼ RUNNING: {name}  |  MODEL: llama.cpp")
            return

        # ── preview <name> ────────────────────────────────────────────
        preview_m = re.match(r'^preview\s+(\w+)$', lower)
        if preview_m:
            name = preview_m.group(1).capitalize()
            script = self._library.load_game(name)
            if script is None:
                output.add_output(f"> ERROR: No saved game named '{name}'.")
            else:
                output.add_output(f"> Script for {name}:")
                for line in script.splitlines():
                    output.add_output(f"  {line}")
            return

        # ── delete <name> ─────────────────────────────────────────────
        delete_m = re.match(r'^delete\s+(\w+)$', lower)
        if delete_m:
            name = delete_m.group(1).capitalize()
            if self._library.delete_game(name):
                output.add_output(f"> Deleted '{name}' from library.")
            else:
                output.add_output(f"> ERROR: No saved game named '{name}'.")
            return

        # ── config ────────────────────────────────────────────────────
        if lower == "config":
            cfg = BackendClient().config
            output.add_output("> Current configuration:")
            output.add_output(f">   backend_url  = {cfg.backend_url}")
            output.add_output(f">   model        = {cfg.model}")
            output.add_output(f">   timeout      = {cfg.timeout}s")
            output.add_output(f">   temperature  = {cfg.temperature}")
            output.add_output(f">   max_tokens   = {cfg.max_tokens}")
            output.add_output(f">   config file  = ~/.retrotv/config.toml")
            return

        # ── generate (run / create / play / …) ───────────────────────
        if _GENERATE_VERBS.match(command):
            # Strip the verb
            remainder = _GENERATE_VERBS.sub("", command).strip()
            # Check for optional difficulty word
            parts = remainder.split(None, 1)
            difficulty: str | None = None
            if parts and parts[0].lower() in _DIFFICULTIES:
                difficulty = parts[0].lower()
                remainder = parts[1] if len(parts) > 1 else ""
            # First remaining word is the game name
            name_m = re.match(r'(\w+)', remainder)
            if name_m:
                game_name = name_m.group(1).capitalize()
                diff_label = f" [{difficulty}]" if difficulty else ""
                self.update_status(
                    f"◼ GENERATING: {game_name}{diff_label}…  |  MODEL: llama.cpp"
                )
                output.add_output(
                    f"> Generating {game_name}{diff_label}…  please wait"
                )
                thread = threading.Thread(
                    target=self._generate_game,
                    args=(game_name, difficulty),
                    daemon=True,
                )
                thread.start()
                return

        output.add_output(f"> Unknown command: {command}  (type 'help' for commands)")

    # ------------------------------------------------------------------ #
    # Backend generation (runs in a thread)
    # ------------------------------------------------------------------ #

    def _generate_game(self, game_name: str, difficulty: str | None) -> None:
        client = BackendClient()
        script = client.generate_game(game_name, difficulty=difficulty)
        if script:
            self.app.call_from_thread(self._on_script_ready, game_name, script)
        else:
            self.app.call_from_thread(self._on_generate_failed, game_name)

    def _on_script_ready(self, game_name: str, script: str) -> None:
        output = self.query_one("#output_view", OutputView)
        output.add_output(f"> Script received. Saving and launching {game_name}…")
        # Persist to library
        self._library.save_game(game_name, script)
        # Launch in a subprocess
        self._run_script(script)
        self.update_status(f"◼ RUNNING: {game_name}  |  MODEL: llama.cpp")

    def _on_generate_failed(self, game_name: str) -> None:
        self.update_status("◼ ERROR: Generation failed  |  MODEL: llama.cpp")
        self.query_one("#output_view", OutputView).add_output(
            f"> ERROR: Could not generate {game_name}. Is the backend running?"
        )

    # ------------------------------------------------------------------ #
    # Helpers
    # ------------------------------------------------------------------ #

    @staticmethod
    def _run_script(script: str) -> None:
        """Write *script* to a temp file and launch it detached."""
        tmp = tempfile.NamedTemporaryFile(
            suffix=".py", delete=False, mode="w"
        )
        tmp.write(script)
        tmp.close()
        subprocess.Popen(["python", tmp.name])

    def update_status(self, status: str) -> None:
        self.query_one("#status_bar", StatusBar).update(status)
