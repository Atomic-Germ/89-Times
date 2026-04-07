"""
game_runner.py — Launch generated Pygame scripts with crash detection
and an LLM-powered debugging loop.

Flow
----
1.  Write the script to a temp .py file.
2.  Spawn it as a subprocess, capturing stderr.
3.  Wait `crash_wait` seconds (enough for pygame to initialise or die).
    - Process still running  → success, leave it open.
    - Exited with code != 0  → crash, read stderr.
    - Exited with code == 0  → clean finish, treat as success.
4.  On crash: call `backend_client.fix_game()` and retry the new script.
5.  After `max_retries` failures:
    - A `fallback_model` is configured → return "max_retries" so the
      caller can ask the user whether to use it.
    - No fallback model            → return "gave_up".

Outcomes returned by run_with_debug_loop()
-------------------------------------------
"success"     Game launched (or finished cleanly) without crashing.
"max_retries" Hit the retry cap AND a fallback model is available.
              The caller should ask the user: fallback or give up?
"gave_up"     Hit the retry cap with no fallback model configured.
"no_backend"  The LLM returned None during a fix attempt.
"""

from __future__ import annotations

import os
import py_compile
import subprocess
import sys
import tempfile
import threading
import time
from typing import TYPE_CHECKING, Callable, Optional

if TYPE_CHECKING:
    from backend_client import BackendClient

# --------------------------------------------------------------------------- #
# Defaults (overridable per-instance)
# --------------------------------------------------------------------------- #

DEFAULT_MAX_RETRIES: int = 3
DEFAULT_CRASH_WAIT: float = 4.0   # seconds to wait before declaring "still running"


# --------------------------------------------------------------------------- #
# GameRunner
# --------------------------------------------------------------------------- #

