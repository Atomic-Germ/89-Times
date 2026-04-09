from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path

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
from training_support import parse_training_event_line

_DIFFICULTIES = {"easy", "medium", "hard"}
_GENERATE_VERBS = re.compile(
    r'^(run|start|create|make|generate|play|new)\b', re.IGNORECASE
)


class StatusBar(Static):
    """Retro status bar — top line of the terminal UI."""


class OutputView(VerticalScroll):
    def add_output(self, text: str) -> None:
        self.mount(Label(text))


@dataclass
class TrainingSession:
    target_model: str
    run_dir: str
    log_path: str
    events_path: str
    status_path: str
    started_at: float
    total_iters: int = 200
    stage: str = "queued"
    stage_message: str = "Queued"
    current_iter: int = 0
    train_loss: float | None = None
    val_loss: float | None = None
    active: bool = True
    completed: bool = False
    failed: bool = False
    stop_requested: bool = False
    exit_code: int | None = None
    adapter_path: str | None = None
    resume_adapter_file: str | None = None
    resume_source_run: str | None = None
    last_error: str | None = None
    last_output_at: float = field(default_factory=time.monotonic)
    last_watchdog_emit_at: float = 0.0
    process: subprocess.Popen[str] | None = field(default=None, repr=False)
    error_tail: list[str] = field(default_factory=list)


@dataclass
class PendingFallback:
    script: str
    game_name: str
    last_error: str
    original_prompt: str | None = None
    save_to_library: bool = True


