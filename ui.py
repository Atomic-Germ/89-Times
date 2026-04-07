from __future__ import annotations

import os
import threading
import re

from textual.app import ComposeResult
from textual.containers import Vertical, VerticalScroll
from textual.events import Key
from textual.widgets import Input, Label, Static

from animations import RobotAnimation, RobotProgressBar
from backend_client import BackendClient
from commands import HELP_TEXT, CommandHistory
from dataset_manager import DatasetManager
from game_runner import GameRunner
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
        self._dataset = DatasetManager()
        # Set when the debug loop hits max_retries and a fallback model is available.
        # Holds (last_script, game_name, last_error) while we wait for the user
        # to type 'fallback' or 'give up'.
        self._pending_fallback: tuple[str, str, str] | None = None

    # ------------------------------------------------------------------ #
    # Layout
    # ------------------------------------------------------------------ #

    def compose(self) -> ComposeResult:
        yield StatusBar("◼ SYSTEM: READY  |  MODEL: READY", id="status_bar")
        yield Static(
            r"""
  ██████╗ █████╗        ████████╗██╗███╗   ███╗███████╗███████╗
  ██╔══██╗╚════╝           ██╔══╝██║████╗ ████║██╔════╝██╔════╝
  ╚═════╝ ▓▓▓▓▓   ░░░░░    ║ ██╗ ██║██╔████╔██║█████╗  ███████╗
  > _     ▓▓▓▓▓   ░░░░░    ║ ╚═╝ ██║██║╚██╔╝██║██╔══╝  ╚════██║
  ▄▄▄▄▄▄▄▄▄▄▄▄▄▄▄▄▄▄▄▄▄    ╚════╝╚═╝╚═╝ ╚═╝ ╚═╝███████╗███████║
  [  RETRO TV  •  READY ]                       ╚══════╝╚══════╝
""",
            id="splash_logo",
        )
        yield RobotAnimation(id="robot_animation")
        yield RobotProgressBar(id="robot_progress")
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
            # If we're waiting for a fallback decision, intercept all input here.
            if self._pending_fallback is not None:
                self._handle_fallback_decision(command)
            else:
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
        
        # Hide the splash logo as soon as the user interacts
        try:
            splash = self.query_one("#splash_logo")
            if splash.display:
                splash.display = False
        except Exception:
            pass

        # ── dataset list ──────────────────────────────────────────────
        if lower == "dataset list":
            entries = self._dataset.get_entries()
            if not entries:
                output.add_output("> Local dataset is empty. Successful games will be added here automatically.")
            else:
                output.add_output("  ┌──────┬────────────────────────────────────────────────────────┐")
                output.add_output("  │ ID   │ PROMPT                                                 │")
                output.add_output("  ├──────┼────────────────────────────────────────────────────────┤")
                for idx, entry in enumerate(entries):
                    # Find the user prompt
                    prompt = ""
                    for msg in entry.get("messages", []):
                        if msg.get("role") == "user":
                            prompt = msg.get("content", "")
                            break
                    # Truncate
                    prompt = prompt.replace("\n", " ")[:50]
                    output.add_output(f"  │ {idx:<4} │ {prompt:<54} │")
                output.add_output("  └──────┴────────────────────────────────────────────────────────┘")
            return

        # ── dataset remove <id> ─────────────────────────────────────────
        dataset_rm_m = re.match(r'^dataset\s+remove\s+(\d+)$', lower)
        if dataset_rm_m:
            idx = int(dataset_rm_m.group(1))
            if self._dataset.remove_entry(idx):
                output.add_output(f"> Removed entry [{idx}] from the local dataset.")
            else:
                output.add_output(f"> ERROR: Could not find dataset entry with ID [{idx}]. Use 'dataset list' to see available IDs.")
            return

        # ── dataset add <name> ──────────────────────────────────────────
        dataset_add_m = re.match(r'^dataset\s+add\s+(\w+)$', lower)
        if dataset_add_m:
            name = dataset_add_m.group(1).capitalize()
            script = self._library.load_game(name)
            if not script:
                output.add_output(f"> ERROR: No saved game named '{name}' found in library.")
            else:
                # Add with a generic prompt since we don't know the exact original
                self._dataset.add_entry(f"Create {name}", script)
                output.add_output(f"> Added '{name}' from the library into the local dataset.")
            return

        # ── dataset train ───────────────────────────────────────────────
        if lower == "dataset train":
            entries = self._dataset.get_entries()
            if len(entries) < 2:
                output.add_output(f"> ERROR: You need at least 2 successful games in your dataset to train.")
                output.add_output(f"> Currently you have {len(entries)}.")
                return

            import subprocess
            from config import load_config
            cfg = load_config()
            target_model = cfg.model
            
            output.add_output("> Preparing dataset splits (train.jsonl / valid.jsonl)...")
            train_dir = os.path.expanduser("~/.retrotv/training")
            
            if not self._dataset.prepare_training_data(train_dir):
                output.add_output("> ERROR: Failed to prepare dataset files.")
                return
                
            output.add_output(f"> Starting MLX LoRA training on '{target_model}'.")
            output.add_output(f"> Using {len(entries)} total games. Check the terminal window where you ran 89-Times for verbose output.")
            
            self.update_status(f"◼ TRAINING: {target_model}…")
            self._start_robot_coding()
            
            threading.Thread(
                target=self._run_lora_training,
                args=(target_model, train_dir),
                daemon=True,
            ).start()
            return

        # ── help ──────────────────────────────────────────────────────
        if lower == "help":
            output.add_output("  ┌────────────────────────────────────────────────────────┐")
            output.add_output("  │                     SYSTEM MANUAL                      │")
            output.add_output("  ├───────────────────────────────┬────────────────────────┤")
            for cmd, desc in HELP_TEXT.items():
                output.add_output(f"  │ {cmd:<29} │ {desc:<22} │")
            output.add_output("  └───────────────────────────────┴────────────────────────┘")
            return

        # ── list ──────────────────────────────────────────────────────
        if lower == "list":
            games = self._library.list_games()
            if not games:
                output.add_output("> No saved games yet. Generate one with: run <GameName>")
            else:
                # Add a fancy table header
                output.add_output("  ┌────────────────────────────────┬─────────────────┐")
                output.add_output("  │ GAME NAME                      │ CREATED         │")
                output.add_output("  ├────────────────────────────────┼─────────────────┤")
                for g in games:
                    created = g.get("created", "")[:10]
                    # Truncate long names to fit 30 chars
                    name = g['name'][:30]
                    output.add_output(f"  │ {name:<30} │ {created:<15} │")
                output.add_output("  └────────────────────────────────┴─────────────────┘")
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
                self.update_status(f"◼ LOADING: {name}")
                self._start_robot_coding()
                threading.Thread(
                    target=self._run_script_with_debug_loop,
                    args=(script, name),
                    daemon=True,
                ).start()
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
            name_m = re.match(r'(\w+)(.*)', remainder, re.DOTALL)
            if name_m:
                game_name = name_m.group(1).capitalize()
                description_raw = name_m.group(2).strip()
                description: str | None = description_raw[:120] if description_raw else None
                diff_label = f" [{difficulty}]" if difficulty else ""
                desc_label = f": {description}" if description else ""
                self.update_status(
                    f"◼ GENERATING: {game_name}{diff_label}…"
                )
                output.add_output(
                    f"> Generating {game_name}{diff_label}{desc_label}…  please wait"
                )
                # Start robot coding animation
                self._start_robot_coding()
                thread = threading.Thread(
                    target=self._generate_game,
                    args=(game_name, difficulty, description),
                    daemon=True,
                )
                thread.start()
                return

        output.add_output(f"> Unknown command: {command}  (type 'help' for commands)")

    # ------------------------------------------------------------------ #
    # Backend generation + debug loop (runs in a thread)
    # ------------------------------------------------------------------ #

    def _run_script_with_debug_loop(self, script: str, game_name: str) -> None:
        """Launch an already-in-hand script through the crash-detection loop.

        Used by the `load` command so saved games get the same retry/fallback
        treatment as freshly generated ones.
        """
        from config import load_config
        cfg = load_config()
        client = BackendClient()
        runner = GameRunner(
            max_retries=cfg.max_retries,
            crash_wait=cfg.crash_wait,
        )
        fallback = cfg.fallback_model.strip() or None

        def on_fix_status_load(stage: str) -> None:
            self.app.call_from_thread(self._start_robot_fixing)
            self.app.call_from_thread(
                self.update_status,
                f"◼ FIXING: {game_name} — {stage}…",
            )

        outcome, final_script, last_error = runner.run_with_debug_loop(
            script=script,
            game_name=game_name,
            backend_client=client,
            status_cb=self._emit,
            fallback_model=fallback,
            on_fix_status=on_fix_status_load,
            original_prompt=None, # We don't save loaded games back to the dataset
        )

        if outcome == "success":
            self.app.call_from_thread(self._stop_robot)
            self.app.call_from_thread(
                self.update_status, f"◼ RUNNING: {game_name}"
            )
        elif outcome == "max_retries":
            self.app.call_from_thread(self._stop_robot)
            self.app.call_from_thread(
                self._set_pending_fallback, final_script, game_name, last_error
            )
            self.app.call_from_thread(
                self.update_status, "◼ AWAITING DECISION"
            )
        else:
            self.app.call_from_thread(self._stop_robot)
            self.app.call_from_thread(self.update_status, "◼ SYSTEM: READY")

    def _generate_game(self, game_name: str, difficulty: str | None, description: str | None = None) -> None:
        """Step 1 — ask the LLM for a script (streaming), then hand off to the debug loop."""
        from config import load_config
        client = BackendClient()
        self._emit("> Waiting for LLM…")

        def on_status(stage: str) -> None:
            self.app.call_from_thread(
                self.update_status,
                f"◼ GENERATING: {game_name} — {stage}…",
            )

        def on_fix_status(stage: str) -> None:
            self.app.call_from_thread(self._start_robot_fixing)
            self.app.call_from_thread(
                self.update_status,
                f"◼ FIXING: {game_name} — {stage}…",
            )

        script = client.generate_game_streaming(
            game_name,
            difficulty=difficulty,
            description=description,
            on_status=on_status,
        )
        if script is None:
            self.app.call_from_thread(
                self.update_status, "◼ ERROR: generation failed"
            )
            self._emit(f"> ERROR: backend returned no script for '{game_name}'.")
            return

        line_count = len(script.splitlines())
        self._emit(f"> Script received ({line_count} lines). Saving to library…")
        self._library.save_game(game_name, script)

        # Step 2 — run with crash detection + retry loop
        cfg = load_config()
        runner = GameRunner(
            max_retries=cfg.max_retries,
            crash_wait=cfg.crash_wait,
        )
        fallback = cfg.fallback_model.strip() or None

        # Reconstruct the exact prompt string that the user provided
        prompt_str = f"Create {game_name}"
        if difficulty:
            prompt_str += f" ({difficulty})"
        if description:
            prompt_str += f": {description}"

        outcome, final_script, last_error = runner.run_with_debug_loop(
            script=script,
            game_name=game_name,
            backend_client=client,
            status_cb=self._emit,
            fallback_model=fallback,
            on_fix_status=on_fix_status,
            original_prompt=prompt_str,
        )

        if outcome == "success":
            self.app.call_from_thread(self._stop_robot)
            self.app.call_from_thread(
                self.update_status, f"◼ RUNNING: {game_name}"
            )
        elif outcome == "max_retries":
            # Store state — next user input will be their decision
            self.app.call_from_thread(self._stop_robot)
            self.app.call_from_thread(
                self._set_pending_fallback, final_script, game_name, last_error
            )
            self.app.call_from_thread(
                self.update_status, "◼ AWAITING DECISION"
            )
        else:  # gave_up / no_backend
            self.app.call_from_thread(self._stop_robot)
            self.app.call_from_thread(
                self.update_status, "◼ SYSTEM: READY"
            )

    def _set_pending_fallback(
        self, script: str, game_name: str, last_error: str
    ) -> None:
        """Store fallback state (must be called on the main thread)."""
        self._pending_fallback = (script, game_name, last_error)

    def _handle_fallback_decision(self, command: str) -> None:
        """
        Handle the user's response after the debug loop hits max_retries.
        Expected inputs: 'fallback' (or 'f') — or 'give up' / 'quit' / 'stop'.
        """
        assert self._pending_fallback is not None
        script, game_name, last_error = self._pending_fallback
        output = self.query_one("#output_view", OutputView)
        cmd = command.lower().strip()

        if cmd in ("fallback", "f"):
            from config import load_config
            cfg = load_config()
            fallback_model = cfg.fallback_model.strip()
            if not fallback_model:
                output.add_output(
                    "> No fallback_model set in ~/.retrotv/config.toml\n"
                    ">   Add:  fallback_model = \"<model-id>\"  then type 'fallback' again."
                )
                return
            self._pending_fallback = None
            self.update_status(f"◼ FALLBACK: {fallback_model}")
            threading.Thread(
                target=self._run_fallback,
                args=(script, game_name, last_error, fallback_model),
                daemon=True,
            ).start()

        elif cmd in ("give up", "giveup", "quit", "q", "stop"):
            self._pending_fallback = None
            self.update_status("◼ SYSTEM: READY")
            output.add_output("> OK — gave up. Type a new game command whenever you're ready.")

        else:
            output.add_output(
                ">   Type  fallback  to retry with the smarter model,"
            )
            output.add_output(">   or    give up   to stop.")

    def _run_lora_training(self, target_model: str, train_dir: str) -> None:
        """Execute mlx_lm.lora in a background thread and parse its output for progress."""
        import subprocess
        import re
        output = self.query_one("#output_view", OutputView)
        progress_bar = self.query_one("#robot_progress", RobotProgressBar)
        
        total_iters = 200
        
        # We assume mlx_lm is installed in the same environment executing the app
        cmd = [
            "mlx_lm.lora",
            "--model", target_model,
            "--train",
            "--data", train_dir,
            "--batch-size", "1",
            "--num-layers", "16",
            "--iters", str(total_iters),
            "--learning-rate", "1e-5",
            "--adapter-path", os.path.join(train_dir, "adapters_89times_custom")
        ]
        
        try:
            # Use Popen to stream output line-by-line
            # Crucially, on macOS + MLX, Popen needs a copy of the parent env
            # plus explicitly disabling metal async compilation if we hit abort() traps
            env = os.environ.copy()
            # MLX has memory/compiler quirks when run inside a background thread subprocess
            # This environment variable forces synchronous execution
            env["MLX_METAL_JIT_CACHE"] = "1" 
            
            proc = subprocess.Popen(
                cmd, 
                cwd=train_dir, 
                stdout=subprocess.PIPE, 
                stderr=subprocess.STDOUT, 
                text=True,
                bufsize=1,
                env=env
            )
            
            error_tail = []
            
            for line in proc.stdout:
                # Keep logs readable
                # Handle carriage returns from tqdm/mlx_lm specifically without breaking splitlines
                clean_lines = []
                # First split by \r to break apart single-line progress bars
                parts = line.split('\r')
                for p in parts:
                    # Then split by regular newlines
                    for s in p.split('\n'):
                        s = s.strip()
                        if s:
                            clean_lines.append(s)
                
                for subline in clean_lines:
                    # Store lines for error reporting
                    error_tail.append(subline)
                    if len(error_tail) > 15:
                        error_tail.pop(0)
                        
                    # Also write EVERY LINE from MLX to the console output so you can see it!
                    self.app.call_from_thread(self._emit, f"> {subline}")
                        
                    # Look for "Iter X:"
                    match = re.search(r'Iter\s+(\d+):', subline)
                    if match:
                        current_iter = int(match.group(1))
                        # Update the visual robot progress bar!
                        prog = min(1.0, current_iter / total_iters)
                        self.app.call_from_thread(setattr, progress_bar, "progress", prog)
                        
                        # Extract loss and update the status bar
                        loss_match = re.search(r'loss\s+([0-9.]+)', subline)
                        loss_str = f"  |  LOSS: {loss_match.group(1)}" if loss_match else ""
                        
                        self.app.call_from_thread(
                            self.update_status, 
                            f"◼ TRAINING: {current_iter}/{total_iters}{loss_str}"
                        )
                    
                    # Print important milestones to the terminal log (keep this just in case)
                    elif "Saved adapter" in subline or "Trainable parameters" in subline:
                        pass # handled by the raw emit above
            
            proc.wait()
            
            if proc.returncode == 0:
                self.app.call_from_thread(setattr, progress_bar, "progress", 1.0)
                self.app.call_from_thread(self._emit, "> Training complete! Adapters saved to:")
                self.app.call_from_thread(self._emit, f">   {os.path.join(train_dir, 'adapters_89times_custom')}")
                self.app.call_from_thread(self._emit, "> ")
                self.app.call_from_thread(self._emit, "> To fuse into a standalone model, open a regular terminal and run:")
                self.app.call_from_thread(self._emit, f">   mlx_lm.fuse --model {target_model} --adapter-path ~/.retrotv/training/adapters_89times_custom --save-path ~/.retrotv/models/89times-custom")
                self.app.call_from_thread(self.update_status, "◼ TRAINING COMPLETE")
            else:
                self.app.call_from_thread(self._emit, "> ERROR: Training failed.")
                for err_line in error_tail:
                    self.app.call_from_thread(self._emit, f"> {err_line}")
                self.app.call_from_thread(self.update_status, "◼ TRAINING FAILED")
                
        except Exception as e:
            self.app.call_from_thread(self._emit, f"> ERROR running training: {e}")
            self.app.call_from_thread(self.update_status, "◼ TRAINING FAILED")
            
        self.app.call_from_thread(self._stop_robot)

    def _run_fallback(
        self, script: str, game_name: str, last_error: str, fallback_model: str
    ) -> None:
        """Final fallback attempt — runs in a background thread."""
        client = BackendClient()
        runner = GameRunner()
        def on_fix_status_fb(stage: str) -> None:
            self.app.call_from_thread(self._start_robot_fixing)
            self.app.call_from_thread(
                self.update_status,
                f"◼ FALLBACK FIX: {game_name} — {stage}…",
            )

        # Reconstruct prompt for dataset if it succeeds
        # We don't have the exact difficulty/desc here easily, but a basic prompt is better than nothing
        prompt_str = f"Create {game_name}"

        # Start robot animation for fallback
        self.app.call_from_thread(self._start_robot_fixing)
        outcome, final_script = runner.run_with_fallback_model(
            script=script,
            last_error=last_error,
            game_name=game_name,
            backend_client=client,
            status_cb=self._emit,
            fallback_model=fallback_model,
            on_fix_status=on_fix_status_fb,
            original_prompt=prompt_str,
        )
        self.app.call_from_thread(self._stop_robot)
        status = f"◼ RUNNING: {game_name}" if outcome == "success" else "◼ SYSTEM: READY"
        self.app.call_from_thread(self.update_status, status)

    # ------------------------------------------------------------------ #
    # Helpers
    # ------------------------------------------------------------------ #

    def _emit(self, text: str) -> None:
        """Thread-safe: append *text* to the output view."""
        self.app.call_from_thread(
            self.query_one("#output_view", OutputView).add_output, text
        )

    def update_status(self, status: str) -> None:
        self.query_one("#status_bar", StatusBar).update(status)

    # ------------------------------------------------------------------ #
    # Robot Animation Control
    # ------------------------------------------------------------------ #

    def _start_robot_coding(self) -> None:
        """Start the robot animation in coding/generation mode."""
        robot = self.query_one("#robot_animation", RobotAnimation)
        progress = self.query_one("#robot_progress", RobotProgressBar)
        robot.start_coding()
        progress.start()

    def _start_robot_fixing(self) -> None:
        """Start the robot animation in fixing/debugging mode."""
        robot = self.query_one("#robot_animation", RobotAnimation)
        progress = self.query_one("#robot_progress", RobotProgressBar)
        robot.start_fixing()
        progress.start()

    def _stop_robot(self) -> None:
        """Stop and hide the robot animation."""
        robot = self.query_one("#robot_animation", RobotAnimation)
        progress = self.query_one("#robot_progress", RobotProgressBar)
        robot.stop()
        progress.stop()
