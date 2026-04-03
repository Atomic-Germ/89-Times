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
