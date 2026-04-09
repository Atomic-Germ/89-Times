"""
config.py — User configuration for the RetroTV Game Generator.

Config is loaded from ~/.retrotv/config.toml (created with defaults on first run).
Falls back gracefully to built-in defaults if the file is absent or malformed.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

try:
    import tomllib  # Python 3.11+ stdlib
except ImportError:
    try:
        import tomli as tomllib  # type: ignore[no-redef]
    except ImportError:
        tomllib = None  # type: ignore[assignment]

# ------------------------------------------------------------------ #
# Config dataclass
# ------------------------------------------------------------------ #

@dataclass
class TrainingConfig:
    model: str = ""  # empty = use top-level model
    output_dir: str = "~/.retrotv/training/runs"
    fine_tune_type: str = "lora"
    optimizer: str = "adam"
    seed: int = 0
    batch_size: int = 1
    iters: int = 200
    num_layers: int = 16
    learning_rate: float = 1e-5
    steps_per_report: int = 10
    steps_per_eval: int = 100
    val_batches: int = 10
    max_seq_length: int = 2048
    chunk_overlap: int = 128
    save_every: int = 100
    grad_checkpoint: bool = True
    grad_accumulation_steps: int = 1
    clear_cache_threshold: int = 0
    mask_prompt: bool = False
    pre_split_long_examples: bool = True
    lora_rank: int = 8
    lora_dropout: float = 0.0
    lora_scale: float = 20.0


@dataclass
class OllamaConfig:
    """Configuration for an Ollama backend server."""
    enabled:     bool  = False
    url:         str   = "http://localhost:11434"
    model:       str   = "qwen3:8b"
    timeout:     int   = 600
    temperature: float = 0.6
    max_tokens:  int   = 81920
    think:       bool  = False  # separate thinking content on supporting models


@dataclass
class Config:
    backend_url: str   = "http://localhost:8080"
    model:       str   = "bat2140/Qwen3-4B-Instruct-2507-mlx-8Bit"
    timeout:     int   = 12000
    temperature: float = 0.6
    max_tokens:  int   = 81920
    max_retries: int   = 5    # debug-loop retry count before offering fallback
    crash_wait:  float = 4.0  # seconds to wait before declaring a game "running"
    fallback_model: str = "introvoyz041/LFM2-8B-A1B-8bit-MLX-mlx-8Bit" # smarter model for the final retry (e.g. "gpt-4o")
    fix_backend: str   = "local"  # "local" or "ollama" — which backend handles fix_game()
    training: TrainingConfig = field(default_factory=TrainingConfig)
    ollama: OllamaConfig = field(default_factory=OllamaConfig)

# ------------------------------------------------------------------ #
# Paths
# ------------------------------------------------------------------ #

def _retrotv_dir() -> Path:
    path = Path.home() / ".retrotv"
    path.mkdir(parents=True, exist_ok=True)
    return path

def _config_path() -> Path:
    return _retrotv_dir() / "config.toml"

# ------------------------------------------------------------------ #
# Example config written on first run
# ------------------------------------------------------------------ #

_EXAMPLE_CONFIG = """\
# RetroTV Game Generator — configuration
# Edit and save; changes take effect on next launch.

backend_url    = "http://localhost:8080"
model          = "local-model"
timeout        = 12000
temperature    = 0.6
max_tokens     = 81920
max_retries    = 5
crash_wait     = 4.0   # increase on slow hardware, decrease for faster feedback
# fallback_model = "gpt-4o"   # uncomment + set to enable smarter-model fallback
# fix_backend  = "ollama"     # "local" (default) or "ollama" — route fix requests to Ollama

[ollama]
# enabled     = true
# url         = "http://localhost:11434"
# model       = "qwen3:8b"
# timeout     = 600
# temperature = 0.6
# max_tokens  = 81920
# think       = false          # set true for thinking-model support (Qwen3, etc.)

