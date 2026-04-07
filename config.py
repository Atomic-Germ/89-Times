"""
config.py — User configuration for the RetroTV Game Generator.

Config is loaded from ~/.retrotv/config.toml (created with defaults on first run).
Falls back gracefully to built-in defaults if the file is absent or malformed.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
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
class Config:
    backend_url: str   = "http://localhost:8080"
    model:       str   = "bat2140/Qwen3-4B-Instruct-2507-mlx-8Bit"
    timeout:     int   = 12000
    temperature: float = 0.6
    max_tokens:  int   = 81920
    max_retries: int   = 5    # debug-loop retry count before offering fallback
    crash_wait:  float = 4.0  # seconds to wait before declaring a game "running"
    fallback_model: str = "introvoyz041/LFM2-8B-A1B-8bit-MLX-mlx-8Bit" # smarter model for the final retry (e.g. "gpt-4o")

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
        return Config(
            backend_url=data.get("backend_url", Config.backend_url),
            model=data.get("model",             Config.model),
            timeout=int(data.get("timeout",      Config.timeout)),
            temperature=float(data.get("temperature", Config.temperature)),
            max_tokens=int(data.get("max_tokens",     Config.max_tokens)),
            max_retries=int(data.get("max_retries",   Config.max_retries)),
            crash_wait=float(data.get("crash_wait",    Config.crash_wait)),
            fallback_model=str(data.get("fallback_model", Config.fallback_model)),
        )
    except Exception:
        return Config()


def save_config(config: Config) -> None:
    """Write *config* back to ~/.retrotv/config.toml."""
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
    ]
    _config_path().write_text("".join(lines), encoding="utf-8")
