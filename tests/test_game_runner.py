"""
tests/test_game_runner.py — Tests for GameRunner crash detection and debug loop.

All subprocess calls are mocked — no actual Python processes are spawned.
"""

from __future__ import annotations

from unittest.mock import MagicMock, call, patch

import pytest

from game_runner import GameRunner


# --------------------------------------------------------------------------- #
# Helpers
# --------------------------------------------------------------------------- #

def _make_client(fix_returns: str | None = "fixed code") -> MagicMock:
    """Return a mock BackendClient whose fix_game() returns *fix_returns*."""
    client = MagicMock()
    client.fix_game.return_value = fix_returns
    return client


def _proc(returncode: int | None, stderr: bytes = b"") -> MagicMock:
    """Return a mock subprocess.Popen result."""
    proc = MagicMock()
    proc.poll.return_value = returncode
    proc.communicate.return_value = (b"", stderr)
    return proc


# --------------------------------------------------------------------------- #
# _try_run
# --------------------------------------------------------------------------- #

class TestTryRun:

    def _runner(self) -> GameRunner:
        return GameRunner(crash_wait=0.0)  # zero sleep for tests

    def test_success_when_process_still_running(self):
        runner = self._runner()
        with (
            patch("game_runner.subprocess.Popen", return_value=_proc(None)),
            patch("game_runner.GameRunner._write_temp", return_value="/tmp/x.py"),
            patch("game_runner.time.sleep"),
        ):
            result = runner._try_run("import pygame")

        assert result["crashed"] is False
        assert result["returncode"] is None

    def test_crash_on_nonzero_exit(self):
        runner = self._runner()
        stderr = b"Traceback (most recent call last):\n  NameError: name 'x' is not defined\n"
        with (
            patch("game_runner.subprocess.Popen", return_value=_proc(1, stderr)),
            patch("game_runner.GameRunner._write_temp", return_value="/tmp/x.py"),
            patch("game_runner.time.sleep"),
        ):
            result = runner._try_run("bad code")

        assert result["crashed"] is True
        assert result["returncode"] == 1
        assert "NameError" in result["error"]

    def test_no_crash_on_clean_exit(self):
        """Exit code 0 within crash_wait = clean finish, not a crash."""
        runner = self._runner()
        with (
            patch("game_runner.subprocess.Popen", return_value=_proc(0)),
            patch("game_runner.GameRunner._write_temp", return_value="/tmp/x.py"),
            patch("game_runner.time.sleep"),
        ):
            result = runner._try_run("# demo")

        assert result["crashed"] is False
        assert result["returncode"] == 0

    def test_stderr_captured_on_crash(self):
        runner = self._runner()
        stderr = b"pygame.error: display Surface quit\n"
        with (
            patch("game_runner.subprocess.Popen", return_value=_proc(1, stderr)),
            patch("game_runner.GameRunner._write_temp", return_value="/tmp/x.py"),
            patch("game_runner.time.sleep"),
        ):
            result = runner._try_run("bad")

        assert "pygame.error" in result["error"]

    def test_uses_sys_executable(self):
        """GameRunner must launch scripts with the same Python that runs the app."""
        import sys
        runner = self._runner()
        with (
            patch("game_runner.subprocess.Popen", return_value=_proc(None)) as mock_popen,
            patch("game_runner.GameRunner._write_temp", return_value="/tmp/x.py"),
            patch("game_runner.time.sleep"),
        ):
            runner._try_run("import pygame")

        launched_exe = mock_popen.call_args[0][0][0]
        assert launched_exe == sys.executable

    def test_stderr_pipe_is_set(self):
        """Crash detection requires stderr to be captured."""
        import subprocess
        runner = self._runner()
        with (
            patch("game_runner.subprocess.Popen", return_value=_proc(None)) as mock_popen,
            patch("game_runner.GameRunner._write_temp", return_value="/tmp/x.py"),
            patch("game_runner.time.sleep"),
        ):
            runner._try_run("import pygame")

        kwargs = mock_popen.call_args[1]
        assert kwargs.get("stderr") == subprocess.PIPE


# --------------------------------------------------------------------------- #
# run_with_debug_loop
# --------------------------------------------------------------------------- #