class MainView(Vertical):

    def __init__(self, **kwargs) -> None:
        super().__init__(**kwargs)
        self._history = CommandHistory()
        self._library = GameLibrary()
        self._dataset = DatasetManager()
        self._training_lock = threading.Lock()
        self._training_session: TrainingSession | None = None
        # Set when the debug loop hits max_retries and a fallback model is available.
        # Holds the pending script + metadata while we wait for the user
        # to type 'fallback' or 'give up'.
        self._pending_fallback: PendingFallback | None = None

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
            load_result = self._dataset.load_entries()
            entries = load_result.entries
            if not entries:
                output.add_output("> Local dataset is empty. Successful games will be added here automatically.")
            else:
                output.add_output("  ┌──────┬────────────────────────────────────────────────────────┐")
                output.add_output("  │ ID   │ PROMPT                                                 │")
                output.add_output("  ├──────┼────────────────────────────────────────────────────────┤")
                for idx, entry in enumerate(entries):
                    prompt = ""
                    for msg in entry.get("messages", []):
                        if msg.get("role") == "user":
                            prompt = msg.get("content", "")
                            break
                    prompt = prompt.replace("\n", " ")[:50]
                    output.add_output(f"  │ {idx:<4} │ {prompt:<54} │")
                output.add_output("  └──────┴────────────────────────────────────────────────────────┘")
            if load_result.errors:
                output.add_output(
                    f"> WARNING: Skipped {len(load_result.errors)} invalid dataset line(s)."
                )
                for err in load_result.errors[:3]:
                    output.add_output(f">   {err}")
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
            requested_name = dataset_add_m.group(1)
            name = self._library.resolve_name(requested_name)
            if name is None:
                output.add_output(f"> ERROR: No saved game named '{requested_name}' found in library.")
            else:
                script = self._library.load_game(name)
                assert script is not None
                self._dataset.add_entry(f"Create {name}", script)
                output.add_output(f"> Added '{name}' from the library into the local dataset.")
            return

        # ── dataset analyze ─────────────────────────────────────────────
        if lower == "dataset analyze":
            from config import load_config
            cfg = load_config()
            training_cfg = cfg.training
            target_model = training_cfg.model.strip() or cfg.model
            report_path = str(self._make_dataset_analysis_report_path())
            analysis = self._dataset.analyze_dataset(
                target_model=target_model,
                max_seq_length=training_cfg.max_seq_length,
                chunk_overlap=training_cfg.chunk_overlap,
                report_path=report_path,
            )
            if not analysis.success:
                output.add_output("> ERROR: Dataset analysis failed.")
                for line in analysis.errors:
                    output.add_output(f">   {line}")
                for line in analysis.warnings:
                    output.add_output(f"> WARNING: {line}")
                return
            output.add_output(f"> Dataset analysis for '{target_model}':")
            output.add_output(f">   usable entries      = {analysis.usable_entries}")
            output.add_output(f">   invalid entries     = {analysis.invalid_entries}")
            output.add_output(f">   max_seq_length      = {analysis.max_seq_length}")
            output.add_output(f">   chunk_overlap       = {analysis.chunk_overlap}")
            output.add_output(f">   token range         = {analysis.min_tokens_seen}..{analysis.max_tokens_seen}")
            output.add_output(f">   avg tokens          = {analysis.avg_tokens_seen:.1f}")
            output.add_output(f">   overlong examples   = {analysis.overlong_examples}")
            output.add_output(f">   chunked examples    = {analysis.chunked_examples}")
            output.add_output(f">   projected examples  = {analysis.projected_examples}")
            if analysis.report_path:
                output.add_output(f">   report              = {analysis.report_path}")
            if analysis.longest_examples:
                output.add_output(">   longest examples:")
                for row in analysis.longest_examples:
                    output.add_output(
                        f">     idx={row['source_index']}  tokens={row['tokens']}  chunks={row['chunks']}"
                    )
            for line in analysis.warnings:
                output.add_output(f"> WARNING: {line}")
            return

        # ── dataset train status ────────────────────────────────────────
        if lower == "dataset train status":
            for line in self._format_training_status_lines():
                output.add_output(line)
            return

        # ── dataset train logs ──────────────────────────────────────────
        if lower == "dataset train logs":
            log_path = self._resolve_training_log_path()
            if not log_path or not os.path.exists(log_path):
                output.add_output("> No training log found yet. Start training with 'dataset train'.")
                return
            output.add_output(f"> Training log tail: {log_path}")
            for line in self._tail_file(log_path, 20):
                output.add_output(f">   {line}")
            return

        # ── dataset train stop ──────────────────────────────────────────
        if lower == "dataset train stop":
            if self._stop_active_training():
                output.add_output("> Sent stop signal to the active training process. Waiting for it to exit...")
            else:
                output.add_output("> No active training run to stop.")
            return

        # ── dataset train resume ────────────────────────────────────────
        if lower == "dataset train resume":
            checkpoint_info = self._find_latest_resume_adapter()
            if checkpoint_info is None:
                output.add_output("> ERROR: No adapter checkpoint found to resume from.")
                output.add_output("> Run training first, or wait until a checkpoint is saved.")
                return
            checkpoint_path, source_run = checkpoint_info
            self._start_dataset_training(
                output,
                resume_adapter_file=checkpoint_path,
                resume_source_run=source_run,
            )
            return

        # ── dataset train ───────────────────────────────────────────────
        if lower == "dataset train":
            self._start_dataset_training(output)
            return

        # ── help ──────────────────────────────────────────────────────
        if lower == "help":
            output.add_output("  ┌─────────────────────────────────────────────────────────────────┐")
            output.add_output("  │                          SYSTEM MANUAL                          │")
            output.add_output("  ├───────────────────────────────────────┬─────────────────────────┤")
            for cmd, desc in HELP_TEXT.items():
                output.add_output(f"  │ {cmd:<37} │ {desc:<23} │")
            output.add_output("  └───────────────────────────────────────┴─────────────────────────┘")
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
            requested_name = load_m.group(1)
            name = self._library.resolve_name(requested_name)
            script = self._library.load_game(requested_name)
            if name is None or script is None:
                output.add_output(f"> ERROR: No saved game named '{requested_name}'.")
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
            requested_name = preview_m.group(1)
            name = self._library.resolve_name(requested_name)
            script = self._library.load_game(requested_name)
            if name is None or script is None:
                output.add_output(f"> ERROR: No saved game named '{requested_name}'.")
            else:
                output.add_output(f"> Script for {name}:")
                for line in script.splitlines():
                    output.add_output(f"  {line}")
            return

        # ── delete <name> ─────────────────────────────────────────────
        delete_m = re.match(r'^delete\s+(\w+)$', lower)
        if delete_m:
            requested_name = delete_m.group(1)
            name = self._library.resolve_name(requested_name)
            if name is not None and self._library.delete_game(name):
                output.add_output(f"> Deleted '{name}' from library.")
            else:
                output.add_output(f"> ERROR: No saved game named '{requested_name}'.")
            return

        # ── improve <name> [desc] ─────────────────────────────────────
        improve_m = re.match(r'^improve\s+(\w+)(.*)$', command, re.IGNORECASE | re.DOTALL)
        if improve_m:
            requested_name = improve_m.group(1)
            description_raw = improve_m.group(2).strip()
            description: str | None = description_raw[:120] if description_raw else None
            name = self._library.resolve_name(requested_name)
            script = self._library.load_game(requested_name)
            if name is None or script is None:
                output.add_output(f"> ERROR: No saved game named '{requested_name}'. Use 'list' to see available games.")
            else:
                desc_label = f": {description}" if description else ""
                output.add_output(f"> Improving saved game: {name}{desc_label}")
                output.add_output("> If the improved version launches cleanly, it will replace the saved copy and be added to the dataset.")
                self.update_status(f"◼ IMPROVING: {name}")
                self._start_robot_coding()
                threading.Thread(
                    target=self._improve_game,
                    args=(name, script, description),
                    daemon=True,
                ).start()
            return

        # ── config ────────────────────────────────────────────────────
        if lower == "config":
            from config import load_config
            cfg = load_config()
            training = cfg.training
            ollama = cfg.ollama
            output.add_output("> Current configuration:")
            output.add_output(f">   backend_url      = {cfg.backend_url}")
            output.add_output(f">   model            = {cfg.model}")
            output.add_output(f">   timeout          = {cfg.timeout}s")
            output.add_output(f">   temperature      = {cfg.temperature}")
            output.add_output(f">   max_tokens       = {cfg.max_tokens}")
            output.add_output(f">   fix_backend      = {cfg.fix_backend}")
            output.add_output(f">   ollama.enabled   = {ollama.enabled}")
            output.add_output(f">   ollama.url       = {ollama.url}")
            output.add_output(f">   ollama.model     = {ollama.model}")
            output.add_output(f">   training.model   = {training.model or '<uses model>'}")
            output.add_output(f">   training.out_dir = {training.output_dir}")
            output.add_output(f">   training.layers  = {training.num_layers}")
            output.add_output(f">   training.iters   = {training.iters}")
            output.add_output(f">   training.seq     = {training.max_seq_length}")
            output.add_output(f">   training.overlap = {training.chunk_overlap}")
            output.add_output(f">   training.batch   = {training.batch_size}")
            output.add_output(f">   training.grad_ck = {training.grad_checkpoint}")
            output.add_output(f">   config file      = ~/.retrotv/config.toml")
            return

        # ── ollama commands ──────────────────────────────────────────
        if lower in ("ollama", "ollama status"):
            from config import load_config
            cfg = load_config()
            if not cfg.ollama.enabled:
                output.add_output(
                    "> Ollama is not enabled.\n"
                    ">   Set [ollama] enabled = true in ~/.retrotv/config.toml"
                )
                return
            client = BackendClient(config=cfg)
            alive = client.is_ollama_running()
            status = "✅ connected" if alive else "❌ unreachable"
            output.add_output(f"> Ollama server: {status}")
            output.add_output(f">   url   = {cfg.ollama.url}")
            output.add_output(f">   model = {cfg.ollama.model}")
            output.add_output(f">   think = {cfg.ollama.think}")
            if cfg.fix_backend == "ollama":
                output.add_output(">   → Active as fix backend (fix_backend = \"ollama\")")
            return

        if lower == "ollama list":
            from config import load_config
            cfg = load_config()
            if not cfg.ollama.enabled:
                output.add_output("> Ollama is not enabled. Set [ollama] enabled = true in config.")
                return
            output.add_output("> Querying Ollama for local models…")
            from ollama_client import OllamaClient
            oc = OllamaClient(cfg.ollama)
            models = oc.list_models()
            if models is None:
                output.add_output("> ERROR: Could not reach Ollama server.")
            elif not models:
                output.add_output("> No models found. Use 'ollama pull <model>' to download one.")
            else:
                output.add_output("  ┌──────────────────────────────────────┬──────────────┐")
                output.add_output("  │ MODEL                                │ SIZE         │")
                output.add_output("  ├──────────────────────────────────────┼──────────────┤")
                for m in models:
                    name = m.get("name", "?")[:36]
                    size_bytes = m.get("size", 0)
                    if size_bytes > 1_000_000_000:
                        size_str = f"{size_bytes / 1_000_000_000:.1f} GB"
                    elif size_bytes > 1_000_000:
                        size_str = f"{size_bytes / 1_000_000:.0f} MB"
                    else:
                        size_str = f"{size_bytes} B"
                    output.add_output(f"  │ {name:<36} │ {size_str:<12} │")
                output.add_output("  └──────────────────────────────────────┴──────────────┘")
            return

        ollama_pull_m = re.match(r'^ollama\s+pull\s+(\S+)$', lower)
        if ollama_pull_m:
            from config import load_config
            cfg = load_config()
            if not cfg.ollama.enabled:
                output.add_output("> Ollama is not enabled. Set [ollama] enabled = true in config.")
                return
            model_name = ollama_pull_m.group(1)
            output.add_output(f"> Pulling '{model_name}' from Ollama registry…")
            self.update_status(f"◼ OLLAMA: pulling {model_name}")
            threading.Thread(
                target=self._ollama_pull_model,
                args=(model_name,),
                daemon=True,
            ).start()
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

    def _start_dataset_training(
        self,
        output: OutputView,
        *,
        resume_adapter_file: str | None = None,
        resume_source_run: str | None = None,
    ) -> None:
        active_session = self._get_active_training_session()
        if active_session is not None:
            output.add_output("> ERROR: A training run is already active.")
            output.add_output("> Use 'dataset train status' or 'dataset train stop'.")
            return

        from config import load_config
        cfg = load_config()
        training_cfg = cfg.training
        target_model = training_cfg.model.strip() or cfg.model
        run_dir = self._make_training_run_dir()
        train_dir = str(run_dir)
        prep = self._dataset.prepare_training_data(
            train_dir,
            target_model=target_model,
            max_seq_length=training_cfg.max_seq_length,
            chunk_overlap=training_cfg.chunk_overlap,
            pre_split_long_examples=training_cfg.pre_split_long_examples,
        )

        if not prep.success:
            output.add_output("> ERROR: Failed to prepare dataset files for training.")
            for line in prep.errors:
                output.add_output(f">   {line}")
            for line in prep.warnings:
                output.add_output(f"> WARNING: {line}")
            return

        log_path = os.path.join(train_dir, "training_debug.log")
        events_path = os.path.join(train_dir, "training_events.jsonl")
        status_path = os.path.join(train_dir, "status.json")
        session = TrainingSession(
            target_model=target_model,
            run_dir=train_dir,
            log_path=log_path,
            events_path=events_path,
            status_path=status_path,
            started_at=time.time(),
            total_iters=training_cfg.iters,
            resume_adapter_file=resume_adapter_file,
            resume_source_run=resume_source_run,
        )
        self._set_training_session(session)
        self._persist_training_session(session)

        output.add_output("> Preparing dataset splits (train.jsonl / valid.jsonl)...")
        output.add_output(f"> Training run directory: {train_dir}")
        output.add_output(
            f"> Dataset ready: train={prep.train_examples} | valid={prep.validation_examples} | format={prep.dataset_format}"
        )
        if prep.max_tokens_seen is not None:
            output.add_output(
                f"> Token analysis: longest example = {prep.max_tokens_seen} tokens, limit = {prep.max_seq_length}"
            )
        if prep.metadata_path:
            output.add_output(f"> Dataset prep metadata: {prep.metadata_path}")
        if prep.token_length_report_path:
            output.add_output(f"> Token length report: {prep.token_length_report_path}")
        for line in prep.warnings:
            output.add_output(f"> WARNING: {line}")
        if resume_adapter_file:
            output.add_output(f"> Resuming from adapter checkpoint: {resume_adapter_file}")
            if resume_source_run:
                output.add_output(f"> Checkpoint source run: {resume_source_run}")
            output.add_output(f"> Continuing LoRA training on '{target_model}'.")
        else:
            output.add_output(f"> Starting MLX LoRA training on '{target_model}'.")
        output.add_output(
            f"> Training config: layers={training_cfg.num_layers} | batch={training_cfg.batch_size} | iters={training_cfg.iters} | grad_ckpt={training_cfg.grad_checkpoint}"
        )
        output.add_output("> Live status will appear here. Use 'dataset train status' or 'dataset train logs' anytime.")

        self.update_status(f"◼ TRAINING: queued — {target_model}")
        self._start_robot_coding()

        threading.Thread(
            target=self._run_lora_training,
            args=(session,),
            daemon=True,
        ).start()
        threading.Thread(
            target=self._training_watchdog,
            args=(session,),
            daemon=True,
        ).start()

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
            if final_script != script:
                self._library.save_game(game_name, final_script)
                self._thread_emit(f"> Updated '{game_name}' in the library with the repaired version.")
            self.app.call_from_thread(self._stop_robot)
            self.app.call_from_thread(
                self.update_status, f"◼ RUNNING: {game_name}"
            )
        elif outcome == "max_retries":
            self.app.call_from_thread(self._stop_robot)
            self.app.call_from_thread(
                self._set_pending_fallback,
                final_script,
                game_name,
                last_error,
                None,
                True,
            )
            self.app.call_from_thread(
                self.update_status, "◼ AWAITING DECISION"
            )
        else:
            self.app.call_from_thread(self._stop_robot)
            self.app.call_from_thread(self.update_status, "◼ SYSTEM: READY")

    def _ollama_pull_model(self, model_name: str) -> None:
        """Background thread: pull a model from the Ollama registry."""
        from config import load_config
        from ollama_client import OllamaClient

        cfg = load_config()
        oc = OllamaClient(cfg.ollama)

        def on_progress(status: str) -> None:
            self.app.call_from_thread(
                self.update_status,
                f"◼ OLLAMA: {model_name} — {status}",
            )

        success = oc.pull_model(model_name, on_progress=on_progress)
        if success:
            self._thread_emit(f"> ✅ Model '{model_name}' pulled successfully.")
        else:
            self._thread_emit(f"> ❌ Failed to pull model '{model_name}'.")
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
            if final_script != script:
                self._library.save_game(game_name, final_script)
                self._thread_emit(f"> Updated '{game_name}' in the library with the validated version.")
            self.app.call_from_thread(self._stop_robot)
            self.app.call_from_thread(
                self.update_status, f"◼ RUNNING: {game_name}"
            )
        elif outcome == "max_retries":
            # Store state — next user input will be their decision
            self.app.call_from_thread(self._stop_robot)
            self.app.call_from_thread(
                self._set_pending_fallback,
                final_script,
                game_name,
                last_error,
                prompt_str,
                True,
            )
            self.app.call_from_thread(
                self.update_status, "◼ AWAITING DECISION"
            )
        else:  # gave_up / no_backend
            self.app.call_from_thread(self._stop_robot)
            self.app.call_from_thread(
                self.update_status, "◼ SYSTEM: READY"
            )

    def _improve_game(
        self,
        game_name: str,
        original_script: str,
        description: str | None = None,
    ) -> None:
        """Ask the LLM to improve a saved game, then validate it via the debug loop."""
        from config import load_config
        client = BackendClient()
        prompt_str = client.build_improve_user_prompt(
            game_name,
            original_script,
            description=description,
        )
        self._thread_emit("> Waiting for LLM to improve the saved game…")

        def on_status(stage: str) -> None:
            self.app.call_from_thread(
                self.update_status,
                f"◼ IMPROVING: {game_name} — {stage}…",
            )

        def on_fix_status(stage: str) -> None:
            self.app.call_from_thread(self._start_robot_fixing)
            self.app.call_from_thread(
                self.update_status,
                f"◼ FIXING: {game_name} — {stage}…",
            )

        script = client.improve_game_streaming(
            game_name,
            original_script,
            description=description,
            on_status=on_status,
        )
        if script is None:
            self.app.call_from_thread(
                self.update_status, "◼ ERROR: improvement failed"
            )
            self._thread_emit(f"> ERROR: backend returned no improved script for '{game_name}'.")
            return

        line_count = len(script.splitlines())
        self._thread_emit(
            f"> Improved script received ({line_count} lines). Testing before replacing the saved copy…"
        )

        cfg = load_config()
        runner = GameRunner(
            max_retries=cfg.max_retries,
            crash_wait=cfg.crash_wait,
        )
        fallback = cfg.fallback_model.strip() or None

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
            self._library.save_game(game_name, final_script)
            self._thread_emit(f"> Saved improved '{game_name}' to the library.")
            self.app.call_from_thread(self._stop_robot)
            self.app.call_from_thread(
                self.update_status, f"◼ RUNNING: {game_name}"
            )
        elif outcome == "max_retries":
            self.app.call_from_thread(self._stop_robot)
            self.app.call_from_thread(
                self._set_pending_fallback,
                final_script,
                game_name,
                last_error,
                prompt_str,
                True,
            )
            self.app.call_from_thread(
                self.update_status, "◼ AWAITING DECISION"
            )
        else:
            self.app.call_from_thread(self._stop_robot)
            self.app.call_from_thread(
                self.update_status, "◼ SYSTEM: READY"
            )

    def _set_pending_fallback(
        self,
        script: str,
        game_name: str,
        last_error: str,
        original_prompt: str | None = None,
        save_to_library: bool = True,
    ) -> None:
        """Store fallback state (must be called on the main thread)."""
        self._pending_fallback = PendingFallback(
            script=script,
            game_name=game_name,
            last_error=last_error,
            original_prompt=original_prompt,
            save_to_library=save_to_library,
        )

    def _handle_fallback_decision(self, command: str) -> None:
        """
        Handle the user's response after the debug loop hits max_retries.
        Expected inputs: 'fallback' (or 'f') — or 'give up' / 'quit' / 'stop'.
        """
        assert self._pending_fallback is not None
        pending = self._pending_fallback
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
                args=(
                    pending.script,
                    pending.game_name,
                    pending.last_error,
                    fallback_model,
                    pending.original_prompt,
                    pending.save_to_library,
                ),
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

    def _get_active_training_session(self) -> TrainingSession | None:
        with self._training_lock:
            if self._training_session is not None and self._training_session.active:
                return self._training_session
        return None

    def _set_training_session(self, session: TrainingSession | None) -> None:
        with self._training_lock:
            self._training_session = session

    def _persist_training_session(self, session: TrainingSession) -> None:
        snapshot = {
            "target_model": session.target_model,
            "run_dir": session.run_dir,
            "log_path": session.log_path,
            "events_path": session.events_path,
            "status_path": session.status_path,
            "started_at": session.started_at,
            "updated_at": time.time(),
            "total_iters": session.total_iters,
            "stage": session.stage,
            "stage_message": session.stage_message,
            "current_iter": session.current_iter,
            "train_loss": session.train_loss,
            "val_loss": session.val_loss,
            "active": session.active,
            "completed": session.completed,
            "failed": session.failed,
            "stop_requested": session.stop_requested,
            "exit_code": session.exit_code,
            "adapter_path": session.adapter_path,
            "resume_adapter_file": session.resume_adapter_file,
            "resume_source_run": session.resume_source_run,
            "last_error": session.last_error,
        }
        try:
            Path(session.status_path).write_text(
                json.dumps(snapshot, indent=2),
                encoding="utf-8",
            )
        except Exception:
            pass

    def _training_runs_root(self) -> Path:
        from config import load_config
        output_dir = load_config().training.output_dir
        return Path(os.path.expanduser(output_dir))

    def _make_training_run_dir(self) -> Path:
        root = self._training_runs_root()
        root.mkdir(parents=True, exist_ok=True)
        stamp = time.strftime("%Y%m%d-%H%M%S")
        for idx in range(100):
            suffix = "" if idx == 0 else f"-{idx:02d}"
            candidate = root / f"run-{stamp}{suffix}"
            if not candidate.exists():
                candidate.mkdir(parents=True, exist_ok=False)
                return candidate
        fallback = root / f"run-{stamp}-{int(time.time())}"
        fallback.mkdir(parents=True, exist_ok=False)
        return fallback

    def _make_dataset_analysis_report_path(self) -> Path:
        root = self._training_runs_root()
        root.mkdir(parents=True, exist_ok=True)
        stamp = time.strftime("%Y%m%d-%H%M%S")
        return root / f"dataset-analysis-{stamp}.json"

    def _find_latest_resume_adapter(self) -> tuple[str, str] | None:
        root = self._training_runs_root()
        if not root.exists():
            return None

        checkpoint_candidates = sorted(
            root.glob("run-*/adapters_*/*_adapters.safetensors"),
            key=lambda p: p.stat().st_mtime,
            reverse=True,
        )
        if checkpoint_candidates:
            checkpoint = checkpoint_candidates[0]
            return str(checkpoint), str(checkpoint.parents[1])

        final_adapter_candidates = sorted(
            root.glob("run-*/adapters_*/adapters.safetensors"),
            key=lambda p: p.stat().st_mtime,
            reverse=True,
        )
        if final_adapter_candidates:
            checkpoint = final_adapter_candidates[0]
            return str(checkpoint), str(checkpoint.parents[1])
        return None

    def _latest_training_status_path(self) -> Path | None:
        root = self._training_runs_root()
        if not root.exists():
            return None
        status_files = sorted(
            root.glob("run-*/status.json"),
            key=lambda p: p.stat().st_mtime,
            reverse=True,
        )
        return status_files[0] if status_files else None

    def _load_latest_training_snapshot(self) -> dict | None:
        active = self._get_active_training_session()
        if active is not None:
            try:
                if Path(active.status_path).exists():
                    return json.loads(Path(active.status_path).read_text(encoding="utf-8"))
            except Exception:
                pass

        status_path = self._latest_training_status_path()
        if status_path is None:
            return None
        try:
            return json.loads(status_path.read_text(encoding="utf-8"))
        except Exception:
            return None

    def _resolve_training_log_path(self) -> str | None:
        active = self._get_active_training_session()
        if active is not None:
            return active.log_path
        snapshot = self._load_latest_training_snapshot()
        if snapshot is None:
            return None
        return snapshot.get("log_path")

    def _format_training_status_lines(self) -> list[str]:
        snapshot = self._load_latest_training_snapshot()
        if snapshot is None:
            return ["> No training run found."]

        if snapshot.get("completed"):
            state = "COMPLETE"
        elif snapshot.get("failed"):
            state = "FAILED"
        elif snapshot.get("stop_requested") and not snapshot.get("active"):
            state = "STOPPED"
        elif snapshot.get("active"):
            state = "RUNNING"
        else:
            state = "IDLE"

        current_iter = int(snapshot.get("current_iter") or 0)
        total_iters = int(snapshot.get("total_iters") or 0)
        percent = (current_iter / total_iters * 100.0) if total_iters else 0.0
        started_at = snapshot.get("started_at")
        started_label = (
            time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(started_at))
            if started_at
            else "unknown"
        )

        lines = [f"> Training status: {state}"]
        lines.append(f">   model      = {snapshot.get('target_model', 'unknown')}")
        lines.append(f">   stage      = {snapshot.get('stage_message') or snapshot.get('stage', 'unknown')}")
        lines.append(f">   progress   = {current_iter}/{total_iters} ({percent:.1f}%)")
        if snapshot.get("train_loss") is not None:
            lines.append(f">   train_loss = {snapshot['train_loss']:.3f}")
        if snapshot.get("val_loss") is not None:
            lines.append(f">   val_loss   = {snapshot['val_loss']:.3f}")
        lines.append(f">   started    = {started_label}")
        lines.append(f">   run_dir    = {snapshot.get('run_dir', 'unknown')}")
        lines.append(f">   log_path   = {snapshot.get('log_path', 'unknown')}")
        if snapshot.get("adapter_path"):
            lines.append(f">   adapter    = {snapshot['adapter_path']}")
        if snapshot.get("resume_adapter_file"):
            lines.append(f">   resumed    = {snapshot['resume_adapter_file']}")
        if snapshot.get("exit_code") is not None:
            lines.append(f">   exit_code  = {snapshot['exit_code']}")
        if snapshot.get("last_error"):
            lines.append(f">   last_error = {snapshot['last_error']}")
        return lines

    def _tail_file(self, path: str, lines: int = 20) -> list[str]:
        try:
            with open(path, "r", encoding="utf-8") as f:
                content = f.read().splitlines()
            return content[-lines:] if content else ["<log file is empty>"]
        except Exception as e:
            return [f"<could not read log: {e}>"]

    def _stop_active_training(self) -> bool:
        with self._training_lock:
            session = self._training_session
            if session is None or not session.active or session.process is None:
                return False
            session.stop_requested = True
            session.stage = "stopping"
            session.stage_message = "Stop requested by user"
            self._persist_training_session(session)
            proc = session.process
        try:
            proc.terminate()
            return True
        except Exception:
            return False

    def _append_training_log(self, path: str, text: str) -> None:
        try:
            with open(path, "a", encoding="utf-8") as f:
                f.write(text)
                if not text.endswith("\n"):
                    f.write("\n")
        except Exception:
            pass

    def _append_training_event(self, path: str, event: dict) -> None:
        try:
            with open(path, "a", encoding="utf-8") as f:
                f.write(json.dumps(event) + "\n")
        except Exception:
            pass

    def _record_training_tail(self, session: TrainingSession, line: str) -> None:
        if not line:
            return
        session.error_tail.append(line)
        if len(session.error_tail) > 25:
            session.error_tail = session.error_tail[-25:]

    def _build_training_status_text(self, session: TrainingSession) -> str:
        if session.completed:
            return "◼ TRAINING COMPLETE"
        if session.failed:
            return "◼ TRAINING FAILED"
        if session.stop_requested and not session.active:
            return "◼ TRAINING STOPPED"
        if session.current_iter:
            loss_label = f" | LOSS: {session.train_loss:.3f}" if session.train_loss is not None else ""
            return f"◼ TRAINING: {session.current_iter}/{session.total_iters}{loss_label}"
        return f"◼ TRAINING: {session.stage_message}"

    def _handle_training_event(self, session: TrainingSession, event: dict) -> None:
        event_type = event.get("event")
        session.last_output_at = time.monotonic()
        self._append_training_event(session.events_path, event)

        if event_type == "status":
            session.stage = str(event.get("stage", session.stage))
            session.stage_message = str(event.get("message", session.stage_message))
            self._persist_training_session(session)
            self._append_training_log(session.log_path, f"[status] {session.stage_message}")
            self._thread_emit(f"> {session.stage_message}")
            self.app.call_from_thread(self.update_status, self._build_training_status_text(session))
            return

        if event_type == "dataset_ready":
            msg = (
                f"Dataset loaded: train={event.get('train_examples', 0)} | "
                f"valid={event.get('validation_examples', 0)}"
            )
            self._append_training_log(session.log_path, f"[status] {msg}")
            self._thread_emit(f"> {msg}")
            return

        if event_type == "train_progress":
            session.stage = "training"
            session.stage_message = "Training LoRA adapter..."
            session.current_iter = int(event.get("iteration") or 0)
            session.total_iters = int(event.get("total_iters") or session.total_iters)
            train_loss = event.get("train_loss")
            session.train_loss = float(train_loss) if train_loss is not None else None
            self._persist_training_session(session)
            progress = min(1.0, session.current_iter / max(1, session.total_iters))
            self.app.call_from_thread(self._set_robot_progress, progress)
            tokens_sec = event.get("tokens_per_second")
            peak_mem = event.get("peak_memory")
            extras = []
            if tokens_sec is not None:
                extras.append(f"tok/s {tokens_sec:.1f}")
            if peak_mem is not None:
                extras.append(f"mem {peak_mem:.2f} GB")
            extra_label = f"  ({', '.join(extras)})" if extras else ""
            loss_label = f"{session.train_loss:.3f}" if session.train_loss is not None else "n/a"
            progress_msg = f"Iter {session.current_iter}/{session.total_iters}: loss {loss_label}{extra_label}"
            self._append_training_log(session.log_path, f"[train] {progress_msg}")
            self._thread_emit(f"> {progress_msg}")
            self.app.call_from_thread(self.update_status, self._build_training_status_text(session))
            return

        if event_type == "val_progress":
            val_loss = event.get("val_loss")
            session.val_loss = float(val_loss) if val_loss is not None else None
            self._persist_training_session(session)
            val_label = f"{session.val_loss:.3f}" if session.val_loss is not None else "n/a"
            msg = f"Validation @ {event.get('iteration', 0)}/{session.total_iters}: loss {val_label}"
            self._append_training_log(session.log_path, f"[val] {msg}")
            self._thread_emit(f"> {msg}")
            return

        if event_type == "heartbeat":
            msg = f"Still working: {event.get('message', session.stage_message)} ({event.get('elapsed_seconds', 0)}s elapsed)"
            self._append_training_log(session.log_path, f"[heartbeat] {msg}")
            self._thread_emit(f"> {msg}")
            return

        if event_type == "complete":
            session.stage = "complete"
            session.stage_message = "Training completed successfully"
            session.current_iter = int(event.get("total_iters") or session.total_iters)
            session.total_iters = int(event.get("total_iters") or session.total_iters)
            session.adapter_path = event.get("adapter_path")
            session.completed = True
            session.exit_code = 0
            self._persist_training_session(session)
            self._append_training_log(session.log_path, f"[complete] Adapters saved to {session.adapter_path}")
            self.app.call_from_thread(self._set_robot_progress, 1.0)
            self._thread_emit("> Training complete! Adapters saved to:")
            self._thread_emit(f">   {session.adapter_path}")
            self._thread_emit("> To fuse into a standalone model, run:")
            self._thread_emit(
                f">   mlx_lm.fuse --model {session.target_model} --adapter-path {session.adapter_path} --save-path ~/.retrotv/models/89times-custom"
            )
            self.app.call_from_thread(self.update_status, self._build_training_status_text(session))
            return

        if event_type == "error":
            session.stage = str(event.get("stage", "failed"))
            session.stage_message = f"Training failed during {session.stage}"
            session.last_error = str(event.get("message", "Unknown training error"))
            session.failed = True
            self._persist_training_session(session)
            self._append_training_log(session.log_path, f"[error] {session.last_error}")
            self._thread_emit(f"> ERROR: {session.last_error}")
            traceback_text = str(event.get("traceback", ""))
            for line in traceback_text.splitlines()[-10:]:
                self._append_training_log(session.log_path, f"[traceback] {line}")
                self._thread_emit(f">   {line}")
                self._record_training_tail(session, line)
            self.app.call_from_thread(self.update_status, self._build_training_status_text(session))
            return

    def _run_lora_training(self, session: TrainingSession) -> None:
        """Run LoRA training inside an isolated subprocess and stream status back into the UI."""
        helper_path = Path(__file__).with_name("mlx_lora_train_subprocess.py")
        adapter_path = os.path.join(session.run_dir, "adapters_89times_custom")
        from config import load_config
        training_cfg = load_config().training
        cmd = [
            sys.executable,
            str(helper_path),
            "--model", session.target_model,
            "--train-dir", session.run_dir,
            "--adapter-path", adapter_path,
            "--fine-tune-type", training_cfg.fine_tune_type,
            "--optimizer", training_cfg.optimizer,
            "--seed", str(training_cfg.seed),
            "--iters", str(training_cfg.iters),
            "--batch-size", str(training_cfg.batch_size),
            "--num-layers", str(training_cfg.num_layers),
            "--learning-rate", str(training_cfg.learning_rate),
            "--steps-per-report", str(training_cfg.steps_per_report),
            "--steps-per-eval", str(training_cfg.steps_per_eval),
            "--val-batches", str(training_cfg.val_batches),
            "--max-seq-length", str(training_cfg.max_seq_length),
            "--save-every", str(training_cfg.save_every),
            "--grad-accumulation-steps", str(training_cfg.grad_accumulation_steps),
            "--clear-cache-threshold", str(training_cfg.clear_cache_threshold),
            "--lora-rank", str(training_cfg.lora_rank),
            "--lora-dropout", str(training_cfg.lora_dropout),
            "--lora-scale", str(training_cfg.lora_scale),
        ]
        if training_cfg.grad_checkpoint:
            cmd.append("--grad-checkpoint")
        if training_cfg.mask_prompt:
            cmd.append("--mask-prompt")
        if session.resume_adapter_file:
            cmd.extend(["--resume-adapter-file", session.resume_adapter_file])

        self._append_training_log(
            session.log_path,
            f"--- Training run started at {time.ctime()} ---\nCommand: {' '.join(cmd)}\nRun directory: {session.run_dir}\n",
        )

        env = os.environ.copy()
        env.setdefault("PYTHONUNBUFFERED", "1")

        try:
            proc = subprocess.Popen(
                cmd,
                cwd=session.run_dir,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                bufsize=1,
                env=env,
            )
            with self._training_lock:
                session.process = proc
                session.stage = "starting"
                session.stage_message = "Launching training subprocess..."
                session.last_output_at = time.monotonic()
                self._persist_training_session(session)
            self._thread_emit(f"> Spawned training subprocess (pid {proc.pid}).")
            self._thread_emit(f"> Debug log: {session.log_path}")
            if session.resume_adapter_file:
                self._thread_emit(f"> Resume checkpoint: {session.resume_adapter_file}")
        except Exception as e:
            session.failed = True
            session.active = False
            session.last_error = f"Could not start training subprocess: {e}"
            self._persist_training_session(session)
            self._thread_emit(f"> ERROR: {session.last_error}")
            self.app.call_from_thread(self.update_status, self._build_training_status_text(session))
            self.app.call_from_thread(self._stop_robot)
            return

        try:
            assert proc.stdout is not None
            for raw_line in proc.stdout:
                session.last_output_at = time.monotonic()
                event = parse_training_event_line(raw_line)
                if event is not None:
                    self._handle_training_event(session, event)
                    continue

                self._append_training_log(session.log_path, raw_line.rstrip("\n"))
                line = raw_line.strip()
                if not line:
                    continue
                self._record_training_tail(session, line)
                lower_line = line.lower()
                if "insufficient memory" in lower_line or "outofmemory" in lower_line:
                    session.last_error = line
                if (
                    lower_line.startswith("loading")
                    or lower_line.startswith("training")
                    or lower_line.startswith("starting training")
                    or lower_line.startswith("iter ")
                    or "warning" in lower_line
                    or "error" in lower_line
                    or "saved" in lower_line
                    or "memory" in lower_line
                ):
                    self._thread_emit(f"> [train] {line}")

            proc.wait()
        finally:
            with self._training_lock:
                session.process = None
                session.exit_code = proc.returncode if 'proc' in locals() else None
                if session.completed:
                    session.active = False
                elif session.stop_requested:
                    session.active = False
                    session.stage = "stopped"
                    session.stage_message = "Training stopped by user"
                elif session.exit_code == 0:
                    session.active = False
                    session.completed = True
                    session.stage = "complete"
                    session.stage_message = "Training completed successfully"
                    session.adapter_path = adapter_path
                else:
                    session.active = False
                    session.failed = True
                    session.stage = "failed"
                    session.stage_message = "Training subprocess exited with an error"
                    if not session.last_error:
                        memory_line = next(
                            (line for line in reversed(session.error_tail) if "memory" in line.lower()),
                            None,
                        )
                        session.last_error = memory_line or f"Training subprocess exited with code {session.exit_code}"
                self._persist_training_session(session)

            if session.stop_requested:
                self._thread_emit(
                    f"> Training stopped. Logs remain in {session.log_path}"
                )
                self.app.call_from_thread(self.update_status, self._build_training_status_text(session))
            elif session.completed:
                if session.current_iter < session.total_iters:
                    self.app.call_from_thread(self._set_robot_progress, 1.0)
                    self._thread_emit("> Training complete! Adapters saved to:")
                    self._thread_emit(f">   {session.adapter_path}")
                self.app.call_from_thread(self.update_status, self._build_training_status_text(session))
            else:
                self._thread_emit(
                    f"> ERROR: Training failed. See log for details: {session.log_path}"
                )
                if session.last_error and "memory" in session.last_error.lower():
                    self._thread_emit("> HINT: This looks like a Metal GPU memory failure. Chunking + gradient checkpointing should help, but you may still need a smaller model or fewer LoRA layers.")
                for line in session.error_tail[-10:]:
                    self._thread_emit(f">   {line}")
                self.app.call_from_thread(self.update_status, self._build_training_status_text(session))

            self.app.call_from_thread(self._stop_robot)

    def _training_watchdog(self, session: TrainingSession) -> None:
        while True:
            time.sleep(5.0)
            with self._training_lock:
                if self._training_session is not session or not session.active:
                    return
                silent_for = time.monotonic() - session.last_output_at
                if silent_for < 20.0:
                    continue
                if time.monotonic() - session.last_watchdog_emit_at < 20.0:
                    continue
                session.last_watchdog_emit_at = time.monotonic()
                stage_message = session.stage_message
                log_path = session.log_path
            self._thread_emit(
                f"> Still working… {stage_message} (no new output for {int(silent_for)}s). Log: {log_path}"
            )

    def _run_fallback(
        self,
        script: str,
        game_name: str,
        last_error: str,
        fallback_model: str,
        original_prompt: str | None = None,
        save_to_library: bool = True,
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
            original_prompt=original_prompt,
        )
        if outcome == "success" and save_to_library:
            self._library.save_game(game_name, final_script)
            self._thread_emit(f"> Saved fallback-fixed '{game_name}' to the library.")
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

    def _set_robot_progress(self, value: float) -> None:
        self.query_one("#robot_progress", RobotProgressBar).progress = value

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
