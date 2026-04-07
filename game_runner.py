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

import json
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

    def _record_success(self, prompt: str, script: str) -> None:
        """
        Record a successful generation to a local Hugging Face-style JSONL dataset
        so the user can fine-tune future models on their own successful games.
        """
        dataset_dir = os.path.expanduser("~/.retrotv/datasets")
        os.makedirs(dataset_dir, exist_ok=True)
        dataset_path = os.path.join(dataset_dir, "user_successes.jsonl")
        
        # Standard ChatML format
        entry = {
            "messages": [
                {
                    "role": "system",
                    "content": "You are 89-Times, an expert retro game developer. You write clean, self-contained Pygame scripts. Generate only the python code, no markdown formatting."
                },
                {
                    "role": "user",
                    "content": prompt
                },
                {
                    "role": "assistant",
                    "content": script
                }
            ]
        }
        
        try:
            with open(dataset_path, "a", encoding="utf-8") as f:
                f.write(json.dumps(entry) + "\n")
        except Exception as e:
            print(f"Error saving to dataset: {e}", file=sys.stderr)

    def run_with_debug_loop(
        self,
        script: str,
        game_name: str,
        backend_client: "BackendClient",
        status_cb: Callable[[str], None],
        *,
        fallback_model: Optional[str] = None,
        on_fix_status: Optional[Callable[[str], None]] = None,
        original_prompt: Optional[str] = None,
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

            # Report any auto-fixes that were applied
            if result.get("fixes"):
                for fix in result["fixes"]:
                    status_cb(f"🔧 Auto-fix applied: {fix}")
                # Update current_script to the auto-fixed version
                current_script = result["script"]

            if not result["crashed"]:
                status_cb(f"✅ {game_name} is running!")
                # On success, if we know the original prompt, save it to our dataset
                if original_prompt:
                    self._record_success(original_prompt, result["script"])
                    status_cb(f"💾 Added successful game to local dataset: ~/.retrotv/datasets/user_successes.jsonl")
                return "success", result["script"], ""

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
        original_prompt: Optional[str] = None,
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
            if original_prompt:
                self._record_success(original_prompt, fixed)
                status_cb("💾 Added fallback success to local dataset: ~/.retrotv/datasets/user_successes.jsonl")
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
            script     (str)        The actual script that was run (may differ from
                                    input if auto-fixes were applied).
            fixes      (list[str])  List of auto-fixes applied (empty if none).
        """
        # Try auto-fixing common issues first
        fixed_script, fixes_applied = self._auto_fix_script(script)
        effective_script = fixed_script if fixes_applied else script
        
        path = self._write_temp(effective_script)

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
                "script":     effective_script,
                "fixes":      fixes_applied,
            }

        # Basic validation for required Pygame elements
        validation_error = self._validate_script(effective_script)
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
                "script":     effective_script,
                "fixes":      fixes_applied,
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
            return {
                "crashed": False, "error": "", "returncode": None, "path": path,
                "script": effective_script, "fixes": fixes_applied,
            }

        if returncode == 0:
            # Exited cleanly (e.g. a very short demo) — not a crash; delete now.
            try:
                os.unlink(path)
            except OSError:
                pass
            return {
                "crashed": False, "error": "", "returncode": 0, "path": path,
                "script": effective_script, "fixes": fixes_applied,
            }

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
            "script": effective_script,
            "fixes": fixes_applied,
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
        has_quit = any('pygame.quit()' in line for line in lines)
        
        # Find main loop and check loop variable is initialized
        loop_line_idx = None
        loop_var = None
        for i, line in enumerate(lines):
            stripped = line.strip()
            if stripped.startswith('while '):
                # Extract the loop variable (e.g., 'running', 'game_running', etc.)
                # Pattern: while <var>:  or  while not <var>:
                import re
                match = re.match(r'while\s+(?:not\s+)?(\w+)\s*:', stripped)
                if match:
                    loop_line_idx = i
                    loop_var = match.group(1)
                    # Ignore literal 'True' or '1'
                    if loop_var in ('True', 'False', '1', '0'):
                        loop_var = None
                    break
        
        has_loop = loop_line_idx is not None
        
        # Check if the loop variable is defined before the loop
        loop_var_defined = False
        if loop_var and loop_line_idx is not None:
            for i, line in enumerate(lines[:loop_line_idx]):
                # Look for assignment: running = True, running=True, etc.
                # Also handle: running: bool = True (type annotation)
                if re.search(rf'\b{loop_var}\s*(?::\s*\w+)?\s*=', line):
                    loop_var_defined = True
                    break
        
        if not has_init:
            return "Script missing pygame.init()"
        if not has_display:
            return "Script missing pygame.display.set_mode()"
        if not has_loop:
            return "Script missing main game loop (while running:)"
        if loop_var and not loop_var_defined:
            # We don't fail validation on this anymore, we just return None.
            # `_auto_fix_script` already injects the missing variable!
            pass
        
        # We also shouldn't fail validation just because it's missing `pygame.quit()`. 
        # Many small retro scripts just exit the `while` loop and let the process end.
        
        return None

    @staticmethod
    def _auto_fix_script(script: str) -> tuple[str, list[str]]:
        """
        Attempt to auto-fix common issues in the script.
        
        Returns:
            (fixed_script, list_of_fixes_applied)
        """
        fixes_applied: list[str] = []
        lines = script.splitlines()
        
        # Find the main loop and check if loop variable is defined
        import re
        loop_line_idx = None
        loop_var = None
        
        for i, line in enumerate(lines):
            stripped = line.strip()
            if stripped.startswith('while '):
                match = re.match(r'while\s+(?:not\s+)?(\w+)\s*:', stripped)
                if match and match.group(1) not in ('True', 'False', '1', '0'):
                    loop_line_idx = i
                    loop_var = match.group(1)
                    break
        
        if loop_var and loop_line_idx is not None:
            # Check if loop var is defined before the loop
            var_defined = False
            for i, line in enumerate(lines[:loop_line_idx]):
                if re.search(rf'\b{loop_var}\s*(?::\s*\w+)?\s*=', line):
                    var_defined = True
                    break
            
            if not var_defined:
                # Find the best place to insert the initialization
                # Look for a comment like "# Game variables" or insert before the loop
                insert_idx = loop_line_idx
                for i, line in enumerate(lines[:loop_line_idx]):
                    if '# game var' in line.lower() or '# main' in line.lower():
                        insert_idx = i + 1
                        break
                    # Insert after the last global variable assignment before the loop
                    # (after pygame setup but before classes/functions)
                    if 'clock' in line.lower() and '=' in line:
                        insert_idx = i + 1
                
                # Insert the initialization
                init_line = f"{loop_var} = True"
                # Add a blank line before if the previous line isn't blank
                if insert_idx > 0 and lines[insert_idx - 1].strip():
                    init_line = "\n" + init_line
                lines.insert(insert_idx, init_line)
                fixes_applied.append(f"Added '{loop_var} = True' before game loop")
        
        return "\n".join(lines), fixes_applied

    @staticmethod
    def _write_temp(script: str) -> str:
        """Write *script* to a named temp file; return its absolute path."""
        with tempfile.NamedTemporaryFile(
            suffix=".py", delete=False, mode="w", encoding="utf-8"
        ) as fh:
            fh.write(script)
            return fh.name