class TestRunWithDebugLoop:

    def _runner(self, max_retries: int = 3) -> GameRunner:
        return GameRunner(max_retries=max_retries, crash_wait=0.0)

    def _crash(self, error: str = "SomeError") -> dict:
        return {"crashed": True, "error": error, "returncode": 1, "path": ""}

    def _ok(self) -> dict:
        return {"crashed": False, "error": "", "returncode": None, "path": ""}

    # ── Success paths ─────────────────────────────────────────────────

    def test_success_on_first_attempt(self):
        runner = self._runner()
        messages: list[str] = []
        with patch.object(runner, "_try_run", return_value=self._ok()):
            outcome, script = runner.run_with_debug_loop(
                "good code", "Tetris", _make_client(), messages.append
            )
        assert outcome == "success"
        assert script == "good code"
        assert any("✅" in m for m in messages)

    def test_success_after_one_retry(self):
        runner = self._runner()
        messages: list[str] = []
        client = _make_client("fixed code")
        results = iter([self._crash(), self._ok()])
        with patch.object(runner, "_try_run", side_effect=results):
            outcome, script = runner.run_with_debug_loop(
                "broken", "Pong", client, messages.append
            )
        assert outcome == "success"
        assert script == "fixed code"
        assert client.fix_game.call_count == 1

    def test_fix_game_receives_crash_error(self):
        """The exact stderr text must be forwarded to fix_game."""
        runner = self._runner(max_retries=2)
        messages: list[str] = []
        client = _make_client("fixed")
        results = iter([self._crash("AttributeError: foo"), self._ok()])
        with patch.object(runner, "_try_run", side_effect=results):
            runner.run_with_debug_loop("bad", "Snake", client, messages.append)
        _, called_error, _ = client.fix_game.call_args[0]
        assert "AttributeError: foo" in called_error

    # ── Max-retries paths ─────────────────────────────────────────────

    def test_max_retries_with_fallback_configured(self):
        runner = self._runner(max_retries=2)
        messages: list[str] = []
        with patch.object(runner, "_try_run", return_value=self._crash()):
            outcome, _ = runner.run_with_debug_loop(
                "broken", "Asteroids", _make_client(), messages.append,
                fallback_model="gpt-4o",
            )
        assert outcome == "max_retries"
        # Caller must be prompted to choose
        assert any("fallback" in m.lower() for m in messages)

    def test_gave_up_when_no_fallback_model(self):
        runner = self._runner(max_retries=2)
        messages: list[str] = []
        with patch.object(runner, "_try_run", return_value=self._crash()):
            outcome, _ = runner.run_with_debug_loop(
                "broken", "Asteroids", _make_client(), messages.append,
                fallback_model=None,
            )
        assert outcome == "gave_up"

    def test_correct_number_of_fix_calls(self):
        """fix_game should be called max_retries-1 times (not on the last attempt)."""
        runner = self._runner(max_retries=3)
        client = _make_client("still broken")
        with patch.object(runner, "_try_run", return_value=self._crash()):
            runner.run_with_debug_loop(
                "broken", "Game", client, lambda _: None, fallback_model=None
            )
        # Attempts: 1 (crash, call fix), 2 (crash, call fix), 3 (crash, give up)
        assert client.fix_game.call_count == runner.max_retries - 1

    # ── No-backend path ───────────────────────────────────────────────

    def test_no_backend_stops_loop(self):
        runner = self._runner(max_retries=3)
        client = _make_client(fix_returns=None)
        with patch.object(runner, "_try_run", return_value=self._crash()):
            outcome, _ = runner.run_with_debug_loop(
                "broken", "Game", client, lambda _: None
            )
        assert outcome == "no_backend"
        # Loop should stop after first failed fix, not keep retrying
        assert client.fix_game.call_count == 1

    # ── Status messages ───────────────────────────────────────────────

    def test_crash_message_emitted(self):
        runner = self._runner(max_retries=1)
        messages: list[str] = []
        client = _make_client(fix_returns=None)
        with patch.object(runner, "_try_run", return_value=self._crash("BadError")):
            runner.run_with_debug_loop("x", "Test", client, messages.append)
        assert any("💥" in m for m in messages)

    def test_launch_message_emitted(self):
        runner = self._runner()
        messages: list[str] = []
        with patch.object(runner, "_try_run", return_value=self._ok()):
            runner.run_with_debug_loop("x", "Test", _make_client(), messages.append)
        assert any("🕹" in m for m in messages)

    def test_fix_received_message_emitted_on_retry(self):
        runner = self._runner(max_retries=2)
        messages: list[str] = []
        results = iter([self._crash(), self._ok()])
        with patch.object(runner, "_try_run", side_effect=results):
            runner.run_with_debug_loop("x", "Test", _make_client(), messages.append)
        assert any("Fix received" in m or "📦" in m for m in messages)


# --------------------------------------------------------------------------- #
# run_with_fallback_model
# --------------------------------------------------------------------------- #

class TestRunWithFallbackModel:

    def _runner(self) -> GameRunner:
        return GameRunner(crash_wait=0.0)

    def _crash(self) -> dict:
        return {"crashed": True, "error": "err", "returncode": 1, "path": ""}

    def _ok(self) -> dict:
        return {"crashed": False, "error": "", "returncode": None, "path": ""}

    def test_success_when_fix_works(self):
        runner = self._runner()
        messages: list[str] = []
        client = _make_client("fallback fixed")
        with patch.object(runner, "_try_run", return_value=self._ok()):
            outcome, script = runner.run_with_fallback_model(
                "broken", "err", "Game", client, messages.append, "gpt-4o"
            )
        assert outcome == "success"
        assert script == "fallback fixed"
        client.fix_game.assert_called_once()
        assert client.fix_game.call_args[1].get("model") == "gpt-4o"

    def test_gave_up_when_fallback_also_crashes(self):
        runner = self._runner()
        messages: list[str] = []
        client = _make_client("still broken")
        with patch.object(runner, "_try_run", return_value=self._crash()):
            outcome, _ = runner.run_with_fallback_model(
                "broken", "err", "Game", client, messages.append, "gpt-4o"
            )
        assert outcome == "gave_up"

    def test_no_backend_when_fix_returns_none(self):
        runner = self._runner()
        client = _make_client(fix_returns=None)
        outcome, _ = runner.run_with_fallback_model(
            "broken", "err", "Game", client, lambda _: None, "gpt-4o"
        )
        assert outcome == "no_backend"
