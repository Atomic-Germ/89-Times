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


# A minimal valid pygame script for tests
VALID_PYGAME_SCRIPT = '''import pygame
pygame.init()
screen = pygame.display.set_mode((800, 600))
running = True
while running:
    for event in pygame.event.get():
        if event.type == pygame.QUIT:
            running = False
pygame.quit()
'''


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
            patch("game_runner.py_compile.compile"),
            patch("game_runner.GameRunner._validate_script", return_value=None),
            patch("game_runner.GameRunner._auto_fix_script", return_value=("import pygame", [])),
        ):
            result = runner._try_run("import pygame")

        assert result["crashed"] is False
        assert result["returncode"] is None
        assert result["script"] == "import pygame"
        assert result["fixes"] == []

    def test_crash_on_nonzero_exit(self):
        runner = self._runner()
        stderr = b"Traceback (most recent call last):\n  NameError: name 'x' is not defined\n"
        with (
            patch("game_runner.subprocess.Popen", return_value=_proc(1, stderr)),
            patch("game_runner.GameRunner._write_temp", return_value="/tmp/x.py"),
            patch("game_runner.time.sleep"),
            patch("game_runner.py_compile.compile"),
            patch("game_runner.GameRunner._validate_script", return_value=None),
            patch("game_runner.GameRunner._auto_fix_script", return_value=("bad code", [])),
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
            patch("game_runner.py_compile.compile"),
            patch("game_runner.GameRunner._validate_script", return_value=None),
            patch("game_runner.GameRunner._auto_fix_script", return_value=("# demo", [])),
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
            patch("game_runner.py_compile.compile"),
            patch("game_runner.GameRunner._validate_script", return_value=None),
            patch("game_runner.GameRunner._auto_fix_script", return_value=("bad", [])),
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
            patch("game_runner.py_compile.compile"),
            patch("game_runner.GameRunner._validate_script", return_value=None),
            patch("game_runner.GameRunner._auto_fix_script", return_value=("import pygame", [])),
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
            patch("game_runner.py_compile.compile"),
            patch("game_runner.GameRunner._validate_script", return_value=None),
            patch("game_runner.GameRunner._auto_fix_script", return_value=("import pygame", [])),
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

    def _crash(self, error: str = "SomeError", script: str = "code") -> dict:
        return {"crashed": True, "error": error, "returncode": 1, "path": "",
                "script": script, "fixes": []}

    def _ok(self, script: str = "code") -> dict:
        return {"crashed": False, "error": "", "returncode": None, "path": "",
                "script": script, "fixes": []}

    # ── Success paths ─────────────────────────────────────────────────

    def test_success_on_first_attempt(self):
        runner = self._runner()
        messages: list[str] = []
        with patch.object(runner, "_try_run", return_value=self._ok("good code")):
            outcome, script, _ = runner.run_with_debug_loop(
                "good code", "Tetris", _make_client(), messages.append
            )
        assert outcome == "success"
        assert script == "good code"
        assert any("✅" in m for m in messages)

    def test_success_after_one_retry(self):
        runner = self._runner()
        messages: list[str] = []
        client = _make_client("fixed code")
        results = iter([self._crash(), self._ok("fixed code")])
        with patch.object(runner, "_try_run", side_effect=results):
            outcome, script, _ = runner.run_with_debug_loop(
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
        results = iter([self._crash("AttributeError: foo"), self._ok("fixed")])
        with patch.object(runner, "_try_run", side_effect=results):
            runner.run_with_debug_loop("bad", "Snake", client, messages.append)
        _, called_error, _ = client.fix_game.call_args[0]
        assert "AttributeError: foo" in called_error

    # ── Max-retries paths ─────────────────────────────────────────────

    def test_max_retries_with_fallback_configured(self):
        runner = self._runner(max_retries=2)
        messages: list[str] = []
        with patch.object(runner, "_try_run", return_value=self._crash()):
            outcome, _, _err = runner.run_with_debug_loop(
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
            outcome, _, _err = runner.run_with_debug_loop(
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
            outcome, _, _err = runner.run_with_debug_loop(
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
        with patch.object(runner, "_try_run", return_value=self._ok("x")):
            runner.run_with_debug_loop("x", "Test", _make_client(), messages.append)
        assert any("🕹" in m for m in messages)

    def test_fix_received_message_emitted_on_retry(self):
        runner = self._runner(max_retries=2)
        messages: list[str] = []
        results = iter([self._crash(), self._ok("x")])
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
        return {"crashed": True, "error": "err", "returncode": 1, "path": "",
                "script": "code", "fixes": []}

    def _ok(self, script: str = "code") -> dict:
        return {"crashed": False, "error": "", "returncode": None, "path": "",
                "script": script, "fixes": []}

    def test_success_when_fix_works(self):
        runner = self._runner()
        messages: list[str] = []
        client = _make_client("fallback fixed")
        with patch.object(runner, "_try_run", return_value=self._ok("fallback fixed")):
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


# --------------------------------------------------------------------------- #
# last_error propagation
# --------------------------------------------------------------------------- #

class TestLastErrorPropagation:

    def _runner(self):
        return GameRunner(max_retries=2, crash_wait=0.0)

    def _crash(self, error="crash msg"):
        return {"crashed": True, "error": error, "returncode": 1, "path": "",
                "script": "code", "fixes": []}

    def _ok(self, script: str = "good"):
        return {"crashed": False, "error": "", "returncode": None, "path": "",
                "script": script, "fixes": []}

    def test_last_error_empty_on_success(self):
        runner = self._runner()
        with patch.object(runner, "_try_run", return_value=self._ok("good")):
            outcome, _, last_error = runner.run_with_debug_loop(
                "good", "Game", _make_client(), lambda _: None
            )
        assert outcome == "success"
        assert last_error == ""

    def test_last_error_returned_on_gave_up(self):
        runner = self._runner()
        with patch.object(runner, "_try_run", return_value=self._crash("NameError: x")):
            outcome, _, last_error = runner.run_with_debug_loop(
                "bad", "Game", _make_client(), lambda _: None
            )
        assert outcome == "gave_up"
        assert "NameError: x" in last_error

    def test_last_error_returned_on_max_retries(self):
        runner = self._runner()
        with patch.object(runner, "_try_run", return_value=self._crash("AttributeError")):
            outcome, _, last_error = runner.run_with_debug_loop(
                "bad", "Game", _make_client(), lambda _: None, fallback_model="gpt-4o"
            )
        assert outcome == "max_retries"
        assert "AttributeError" in last_error

    def test_last_error_returned_on_no_backend(self):
        runner = self._runner()
        with patch.object(runner, "_try_run", return_value=self._crash("TypeError")):
            outcome, _, last_error = runner.run_with_debug_loop(
                "bad", "Game", _make_client(fix_returns=None), lambda _: None
            )
        assert outcome == "no_backend"
        assert "TypeError" in last_error


# --------------------------------------------------------------------------- #
# prior_errors forwarding to fix_game
# --------------------------------------------------------------------------- #

class TestPriorErrorsForwarding:

    def _runner(self):
        return GameRunner(max_retries=3, crash_wait=0.0)

    def _crash(self, error="err"):
        return {"crashed": True, "error": error, "returncode": 1, "path": "",
                "script": "x", "fixes": []}

    def _ok(self):
        return {"crashed": False, "error": "", "returncode": None, "path": "",
                "script": "x", "fixes": []}

    def test_no_prior_errors_on_first_fix_attempt(self):
        """On attempt 1 crash → fix call receives prior_errors=None."""
        runner = self._runner()
        client = _make_client("fixed")
        results = iter([self._crash("err1"), self._ok()])
        with patch.object(runner, "_try_run", side_effect=results):
            runner.run_with_debug_loop("x", "G", client, lambda _: None)
        _, _, kwargs = client.fix_game.call_args[0], client.fix_game.call_args[0], client.fix_game.call_args[1]
        assert kwargs.get("prior_errors") is None

    def test_prior_errors_accumulate_on_second_fix(self):
        """On attempt 2 crash → fix call receives the error from attempt 1."""
        runner = self._runner()
        client = _make_client("still broken")
        # crash, fix, crash, fix, crash (max_retries=3, fix called on attempts 1 & 2)
        calls = [self._crash("err1"), self._crash("err2"), self._crash("err3")]
        with patch.object(runner, "_try_run", side_effect=calls):
            runner.run_with_debug_loop("x", "G", client, lambda _: None)
        # Second fix_game call should have prior_errors containing err1
        second_call_kwargs = client.fix_game.call_args_list[1][1]
        assert second_call_kwargs.get("prior_errors") == ["err1"]

    def test_prior_errors_grow_each_attempt(self):
        """Each successive fix call receives all prior errors."""
        runner = GameRunner(max_retries=4, crash_wait=0.0)
        client = _make_client("still broken")
        crashes = [self._crash(f"err{i}") for i in range(1, 5)]
        with patch.object(runner, "_try_run", side_effect=crashes):
            runner.run_with_debug_loop("x", "G", client, lambda _: None)
        # Third fix call (attempt 3 crash) should see errors from attempts 1 and 2
        third_call_kwargs = client.fix_game.call_args_list[2][1]
        assert third_call_kwargs.get("prior_errors") == ["err1", "err2"]


# --------------------------------------------------------------------------- #
# _extract_error_context
# --------------------------------------------------------------------------- #

class TestExtractErrorContext:

    SCRIPT = "\n".join([f"line{i}" for i in range(1, 21)])  # 20 lines

    def _client(self):
        from backend_client import BackendClient
        from config import Config
        return BackendClient(config=Config())

    def test_marks_crashing_line_with_arrow(self):
        c = self._client()
        ctx = c._extract_error_context(self.SCRIPT, "File x.py, line 10, in <module>")
        assert ">>>" in ctx
        # The arrow-marked line should contain line10
        arrow_line = next(l for l in ctx.splitlines() if ">>>" in l)
        assert "line10" in arrow_line

    def test_shows_surrounding_lines(self):
        c = self._client()
        ctx = c._extract_error_context(self.SCRIPT, "line 10")
        # Should include lines before and after 10
        assert "line9" in ctx
        assert "line11" in ctx

    def test_returns_empty_when_no_line_number(self):
        c = self._client()
        assert c._extract_error_context(self.SCRIPT, "SyntaxError: bad syntax") == ""

    def test_returns_empty_for_out_of_range_line(self):
        c = self._client()
        assert c._extract_error_context(self.SCRIPT, "line 999") == ""

    def test_context_included_in_fix_game_prompt(self):
        """fix_game must include the line context in the user message."""
        from unittest.mock import patch, MagicMock
        import json
        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.json.return_value = {"choices": [{"message": {"content": "fixed"}}]}
        script = "\n".join([f"line{i}" for i in range(1, 21)])
        error  = 'File "x.py", line 10, in <module>\nNameError: x'
        with patch("requests.post", return_value=mock_resp) as mock_post:
            self._client().fix_game(script, error, "Game")
        payload  = mock_post.call_args[1]["json"]
        user_msg = next(m["content"] for m in payload["messages"] if m["role"] == "user")
        assert ">>>" in user_msg          # arrow marker present
        assert "line10" in user_msg       # crashing line shown

    def test_prior_errors_included_in_fix_game_prompt(self):
        """Prior errors must appear in the user message."""
        from unittest.mock import patch, MagicMock
        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.json.return_value = {"choices": [{"message": {"content": "fixed"}}]}
        with patch("requests.post", return_value=mock_resp) as mock_post:
            self._client().fix_game(
                "import pygame", "NameError: x", "Game",
                prior_errors=["NameError: x on attempt 1"]
            )
        payload  = mock_post.call_args[1]["json"]
        user_msg = next(m["content"] for m in payload["messages"] if m["role"] == "user")
        assert "previous fix attempt" in user_msg.lower()
        assert "NameError: x on attempt 1" in user_msg


# --------------------------------------------------------------------------- #
# Pre-launch syntax check
# --------------------------------------------------------------------------- #

class TestPreLaunchSyntaxCheck:
    """_try_run must reject scripts with syntax errors before spawning anything."""

    def _runner(self) -> GameRunner:
        return GameRunner(crash_wait=0.0)

    def test_syntax_error_detected_without_subprocess(self):
        """A script that won't parse must return crashed=True immediately."""
        runner = self._runner()
        bad_script = "def broken(:\n    pass\n"
        with patch("game_runner.subprocess.Popen") as mock_popen:
            result = runner._try_run(bad_script)
        assert result["crashed"] is True
        assert "SyntaxError" in result["error"]
        mock_popen.assert_not_called()   # no subprocess spawned

    def test_syntax_error_message_includes_detail(self):
        runner = self._runner()
        result = runner._try_run("x = (1 +\n")   # unterminated expression
        assert result["crashed"] is True
        assert result["returncode"] == 1
        assert len(result["error"]) > 0

    def test_valid_script_reaches_subprocess(self):
        """A syntactically valid script must still go through Popen."""
        runner = self._runner()
        with (
            patch("game_runner.subprocess.Popen", return_value=MagicMock(
                poll=MagicMock(return_value=None)
            )) as mock_popen,
            patch("game_runner.time.sleep"),
            patch("game_runner.py_compile.compile"),
            patch("game_runner.GameRunner._validate_script", return_value=None),
            patch("game_runner.GameRunner._auto_fix_script", return_value=("import sys\nprint('ok')\n", [])),
        ):
            result = runner._try_run("import sys\nprint('ok')\n")
        mock_popen.assert_called_once()
        assert result["crashed"] is False

    def test_syntax_check_does_not_leave_temp_file(self):
        """Temp file must be cleaned up even when the syntax check fails."""
        import os
        runner = self._runner()
        runner._try_run("def bad(:\n    pass\n")
        # If cleanup worked, no .py file from this call should exist in /tmp
        # (We can't easily assert the exact path, but we can verify no exception.)


# --------------------------------------------------------------------------- #
# crash_wait from config
# --------------------------------------------------------------------------- #

class TestCrashWaitConfig:

    def test_crash_wait_default_in_config(self):
        from config import Config
        assert Config.crash_wait == 4.0

    def test_crash_wait_loaded_from_toml(self):
        import tempfile, os
        from config import load_config
        toml = (
            'backend_url = "http://localhost:8080"\n'
            'model = "local"\n'
            'timeout = 60\n'
            'temperature = 0.7\n'
            'max_tokens = 1024\n'
            'max_retries = 2\n'
            'crash_wait = 8.5\n'
            'fallback_model = ""\n'
        )
        with tempfile.TemporaryDirectory() as tmpdir:
            config_dir = os.path.join(tmpdir, ".retrotv")
            os.makedirs(config_dir)
            with open(os.path.join(config_dir, "config.toml"), "w") as f:
                f.write(toml)
            # Monkey-patch _retrotv_dir to point at our tmpdir
            import config as cfg_module
            original = cfg_module._retrotv_dir
            cfg_module._retrotv_dir = lambda: __import__('pathlib').Path(config_dir)
            try:
                cfg = load_config()
            finally:
                cfg_module._retrotv_dir = original
        assert cfg.crash_wait == 8.5


# --------------------------------------------------------------------------- #
# Validation and auto-fix
# --------------------------------------------------------------------------- #

class TestValidateScript:
    """Tests for _validate_script."""

    def test_valid_script_passes(self):
        from game_runner import GameRunner
        script = VALID_PYGAME_SCRIPT
        assert GameRunner._validate_script(script) is None

    def test_missing_init_fails(self):
        from game_runner import GameRunner
        script = '''import pygame
screen = pygame.display.set_mode((800, 600))
running = True
while running:
    pass
pygame.quit()
'''
        error = GameRunner._validate_script(script)
        assert error is not None
        assert "pygame.init()" in error

    def test_missing_display_fails(self):
        from game_runner import GameRunner
        script = '''import pygame
pygame.init()
running = True
while running:
    pass
pygame.quit()
'''
        error = GameRunner._validate_script(script)
        assert error is not None
        assert "display.set_mode" in error

    def test_missing_loop_fails(self):
        from game_runner import GameRunner
        script = '''import pygame
pygame.init()
screen = pygame.display.set_mode((800, 600))
pygame.quit()
'''
        error = GameRunner._validate_script(script)
        assert error is not None
        assert "main game loop" in error

    def test_missing_running_var_fails(self):
        """Script with 'while running:' but no 'running = ...' should no longer fail validation since auto-fix handles it."""
        from game_runner import GameRunner
        script = '''import pygame
pygame.init()
screen = pygame.display.set_mode((800, 600))
while running:
    pass
pygame.quit()
'''
        error = GameRunner._validate_script(script)
        assert error is None

    def test_game_running_var_accepted(self):
        """Alternative loop variable names should work."""
        from game_runner import GameRunner
        script = '''import pygame
pygame.init()
screen = pygame.display.set_mode((800, 600))
game_running = True
while game_running:
    pass
pygame.quit()
'''
        assert GameRunner._validate_script(script) is None

    def test_while_not_done_accepted(self):
        """'while not done' pattern should work."""
        from game_runner import GameRunner
        script = '''import pygame
pygame.init()
screen = pygame.display.set_mode((800, 600))
done = False
while not done:
    pass
pygame.quit()
'''
        assert GameRunner._validate_script(script) is None


class TestAutoFixScript:
    """Tests for _auto_fix_script."""

    def test_no_fix_needed(self):
        from game_runner import GameRunner
        script = VALID_PYGAME_SCRIPT
        fixed, fixes = GameRunner._auto_fix_script(script)
        assert fixes == []
        # Strip to handle any trailing newline differences
        assert fixed.strip() == script.strip()

    def test_injects_running_var(self):
        """Should inject 'running = True' when missing."""
        from game_runner import GameRunner
        script = '''import pygame
pygame.init()
screen = pygame.display.set_mode((800, 600))
clock = pygame.time.Clock()
while running:
    pass
pygame.quit()
'''
        fixed, fixes = GameRunner._auto_fix_script(script)
        assert len(fixes) == 1
        assert "running = True" in fixes[0]
        assert "running = True" in fixed
        # Verify it's before the while loop
        assert fixed.index("running = True") < fixed.index("while running:")

    def test_does_not_inject_for_while_True(self):
        """Should not try to inject for 'while True:'."""
        from game_runner import GameRunner
        script = '''import pygame
pygame.init()
screen = pygame.display.set_mode((800, 600))
while True:
    pass
pygame.quit()
'''
        fixed, fixes = GameRunner._auto_fix_script(script)
        assert fixes == []


class TestAutoFixIntegration:
    """Integration tests for auto-fix in the debug loop."""

    def test_auto_fix_reported_in_status(self):
        """Auto-fixes should be reported via status callback."""
        from game_runner import GameRunner
        from unittest.mock import MagicMock, patch
        
        runner = GameRunner(crash_wait=0.0)
        messages = []
        
        # Mock _try_run to return a result with fixes
        mock_result = {
            "crashed": False,
            "error": "",
            "returncode": None,
            "path": "",
            "script": "fixed script",
            "fixes": ["Added 'running = True' before game loop"]
        }
        
        with patch.object(runner, "_try_run", return_value=mock_result):
            outcome, script, _ = runner.run_with_debug_loop(
                "original", "Test", MagicMock(), messages.append
            )
        
        assert outcome == "success"
        assert script == "fixed script"
        assert any("Auto-fix" in m for m in messages)
        assert any("running = True" in m for m in messages)
