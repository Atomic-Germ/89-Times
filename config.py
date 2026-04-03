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
    backend_url: str  = "http://localhost:8080"
    model:       str  = "local-model"
    timeout:     int  = 120
    temperature: float = 0.7
    max_tokens:  int  = 4096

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

backend_url = "http://localhost:8080"
model       = "local-model"
timeout     = 120
temperature = 0.7
max_tokens  = 4096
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
            model=data.get("model",       Config.model),
            timeout=int(data.get("timeout",    Config.timeout)),
            temperature=float(data.get("temperature", Config.temperature)),
            max_tokens=int(data.get("max_tokens", Config.max_tokens)),
        )
    except Exception:
        return Config()


def save_config(config: Config) -> None:
    """Write *config* back to ~/.retrotv/config.toml."""
    lines = [
        "# RetroTV Game Generator — configuration\n\n",
        f'backend_url = "{config.backend_url}"\n',
        f'model       = "{config.model}"\n',
        f"timeout     = {config.timeout}\n",
        f"temperature = {config.temperature}\n",
        f"max_tokens  = {config.max_tokens}\n",
    ]
    _config_path().write_text("".join(lines), encoding="utf-8")
