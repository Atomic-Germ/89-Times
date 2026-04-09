"""
commands.py — Command history and help registry for the RetroTV TUI.
"""

from __future__ import annotations

from collections import deque

# ------------------------------------------------------------------ #
# Help registry
# ------------------------------------------------------------------ #

HELP_TEXT: dict[str, str] = {
    "run/start/create/make <name> [desc]": "Generate and launch a game",
    "run <easy|medium|hard> <name>":       "Generate with a difficulty setting",
    "list":                                "List all saved games in your library",
    "load <name>":                         "Run a previously saved game",
    "improve <name> [desc]":               "Improve a saved game with optional direction",
    "preview <name>":                      "Print a saved game's script",
    "delete <name>":                       "Delete a saved game from the library",
    "dataset list":                        "List successes in the training dataset",
    "dataset add <name>":                  "Add a saved game to the dataset",
    "dataset remove <id>":                 "Remove a dataset entry by ID",
    "dataset analyze":                     "Analyze token lengths for LoRA training",
    "dataset train":                       "Train a LoRA adapter on your dataset",
    "dataset train resume":                "Resume from the latest adapter checkpoint",
    "dataset train status":                "Show current / last training status",
    "dataset train logs":                  "Tail the current / last training log",
    "dataset train stop":                  "Stop the active LoRA training run",
    "config":                              "Show current configuration",
    "ollama status":                        "Check Ollama server connection",
    "ollama list":                          "List models available on the Ollama server",
    "ollama pull <model>":                  "Download a model to the Ollama server",
    "help":                                "Show this help text",
}

# ------------------------------------------------------------------ #
# Command history
# ------------------------------------------------------------------ #

class CommandHistory:
    """
    Stores the last MAX_SIZE commands and supports cursor-based
    navigation (up = older, down = newer) for an Input widget.
    """

    MAX_SIZE = 50

    def __init__(self) -> None:
        self._history: deque[str] = deque(maxlen=self.MAX_SIZE)
        self._cursor: int = -1  # -1 means "at the live prompt"

    def push(self, cmd: str) -> None:
        """Record a submitted command and reset the navigation cursor."""
        if cmd and (not self._history or self._history[-1] != cmd):
            self._history.append(cmd)
        self._cursor = -1

    def prev(self) -> str | None:
        """
        Move the cursor one step backward (older entry).
        Returns the command string, or None if history is empty.
        """
        if not self._history:
            return None
        if self._cursor == -1:
            self._cursor = len(self._history) - 1
        elif self._cursor > 0:
            self._cursor -= 1
        return self._history[self._cursor]

    def next(self) -> str | None:
        """
        Move the cursor one step forward (newer entry).
        Returns the command string, or None if back at the live prompt.
        """
        if self._cursor == -1:
            return None
        self._cursor += 1
        if self._cursor >= len(self._history):
            self._cursor = -1
            return None
        return self._history[self._cursor]

    def reset(self) -> None:
        """Reset cursor to the live-prompt position."""
        self._cursor = -1
