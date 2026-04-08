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
            status_cb=self._thread_emit,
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
        self._thread_emit("> Waiting for LLM…")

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
            self._thread_emit(f"> ERROR: backend returned no script for '{game_name}'.")
            return

        line_count = len(script.splitlines())
        self._thread_emit(f"> Script received ({line_count} lines). Saving to library…")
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
            status_cb=self._thread_emit,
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
        """Execute mlx_lm.lora directly in Python without a subprocess."""
        import sys
        import time
        
        # Open a debug log file immediately inside the training directory
        log_path = os.path.join(train_dir, "training_debug.log")
        with open(log_path, "a") as f:
            f.write(f"\n--- Starting _run_lora_training at {time.ctime()} ---\n")
            f.write(f"Target model: {target_model}\n")
            
        progress_bar = self.query_one("#robot_progress", RobotProgressBar)
        
        total_iters = 200
        
        try:
            with open(log_path, "a") as f: f.write("Attempting to import mlx...\n")
            # We attempt to import mlx_lm here so it only loads if the user actually clicks Train.
            import mlx.core as mx
            import mlx_lm
            import mlx_lm.lora
            import mlx.optimizers as optim
            from mlx_lm.lora import load_dataset, linear_to_lora_layers
            with open(log_path, "a") as f: f.write("Imports successful.\n")
        except ImportError as e:
            with open(log_path, "a") as f: f.write(f"ImportError: {e}\n")
            self._thread_emit( "> ERROR: mlx_lm is not installed in this environment.")
            self.app.call_from_thread(self.update_status, "◼ TRAINING FAILED")
            self.app.call_from_thread(self._stop_robot)
            return
        except Exception as e:
            import traceback
            with open(log_path, "a") as f: f.write(f"Fatal Import Error: {traceback.format_exc()}\n")
            self._thread_emit( f"> FATAL ERROR importing mlx_lm: {e}")
            self.app.call_from_thread(self.update_status, "◼ TRAINING FAILED")
            self.app.call_from_thread(self._stop_robot)
            return

        class RetroTVCallback:
            """Custom callback to update the UI during MLX training."""
            def __init__(self, ui, pbar, total):
                self.ui = ui
                self.pbar = pbar
                self.total = total
                
            def on_train_loss_report(self, info: dict):
                # info has: 'iteration', 'train_loss', 'learning_rate', 'tokens_sec', 'trained_tokens'
                current_iter = info.get('iteration', 0)
                loss = info.get('train_loss', 0.0)
                
                # Update visual progress
                prog = min(1.0, current_iter / self.total)
                self.ui.app.call_from_thread(setattr, self.pbar, "progress", prog)
                
                # Update Status bar
                self.ui.app.call_from_thread(
                    self.ui.update_status, 
                    f"◼ TRAINING: {current_iter}/{self.total}  |  LOSS: {loss:.3f}"
                )
                
                # Log milestone
                if current_iter % 50 == 0:
                    self.ui._thread_emit(
                        f"> Iter {current_iter}: Train loss {loss:.3f}, Tokens/sec: {info.get('tokens_sec', 0):.1f}"
                    )
            
            def on_val_loss_report(self, info: dict):
                val_loss = info.get('val_loss', 0.0)
                self.ui._thread_emit(
                    f"> Val loss: {val_loss:.3f}"
                )

        try:
            import os
            # Force huggingface_hub to disable TQDM globally in this environment
            # TQDM uses python multiprocessing locks which crash inside textual's thread pool on Mac
            os.environ["HF_HUB_DISABLE_PROGRESS_BARS"] = "1"
            # Also disable tqdm in mlx_lm explicitly just in case
            os.environ["TQDM_DISABLE"] = "1"
            # Attempt to disable multiprocessing lock issues directly
            os.environ["JOBLIB_MULTIPROCESSING"] = "0"
            os.environ["OMP_NUM_THREADS"] = "1"
            
            with open(log_path, "a") as f: f.write(f"Emitting load model message...\n")
            self._thread_emit(f"> Loading model: {target_model}...")
            self._thread_emit(f"> (If this model is not cached, it is silently downloading ~5GB right now. Please wait...)")
            
            with open(log_path, "a") as f: f.write("Calling mlx_lm.load()...\n")
            # 1. Load the model and datasets
            model, tokenizer = mlx_lm.load(target_model)
            with open(log_path, "a") as f: f.write("Model loaded. Calling load_dataset()...\n")
            
            train_set, valid_set, test_set = load_dataset(
                custom_dataset=train_dir,
                tokenizer=tokenizer,
            )
            with open(log_path, "a") as f: f.write("Datasets loaded.\n")
            
            self._thread_emit( "> Injecting LoRA adapters...")
            # 2. Inject LoRA adapters into the last 16 layers
            linear_to_lora_layers(model, num_lora_layers=16)
            
            # Freeze the main model parameters, only train LoRA
            model.freeze()
            for l in model.leaf_modules().values():
                if hasattr(l, "weight") and not hasattr(l, "bias"):
                    l.unfreeze()
                    
            with open(log_path, "a") as f: f.write("Adapters injected and unfrozen.\n")
            # 3. Setup optimizer
            learning_rate = 1e-5
            optimizer = optim.Adam(learning_rate=learning_rate)
            
            self._thread_emit( "> Starting training loop...")
            with open(log_path, "a") as f: f.write("Optimizer ready. Starting training loop...\n")
            
            # 4. Train!
            adapter_path = os.path.join(train_dir, "adapters_89times_custom")
            
            # Create dummy args class
            class DummyArgs:
                def __init__(self):
                    self.batch_size = 1
                    self.iters = total_iters
                    self.steps_per_report = 10
                    self.steps_per_eval = 100
                    self.val_batches = 10
                    self.max_seq_length = 2048
                    self.grad_checkpoint = False
                    self.save_every = 100
                    self.resume_adapter_file = None
                    self.learning_rate = 1e-5
                    self.adapter_path = adapter_path
                    self.grad_accumulation_steps = 1
            
            args = DummyArgs()
            
            # Use threading because running MLX training natively blocks the event loop
            # and could crash the Textual app if we aren't careful, but since we are
            # inside a thread started by _run_lora_training, we are safe here.
            try:
                self._thread_emit( "> Preparing to call train_model...")
                with open(log_path, "a") as f: f.write("Calling mlx_lm.lora.train_model()...\n")
                # In newer versions of mlx_lm, the signature for train_model is:
                # args, model, train_set, valid_set, training_callback
                # adapter_path, adapter_file, lr, opt_class, optimizer_config, optimizer_name
                import mlx.optimizers as optim
                
                mlx_lm.lora.train_model(
                    args=args,
                    model=model,
                    train_set=train_set,
                    valid_set=valid_set,
                    training_callback=RetroTVCallback(self, progress_bar, total_iters),
                    adapter_path=adapter_path,
                    adapter_file="adapters.safetensors",
                    lr=args.learning_rate,
                    opt_class=optim.Adam,
                    optimizer_config={}
                )
                with open(log_path, "a") as f: f.write("train_model completed successfully.\n")
                self._thread_emit( "> train_model finished successfully.")
            except Exception as mlx_e:
                import traceback
                err_str = traceback.format_exc()
                with open(log_path, "a") as f: f.write(f"Exception inside train_model: {err_str}\n")
                self._thread_emit( f"> MLX Exception in train_model: {mlx_e}")
                for line in err_str.splitlines()[-10:]:
                    self._thread_emit( f"> {line}")
            
            self.app.call_from_thread(setattr, progress_bar, "progress", 1.0)
            self._thread_emit( "> Training complete! Adapters saved to:")
            self._thread_emit( f">   {adapter_path}")
            self._thread_emit( "> ")
            self._thread_emit( "> To fuse into a standalone model, open a regular terminal and run:")
            self._thread_emit( f">   mlx_lm.fuse --model {target_model} --adapter-path {adapter_path} --save-path ~/.retrotv/models/89times-custom")
            self.app.call_from_thread(self.update_status, "◼ TRAINING COMPLETE")
            
        except Exception as e:
            import traceback
            err_msg = traceback.format_exc()
            with open(log_path, "a") as f: f.write(f"Fatal Exception in _run_lora_training thread: {err_msg}\n")
            self._thread_emit( f"> ERROR running training: {e}")
            for line in err_msg.splitlines()[-10:]:
                self._thread_emit( f"> {line}")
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
            status_cb=self._thread_emit,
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
        """Helper to append to the output area. MUST NOT BE CALLED FROM THREADS DIRECTLY!"""
        self.query_one("#output_view", OutputView).add_output(text)

    def _thread_emit(self, text: str) -> None:
        """Helper to append to the output area safely from a background thread."""
        try:
            self.app.call_from_thread(self._emit, text)
        except RuntimeError:
            pass # Ignore if app is shutting down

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