class GameRunner:
    """Launch a Pygame script, detect crashes, and retry with LLM debugging."""

    def __init__(
        self,
        max_retries: int = DEFAULT_MAX_RETRIES,
        crash_wait: float = DEFAULT_CRASH_WAIT,
    ) -> None:
        self.max_retries = max_retries
        self.crash_wait = crash_wait

    # ---------------------------------------------------------------------- #
    # Public API
    # ---------------------------------------------------------------------- #

    def run_with_debug_loop(
        self,
        script: str,
        game_name: str,
        backend_client: "BackendClient",
        status_cb: Callable[[str], None],
        *,
        fallback_model: Optional[str] = None,
        on_fix_status: Optional[Callable[[str], None]] = None,
    ) -> tuple[str, str, str]:
        """
        Launch *script*, retrying with LLM fixes on crash.

        Parameters
        ----------
        script:           Python source to run.
        game_name:        Human-readable name used in status messages and prompts.
        backend_client:   BackendClient instance for fix requests.
        status_cb:        Called with each status string — pipe these to the UI.
        fallback_model:   If set, offered to the user after max_retries failures.

        Returns
        -------
        (outcome, final_script, last_error)

        outcome is one of: "success", "max_retries", "gave_up", "no_backend".
        last_error is the stderr from the most recent crash (empty string on success).
        """
        current_script = script
        last_error = ""
        prior_errors: list[str] = []  # errors from all preceding attempts

        for attempt in range(1, self.max_retries + 1):
            attempt_label = "first run" if attempt == 1 else f"attempt {attempt}/{self.max_retries}"
            status_cb(f"🕹  Launching {game_name} ({attempt_label})…")

            result = self._try_run(current_script)

            if not result["crashed"]:
                status_cb(f"✅ {game_name} is running!")
                return "success", current_script, ""

            # ── Crashed ─────────────────────────────────────────────────── #
            last_error = result["error"]
            tail = "\n".join(
                f"   {line}" for line in last_error.splitlines()[-12:]
            )
            status_cb(
                f"💥 Crash detected on {attempt_label} "
                f"(exit code {result['returncode']}):\n{tail}"
            )

            if attempt < self.max_retries:
                status_cb("🔧 Sending crash report to LLM for a fix…")
                fixed = backend_client.fix_game(
                    current_script, last_error, game_name,
                    prior_errors=list(prior_errors) if prior_errors else None,
                    on_status=on_fix_status,
                )
                if fixed is None:
                    status_cb("❌ Backend returned no fix. Stopping.")
                    return "no_backend", current_script, last_error
                prior_errors.append(last_error)  # record before moving on
                current_script = fixed
                status_cb("📦 Fix received — relaunching…")

            else:
                # Reached max_retries
                if fallback_model:
                    status_cb(
                        f"⚠️  Still crashing after {self.max_retries} attempt(s).\n"
                        f"   Type  fallback  to retry once with a smarter model ({fallback_model}),\n"
                        "    or   give up   to stop."
                    )
                    return "max_retries", current_script, last_error
                else:
                    status_cb(
                        f"❌ Still crashing after {self.max_retries} attempt(s).\n"
                        "   No fallback model configured in ~/.retrotv/config.toml.\n"
                        "   Type a new command, or add  fallback_model = \"<id>\"  to config."
                    )
                    return "gave_up", current_script, last_error

        return "gave_up", current_script, last_error  # unreachable; satisfies type checker

    def run_with_fallback_model(
        self,
        script: str,
        last_error: str,
        game_name: str,
        backend_client: "BackendClient",
        status_cb: Callable[[str], None],
        fallback_model: str,
        on_fix_status: Optional[Callable[[str], None]] = None,
    ) -> tuple[str, str]:
        """
        One final fix attempt using *fallback_model*, then launch.

        Called when the user answers "fallback" at the max_retries prompt.
        """
        status_cb(f"🧠 Requesting fix from fallback model ({fallback_model})…")
        fixed = backend_client.fix_game(
            script, last_error, game_name, model=fallback_model,
            on_status=on_fix_status,
        )
        if fixed is None:
            status_cb("❌ Fallback model returned no fix. Giving up.")
            return "no_backend", script

        status_cb("📦 Fallback fix received — launching…")
        result = self._try_run(fixed)
        if not result["crashed"]:
            status_cb("✅ Game is running with fallback fix!")
            return "success", fixed

        tail = "\n".join(
            f"   {line}" for line in result["error"].splitlines()[-8:]
        )
        status_cb(f"❌ Fallback fix also crashed:\n{tail}\n   Giving up.")
        return "gave_up", fixed

    # ---------------------------------------------------------------------- #
    # Internal helpers
    # ---------------------------------------------------------------------- #

    def _try_run(self, script: str) -> dict:
        """
        Write *script* to a temp file, launch it, wait `crash_wait` seconds,
        and report the outcome.

        Returns a dict:
            crashed    (bool)       True only on a non-zero exit within crash_wait.
            error      (str)        Captured stderr (only meaningful when crashed).
            returncode (int|None)   Process exit code.
            path       (str)        Path of the temp .py file.
        """
        path = self._write_temp(script)

        # Quick syntax check before spawning the subprocess.
        # Catches SyntaxErrors introduced by bad model patches instantly —
        # no need to waste crash_wait seconds on a file that won't even parse.
        try:
            py_compile.compile(path, doraise=True)
        except py_compile.PyCompileError as exc:
            try:
                os.unlink(path)
            except OSError:
                pass
            return {
                "crashed":    True,
                "error":      f"SyntaxError (caught before launch):\n{exc}",
                "returncode": 1,
                "path":       path,
            }

        # Basic validation for required Pygame elements
        validation_error = self._validate_script(script)
        if validation_error:
            try:
                os.unlink(path)
            except OSError:
                pass
            return {
                "crashed":    True,
                "error":      f"ValidationError: {validation_error}",
                "returncode": 1,
                "path":       path,
            }

        proc = subprocess.Popen(
            [sys.executable, path],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )

        time.sleep(self.crash_wait)
        returncode = proc.poll()

        if returncode is None:
            # Still running — game launched successfully.
            # Schedule cleanup: wait for the process to exit, then delete the file.
            def _cleanup(p: subprocess.Popen, f: str) -> None:
                try:
                    p.wait()
                finally:
                    try:
                        os.unlink(f)
                    except OSError:
                        pass
            threading.Thread(target=_cleanup, args=(proc, path), daemon=True).start()
            return {"crashed": False, "error": "", "returncode": None, "path": path}

        if returncode == 0:
            # Exited cleanly (e.g. a very short demo) — not a crash; delete now.
            try:
                os.unlink(path)
            except OSError:
                pass
            return {"crashed": False, "error": "", "returncode": 0, "path": path}

        # Non-zero exit within crash_wait — definite crash; collect stderr then delete.
        _, stderr_bytes = proc.communicate()
        error_text = stderr_bytes.decode("utf-8", errors="replace").strip()
        try:
            os.unlink(path)
        except OSError:
            pass
        return {
            "crashed": True,
            "error": error_text,
            "returncode": returncode,
            "path": path,
        }

    @staticmethod
    def _validate_script(script: str) -> str | None:
        """
        Check script for basic Pygame requirements.
        
        Returns an error message if validation fails, None if okay.
        """
        lines = script.splitlines()
        
        # Check for required elements
        has_init = any('pygame.init()' in line for line in lines)
        has_display = any('pygame.display.set_mode' in line for line in lines)
        has_loop = any(line.strip().startswith('while ') and 'running' in line for line in lines)
        has_quit = any('pygame.quit()' in line for line in lines)
        
        if not has_init:
            return "Script missing pygame.init()"
        if not has_display:
            return "Script missing pygame.display.set_mode()"
        if not has_loop:
            return "Script missing main game loop (while running:)"
        if not has_quit:
            return "Script missing pygame.quit()"
        
        return None

    @staticmethod
    def _write_temp(script: str) -> str:
        """Write *script* to a named temp file; return its absolute path."""
        with tempfile.NamedTemporaryFile(
            suffix=".py", delete=False, mode="w", encoding="utf-8"
        ) as fh:
            fh.write(script)
            return fh.name
