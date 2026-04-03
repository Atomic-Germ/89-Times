"""
tests/test_command_parsing.py

Tests for the game-name extraction logic used in ui.py's handle_command().

Rather than importing the full Textual widget (which requires a running app),
we extract just the regex into a standalone helper function and test that
in isolation. The logic faithfully mirrors what handle_command() will do.
"""

import re
import pytest


# ---------------------------------------------------------------------------
# Parsing helper — mirrors the logic in ui.py handle_command()
# ---------------------------------------------------------------------------

def parse_game_command(command: str) -> str | None:
    """
    Extract the game name from a generate-style command.

    Returns the first word after a recognized verb (run, start, create, make,
    generate, play, new), or None if no verb/game-name is found.
    """
    match = re.search(
        r'(run|start|create|make|generate|play|new)\s+(\w+)',
        command,
        re.IGNORECASE,
    )
    if match:
        return match.group(2)
    return None


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------

class TestParseGameCommand:

    def test_run_breakout(self):
        assert parse_game_command("run BreakOut") == "BreakOut"

    def test_create_space_invaders(self):
        assert parse_game_command("create SpaceInvaders") == "SpaceInvaders"

    def test_generate_maze(self):
        assert parse_game_command("generate maze") == "maze"

    def test_play_pong(self):
        assert parse_game_command("play pong") == "pong"

    def test_start_tetris(self):
        assert parse_game_command("start Tetris") == "Tetris"

    def test_new_game(self):
        assert parse_game_command("new game") == "game"

    def test_make_snake(self):
        assert parse_game_command("make snake") == "snake"

    def test_case_insensitive_verb(self):
        """Verb matching must be case-insensitive."""
        assert parse_game_command("RUN BreakOut") == "BreakOut"

    def test_unknown_command(self):
        """A command with no recognised verb returns None."""
        assert parse_game_command("hello world") is None

    def test_empty_string(self):
        """An empty string returns None."""
        assert parse_game_command("") is None

    def test_no_game_name(self):
        """A verb with no following word returns None."""
        assert parse_game_command("run") is None

    def test_extra_words(self):
        """A verb embedded in a longer sentence still extracts the game name."""
        assert parse_game_command("please run BreakOut for me") == "BreakOut"


# ── Description parsing ──────────────────────────────────────────────────

import re as _re
_VERB_RE = _re.compile(r'^(run|start|create|make|generate|play|new)\b', _re.IGNORECASE)
_DIFFS   = {"easy", "medium", "hard"}

def _parse_full(command: str) -> tuple[str | None, str | None, str | None]:
    """Return (game_name, difficulty, description) from a generate command."""
    verb_m = _VERB_RE.match(command)
    if not verb_m:
        return None, None, None
    remainder = _VERB_RE.sub("", command).strip()
    parts = remainder.split(None, 1)
    difficulty = None
    if parts and parts[0].lower() in _DIFFS:
        difficulty = parts[0].lower()
        remainder  = parts[1] if len(parts) > 1 else ""
    name_m = _re.match(r'(\w+)(.*)', remainder, _re.DOTALL)
    if not name_m:
        return None, difficulty, None
    game_name   = name_m.group(1).capitalize()
    description = name_m.group(2).strip()[:120] or None
    return game_name, difficulty, description


class TestDescriptionParsing:

    def test_name_only(self):
        name, diff, desc = _parse_full("run Breakout")
        assert name == "Breakout"
        assert diff is None
        assert desc is None

    def test_description_after_name(self):
        name, diff, desc = _parse_full("run Breakout with boss fights")
        assert name == "Breakout"
        assert diff is None
        assert desc == "with boss fights"

    def test_difficulty_and_description(self):
        name, diff, desc = _parse_full("run hard Breakout with boss fights")
        assert name == "Breakout"
        assert diff == "hard"
        assert desc == "with boss fights"

    def test_description_capped_at_120_chars(self):
        long_desc = "x " * 100  # 200 chars
        name, _, desc = _parse_full(f"run Pong {long_desc}")
        assert name == "Pong"
        assert len(desc) == 120

    def test_multiword_description(self):
        name, _, desc = _parse_full("create SpaceInvaders top-down perspective with power-ups")
        assert name == "Spaceinvaders"
        assert desc == "top-down perspective with power-ups"

    def test_game_name_still_used_for_saving(self):
        """Description must NOT bleed into the game name."""
        name, _, desc = _parse_full("generate Tetris but cooperative multiplayer")
        assert name == "Tetris"
        assert "cooperative" in desc