[training]
# model = "mlx-community/gemma-4-e4b-it-8bit"  # optional override; defaults to top-level model
output_dir = "~/.retrotv/training/runs"
fine_tune_type = "lora"
optimizer = "adam"
seed = 0
batch_size = 1
iters = 200
num_layers = 16
learning_rate = 1e-5
steps_per_report = 10
steps_per_eval = 100
val_batches = 10
max_seq_length = 2048
chunk_overlap = 128
save_every = 100
grad_checkpoint = true
grad_accumulation_steps = 1
clear_cache_threshold = 0
mask_prompt = false
pre_split_long_examples = true
lora_rank = 8
lora_dropout = 0.0
lora_scale = 20.0
"""

# ------------------------------------------------------------------ #
# Public API
# ------------------------------------------------------------------ #

def load_config() -> Config:
    """
    Load config from ~/.retrotv/config.toml.
    Writes an example file if absent. Returns defaults on any error.
    """
    path = _config_path()

    if not path.exists():
        path.write_text(_EXAMPLE_CONFIG, encoding="utf-8")
        return Config()

    if tomllib is None:
        # Can't parse TOML without a library — return defaults
        return Config()

    try:
        with path.open("rb") as fh:
            data = tomllib.load(fh)

        # ── Ollama section ────────────────────────────────────────────
        ollama_data = data.get("ollama", {}) or {}
        default_ollama = OllamaConfig()
        ollama = OllamaConfig(
            enabled=bool(ollama_data.get("enabled", default_ollama.enabled)),
            url=str(ollama_data.get("url", default_ollama.url)),
            model=str(ollama_data.get("model", default_ollama.model)),
            timeout=int(ollama_data.get("timeout", default_ollama.timeout)),
            temperature=float(ollama_data.get("temperature", default_ollama.temperature)),
            max_tokens=int(ollama_data.get("max_tokens", default_ollama.max_tokens)),
            think=bool(ollama_data.get("think", default_ollama.think)),
        )

        # ── Training section ──────────────────────────────────────────
        training_data = data.get("training", {}) or {}
        default_training = TrainingConfig()
        training = TrainingConfig(
            model=str(training_data.get("model", default_training.model)),
            output_dir=str(training_data.get("output_dir", default_training.output_dir)),
            fine_tune_type=str(training_data.get("fine_tune_type", default_training.fine_tune_type)),
            optimizer=str(training_data.get("optimizer", default_training.optimizer)),
            seed=int(training_data.get("seed", default_training.seed)),
            batch_size=int(training_data.get("batch_size", default_training.batch_size)),
            iters=int(training_data.get("iters", default_training.iters)),
            num_layers=int(training_data.get("num_layers", default_training.num_layers)),
            learning_rate=float(training_data.get("learning_rate", default_training.learning_rate)),
            steps_per_report=int(training_data.get("steps_per_report", default_training.steps_per_report)),
            steps_per_eval=int(training_data.get("steps_per_eval", default_training.steps_per_eval)),
            val_batches=int(training_data.get("val_batches", default_training.val_batches)),
            max_seq_length=int(training_data.get("max_seq_length", default_training.max_seq_length)),
            chunk_overlap=int(training_data.get("chunk_overlap", default_training.chunk_overlap)),
            save_every=int(training_data.get("save_every", default_training.save_every)),
            grad_checkpoint=bool(training_data.get("grad_checkpoint", default_training.grad_checkpoint)),
            grad_accumulation_steps=int(training_data.get("grad_accumulation_steps", default_training.grad_accumulation_steps)),
            clear_cache_threshold=int(training_data.get("clear_cache_threshold", default_training.clear_cache_threshold)),
            mask_prompt=bool(training_data.get("mask_prompt", default_training.mask_prompt)),
            pre_split_long_examples=bool(training_data.get("pre_split_long_examples", default_training.pre_split_long_examples)),
            lora_rank=int(training_data.get("lora_rank", default_training.lora_rank)),
            lora_dropout=float(training_data.get("lora_dropout", default_training.lora_dropout)),
            lora_scale=float(training_data.get("lora_scale", default_training.lora_scale)),
        )

        return Config(
            backend_url=data.get("backend_url", Config.backend_url),
            model=data.get("model",             Config.model),
            timeout=int(data.get("timeout",      Config.timeout)),
            temperature=float(data.get("temperature", Config.temperature)),
            max_tokens=int(data.get("max_tokens",     Config.max_tokens)),
            max_retries=int(data.get("max_retries",   Config.max_retries)),
            crash_wait=float(data.get("crash_wait",    Config.crash_wait)),
            fallback_model=str(data.get("fallback_model", Config.fallback_model)),
            fix_backend=str(data.get("fix_backend", Config.fix_backend)),
            training=training,
            ollama=ollama,
        )
    except Exception:
        return Config()


def save_config(config: Config) -> None:
    """Write *config* back to ~/.retrotv/config.toml."""
    training = config.training
    ollama = config.ollama
    lines = [
        "# RetroTV Game Generator \u2014 configuration\n\n",
        f'backend_url    = "{config.backend_url}"\n',
        f'model          = "{config.model}"\n',
        f"timeout        = {config.timeout}\n",
        f"temperature    = {config.temperature}\n",
        f"max_tokens     = {config.max_tokens}\n",
        f"max_retries    = {config.max_retries}\n",
        f"crash_wait     = {config.crash_wait}\n",
        f'fallback_model = "{config.fallback_model}"\n',
        f'fix_backend    = "{config.fix_backend}"\n\n',
        "[ollama]\n",
        f"enabled     = {str(ollama.enabled).lower()}\n",
        f'url         = "{ollama.url}"\n',
        f'model       = "{ollama.model}"\n',
        f"timeout     = {ollama.timeout}\n",
        f"temperature = {ollama.temperature}\n",
        f"max_tokens  = {ollama.max_tokens}\n",
        f"think       = {str(ollama.think).lower()}\n\n",
        "[training]\n",
        f'model = "{training.model}"\n',
        f'output_dir = "{training.output_dir}"\n',
        f'fine_tune_type = "{training.fine_tune_type}"\n',
        f'optimizer = "{training.optimizer}"\n',
        f"seed = {training.seed}\n",
        f"batch_size = {training.batch_size}\n",
        f"iters = {training.iters}\n",
        f"num_layers = {training.num_layers}\n",
        f"learning_rate = {training.learning_rate}\n",
        f"steps_per_report = {training.steps_per_report}\n",
        f"steps_per_eval = {training.steps_per_eval}\n",
        f"val_batches = {training.val_batches}\n",
        f"max_seq_length = {training.max_seq_length}\n",
        f"chunk_overlap = {training.chunk_overlap}\n",
        f"save_every = {training.save_every}\n",
        f"grad_checkpoint = {str(training.grad_checkpoint).lower()}\n",
        f"grad_accumulation_steps = {training.grad_accumulation_steps}\n",
        f"clear_cache_threshold = {training.clear_cache_threshold}\n",
        f"mask_prompt = {str(training.mask_prompt).lower()}\n",
        f"pre_split_long_examples = {str(training.pre_split_long_examples).lower()}\n",
        f"lora_rank = {training.lora_rank}\n",
        f"lora_dropout = {training.lora_dropout}\n",
        f"lora_scale = {training.lora_scale}\n",
    ]
    _config_path().write_text("".join(lines), encoding="utf-8")
