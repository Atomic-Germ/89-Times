import json
import re
import requests
from typing import Callable, Optional
from config import Config, load_config
from patcher import apply_patches, has_patches, parse_patches


# --------------------------------------------------------------------------- #
# Stage detector
# --------------------------------------------------------------------------- #

# Patterns are checked top-to-bottom on each complete line; first match wins.
# Returns a short uppercase label, or None if the line doesn't signal a stage.

def detect_stage(line: str) -> Optional[str]:
    """
    Infer the current generation stage from a single line of streamed code.

    Returns a short uppercase label suitable for the status bar, or None when
    the line doesn't signal anything worth displaying.
    """
    s = line.strip()
    if not s or s.startswith("#") or s.startswith("```"):
        return None

    # ── Imports ───────────────────────────────────────────────────────
    if re.match(r'^(import|from)\s+\w', s):
        return "INITIALIZING"

    # ── pygame.init() ─────────────────────────────────────────────────
    if "pygame.init()" in s:
        return "STARTING PYGAME"

    # ── Display setup ─────────────────────────────────────────────────
    if "display.set_mode" in s or "display.set_caption" in s:
        return "SETTING UP DISPLAY"

    # ── Class definitions ─────────────────────────────────────────────
    m = re.match(r'^class\s+(\w+)', s)
    if m:
        return f"WRITING CLASS {m.group(1).upper()}"

    # ── Function / method definitions (skip dunders) ──────────────────
    m = re.match(r'^def\s+(\w+)', s)
    if m:
        name = m.group(1)
        if not (name.startswith("__") and name.endswith("__")):
            return f"WRITING {name.upper()}"

    # ── Main game loop ────────────────────────────────────────────────
    if re.match(r'^while\s+(running|True|game_running|not\s+done)\s*:', s):
        return "WRITING GAME LOOP"

    # ── Event handling ────────────────────────────────────────────────
    if "event.get()" in s:
        return "WRITING INPUT HANDLER"

    # ── Rendering ─────────────────────────────────────────────────────
    if "display.flip()" in s or "display.update()" in s:
        return "RENDERING"

    # ── Cleanup ───────────────────────────────────────────────────────
    if "pygame.quit()" in s:
        return "FINALIZING"

    return None



# --------------------------------------------------------------------------- #
# Fix-phase stage detector
# --------------------------------------------------------------------------- #

class FixStageDetector:
    """
    Stateful stage detector for streaming fix responses.

    Tracks whether the model is reasoning, locating code to replace,
    writing the replacement, or producing a full-script rewrite — and
    emits a short status label only when the stage changes.

    Stage labels
    ------------
    THINKING          Model is in a reasoning / chain-of-thought block.
    ANALYZING CODE    Reasoning block just closed; model is deciding the fix.
    LOCATING CODE     Inside a <<<SEARCH>>> block.
    WRITING FIX       Inside a <<<REPLACE>>> block.
    PATCH COMPLETE    <<<END>>> marker seen; patch block closed.
    WRITING REWRITE   Model chose a full-script rewrite (code fence or raw code).
    Plus any label from detect_stage() during full-rewrite code lines.
    """

    def __init__(self) -> None:
        self._in_think   = False
        self._in_search  = False
        self._in_replace = False
        self._last_stage: Optional[str] = None

    def feed_reasoning(self, chunk: str) -> Optional[str]:
        """
        Called with a *reasoning_content* delta (Qwen3, DeepSeek-R1, etc.).
        Any non-empty chunk means the model is actively thinking.
        """
        if chunk.strip():
            return self._emit("THINKING")
        return None

    def feed_line(self, line: str) -> Optional[str]:
        """Called with each complete newline-terminated line from the content stream."""
        s = line.strip()

        # ── Inline <think> tags (some models embed reasoning in content) ──────────────
        if "<think>" in s or "<thinking>" in s:
            self._in_think = True
            return self._emit("THINKING")
        if "</think>" in s or "</thinking>" in s:
            self._in_think = False
            return self._emit("ANALYZING CODE")
        if self._in_think:
            return None   # suppress updates while inside a think block

        # ── SEARCH / REPLACE / END markers ─────────────────────────────────
        if "<<<SEARCH>>>" in s:
            self._in_search  = True
            self._in_replace = False
            return self._emit("LOCATING CODE")
        if "<<<REPLACE>>>" in s:
            self._in_search  = False
            self._in_replace = True
            return self._emit("WRITING FIX")
        if "<<<END>>>" in s:
            self._in_replace = False
            return self._emit("PATCH COMPLETE")

        # Inside a patch block: suppress code-level stage updates
        if self._in_search or self._in_replace:
            return None

        # ── Full-rewrite path ───────────────────────────────────────────
        if s.startswith("```"):
            return self._emit("WRITING REWRITE")

        # Delegate to the generation-phase detector for recognisable code lines
        code_stage = detect_stage(line)
        if code_stage:
            return self._emit(code_stage)

        return None

    # ------------------------------------------------------------------ #

    def _emit(self, stage: str) -> Optional[str]:
        if stage != self._last_stage:
            self._last_stage = stage
            return stage
        return None


class BackendClient:
    """
    Client for the local OpenAI-compatible LLM server (llama.cpp, mlx-lm, etc.).
    Uses the /v1/chat/completions endpoint with a messages array.
    Configuration is read from ~/.retrotv/config.toml via load_config().

    When Ollama is enabled in config, generation and fix requests can be
    routed to the Ollama backend instead.  The routing rules are:

    - ``fix_backend = "ollama"`` → fix_game() uses OllamaClient.
    - A *model* argument prefixed with ``ollama:`` (e.g. ``"ollama:qwen3:8b"``)
      routes that specific call to Ollama regardless of fix_backend.
    - ``fallback_model = "ollama:<model>"`` routes the fallback fix to Ollama.
    """

    SYSTEM_PROMPT = (
        "You are an expert Python game developer specializing in creating reliable, fun retro-style Pygame games. "
        "Your task is to generate complete, self-contained Pygame scripts that run without errors and provide engaging gameplay. "
        "Follow these strict requirements:\n\n"
        "CODE STRUCTURE (use this exact skeleton):\n"
        "```python\n"
        "import pygame\n"
        "import random\n"
        "import sys\n"
        "\n"
        "pygame.init()\n"
        "\n"
        "# Screen dimensions\n"
        "WIDTH, HEIGHT = 800, 600\n"
        "screen = pygame.display.set_mode((WIDTH, HEIGHT))\n"
        "pygame.display.set_caption('Game Name')\n"
        "clock = pygame.time.Clock()\n"
        "\n"
        "# Colors\n"
        "BLACK = (0, 0, 0)\n"
        "WHITE = (255, 255, 255)\n"
        "# ... define other colors\n"
        "\n"
        "# Game variables\n"
        "running = True\n"
        "# ... define game state variables\n"
        "\n"
        "# Game objects (classes or variables)\n"
        "# class Player: ...\n"
        "# class Enemy: ...\n"
        "\n"
        "# Main game loop\n"
        "while running:\n"
        "    clock.tick(60)\n"
        "    \n"
        "    # Event handling\n"
        "    for event in pygame.event.get():\n"
        "        if event.type == pygame.QUIT:\n"
        "            running = False\n"
        "    \n"
        "    # Update game state\n"
        "    # ...\n"
        "    \n"
        "    # Draw everything\n"
        "    screen.fill(BLACK)\n"
        "    # ...\n"
        "    pygame.display.flip()\n"
        "\n"
        "pygame.quit()\n"
        "sys.exit()\n"
        "```\n\n"
        "ERROR PREVENTION:\n"
        "- All variables must be defined before use\n"
        "- Use proper collision detection (rect.colliderect() or manual checks)\n"
        "- Handle pygame.QUIT event to allow closing the window\n"
        "- Keep objects within screen bounds\n"
        "- Use clock.tick(FPS) for consistent timing\n"
        "- Initialize all sprite attributes in __init__\n"
        "- Avoid infinite loops or recursion\n"
        "- Test boundary conditions (screen edges, zero lives, etc.)\n\n"
        "GAMEPLAY REQUIREMENTS:\n"
        "- Clear objective and win/lose conditions\n"
        "- Responsive controls\n"
        "- Visual feedback for actions\n"
        "- Appropriate difficulty scaling\n"
        "- Fun, replayable mechanics\n\n"
        "OUTPUT FORMAT:\n"
        "Output ONLY the complete Python script. No markdown, no explanations, no code fences. "
        "The script must be runnable as-is."
    )

    def __init__(self, config: Config | None = None):
        self.config = config if config is not None else load_config()
        self._ollama_client = None  # lazy-initialised

    # ---------------------------------------------------------------------- #
    # Ollama routing helpers
    # ---------------------------------------------------------------------- #

    def _get_ollama_client(self):
        """Return (and cache) an OllamaClient instance."""
        if self._ollama_client is None:
            from ollama_client import OllamaClient
            self._ollama_client = OllamaClient(self.config.ollama)
        return self._ollama_client

    def _should_use_ollama(self, role: str = "generate") -> bool:
        """
        Decide whether the given *role* should be handled by Ollama.

        Roles: "generate", "improve", "fix".
        Currently only ``fix_backend = "ollama"`` activates Ollama for fixes.
        """
        if not self.config.ollama.enabled:
            return False
        if role == "fix" and self.config.fix_backend == "ollama":
            return True
        return False

    @staticmethod
    def _is_ollama_model(model: str | None) -> tuple[bool, str]:
        """
        Check if *model* is an Ollama-prefixed identifier.

        Returns (True, "qwen3:8b") for "ollama:qwen3:8b",
        or (False, original) otherwise.
        """
        if model and model.startswith("ollama:"):
            return True, model[len("ollama:"):]
        return False, model or ""

    def is_ollama_running(self) -> bool:
        """Check if the Ollama server is reachable."""
        if not self.config.ollama.enabled:
            return False
        return self._get_ollama_client().is_server_running()

    def generate_game(self, game_name: str, difficulty: str | None = None, description: str | None = None) -> str | None:
        """
        Send a chat-completions request to generate a Pygame script.

        Args:
            game_name:   The name of the game to generate (e.g. "BreakOut").
            difficulty:  Optional difficulty hint — "easy", "medium", or "hard".
            description: Optional free-text direction, up to 120 chars
                         (e.g. "with boss fights", "top-down perspective").

        Returns:
            The generated script as a string, or None on error.
        """
        user_content = (
            f"Create a {game_name} game in Pygame. "
            "No external assets. No markdown. Output the full Python script only."
        )
        if difficulty:
            user_content += (
                f" Difficulty level: {difficulty}. "
                "Adjust game speed, number of enemies, lives, etc. accordingly."
            )
        if description:
            user_content += f" Additional direction: {description[:120]}"

        try:
            payload = {
                "model": self.config.model,
                "messages": [
                    {"role": "system", "content": self.SYSTEM_PROMPT},
                    {"role": "user",   "content": user_content},
                ],
                "temperature": self.config.temperature,
                "max_tokens":  self.config.max_tokens,
            }

            response = requests.post(
                f"{self.config.backend_url}/v1/chat/completions",
                json=payload,
                timeout=self.config.timeout,
            )

            if response.status_code == 200:
                data = response.json()
                raw = data["choices"][0]["message"]["content"]
                return self._strip_code_fence(raw)
            else:
                print(f"Error from backend: {response.status_code} - {response.text}")
                return None

        except requests.exceptions.RequestException as e:
            print(f"Request failed: {e}")
            return None

    @staticmethod
    def build_improve_user_prompt(
        game_name: str,
        original_script: str,
        description: str | None = None,
    ) -> str:
        """Build the user prompt for improving an existing saved game."""
        prompt = (
            f"Improve the existing {game_name} Pygame game below. "
            "Keep the same core game identity, but make it more fun, polished, replayable, and robust. "
            "You may improve visuals, feedback, scorekeeping, difficulty scaling, game feel, structure, and restart flow. "
            "Use only pygame and Python's standard library. No external assets. "
            "Output the full improved Python script only."
        )
        if description:
            prompt += f" Additional direction: {description[:120]}"
        prompt += f"\n\nOriginal script:\n```python\n{original_script}\n```"
        return prompt

    def generate_game_streaming(
        self,
        game_name: str,
        difficulty: Optional[str] = None,
        description: Optional[str] = None,
        on_status: Optional[Callable[[str], None]] = None,
    ) -> Optional[str]:
        """
        Stream a game-generation request, firing *on_status* as each new stage
        is detected in the arriving tokens.

        Parameters
        ----------
        game_name:   Name of the game to generate.
        difficulty:  Optional difficulty hint.
        description: Optional free-text direction (capped at 120 chars).
        on_status:   Called with a short uppercase label each time the
                     detected stage changes.  Never called for duplicate
                     consecutive stages or unrecognised lines.

        Returns
        -------
        The complete generated script, or None on error.
        """
        user_content = (
            f"Create a {game_name} game in Pygame. "
            "No external assets. No markdown. Output the full Python script only."
        )
        if difficulty:
            user_content += (
                f" Difficulty level: {difficulty}. "
                "Adjust game speed, number of enemies, lives, etc. accordingly."
            )
        if description:
            user_content += f" Additional direction: {description[:120]}"

        payload = {
            "model": self.config.model,
            "messages": [
                {"role": "system", "content": self.SYSTEM_PROMPT},
                {"role": "user",   "content": user_content},
            ],
            "temperature": self.config.temperature,
            "max_tokens":  self.config.max_tokens,
            "stream":      True,
        }

        try:
            with requests.post(
                f"{self.config.backend_url}/v1/chat/completions",
                json=payload,
                timeout=self.config.timeout,
                stream=True,
            ) as response:
                if response.status_code != 200:
                    print(f"Streaming error: {response.status_code}")
                    return None

                full_content = ""
                line_buf = ""          # accumulates chars between newlines
                last_stage: Optional[str] = None

                for raw in response.iter_lines():
                    if not raw:
                        continue
                    text = raw.decode("utf-8") if isinstance(raw, bytes) else raw
                    if not text.startswith("data: "):
                        continue
                    data_str = text[6:].strip()
                    if data_str == "[DONE]":
                        break
                    try:
                        chunk = json.loads(data_str)
                        delta = chunk["choices"][0]["delta"].get("content", "")
                    except (json.JSONDecodeError, KeyError, IndexError):
                        continue

                    if not delta:
                        continue

                    full_content += delta
                    line_buf     += delta

                    # Flush complete lines and run stage detection on each
                    while "\n" in line_buf:
                        complete, line_buf = line_buf.split("\n", 1)
                        stage = detect_stage(complete)
                        if stage and stage != last_stage:
                            last_stage = stage
                            if on_status:
                                on_status(stage)

                return self._strip_code_fence(full_content) if full_content else None

        except requests.exceptions.RequestException as e:
            print(f"Streaming request failed: {e}")
            return None

    def improve_game_streaming(
        self,
        game_name: str,
        original_script: str,
        description: Optional[str] = None,
        on_status: Optional[Callable[[str], None]] = None,
    ) -> Optional[str]:
        """Stream an improvement pass for an existing saved game."""
        user_content = self.build_improve_user_prompt(
            game_name,
            original_script,
            description=description,
        )
        payload = {
            "model": self.config.model,
            "messages": [
                {"role": "system", "content": self.SYSTEM_PROMPT},
                {"role": "user",   "content": user_content},
            ],
            "temperature": self.config.temperature,
            "max_tokens":  self.config.max_tokens,
            "stream":      True,
        }

        try:
            with requests.post(
                f"{self.config.backend_url}/v1/chat/completions",
                json=payload,
                timeout=self.config.timeout,
                stream=True,
            ) as response:
                if response.status_code != 200:
                    print(f"Improve streaming error: {response.status_code}")
                    return None

                full_content = ""
                line_buf = ""
                last_stage: Optional[str] = None

                for raw in response.iter_lines():
                    if not raw:
                        continue
                    text = raw.decode("utf-8") if isinstance(raw, bytes) else raw
                    if not text.startswith("data: "):
                        continue
                    data_str = text[6:].strip()
                    if data_str == "[DONE]":
                        break
                    try:
                        chunk = json.loads(data_str)
                        delta = chunk["choices"][0]["delta"].get("content", "")
                    except (json.JSONDecodeError, KeyError, IndexError):
                        continue

                    if not delta:
                        continue

                    full_content += delta
                    line_buf += delta

                    while "\n" in line_buf:
                        complete, line_buf = line_buf.split("\n", 1)
                        stage = detect_stage(complete)
                        if stage and stage != last_stage:
                            last_stage = stage
                            if on_status:
                                on_status(stage)

                return self._strip_code_fence(full_content) if full_content else None

        except requests.exceptions.RequestException as e:
            print(f"Improve streaming request failed: {e}")
            return None

    @staticmethod
    def _strip_code_fence(text: str) -> str:
        """
        Remove markdown code fences and any surrounding prose (e.g. model
        chain-of-thought or explanations) from the LLM response.

        Keeps only the content between the first opening fence (```[lang])
        and the next closing fence (```).
        """
        open_fence = re.search(r'^```[a-zA-Z]*\s*$', text, re.MULTILINE)
        if open_fence:
            text = text[open_fence.end():]
        close_fence = re.search(r'^```\s*$', text, re.MULTILINE)
        if close_fence:
            text = text[:close_fence.start()]
        return text.strip()

    # System prompt that instructs the model to use SEARCH/REPLACE blocks.
    # Includes a clear fallback instruction so the model can choose a full
    # rewrite when the fix is too large to express surgically.
    _FIX_SYSTEM = (
        "You are a Python debugging expert specializing in Pygame games.\n\n"
        "Common Pygame errors and fixes:\n"
        "- NameError: Check if variables are defined before use\n"
        "- AttributeError: Ensure objects have required attributes (rect, image, etc.)\n"
        "- TypeError: Check function arguments match expected types\n"
        "- IndexError: Avoid accessing list elements that don't exist\n"
        "- pygame.error: Usually display or image issues\n\n"
        "Fix strategy:\n"
        "1. Identify the exact error from the traceback\n"
        "2. Look at the failing line and surrounding context\n"
        "3. Fix the immediate issue (undefined variable, wrong attribute, etc.)\n"
        "4. Ensure the fix doesn't break other parts of the game\n\n"
        "Express fixes as SEARCH/REPLACE blocks:\n\n"
        "    <<<SEARCH>>>\n"
        "    exact lines from the original script (copy indentation faithfully)\n"
        "    <<<REPLACE>>>\n"
        "    corrected replacement lines\n"
        "    <<<END>>>\n\n"
        "Rules:\n"
        "  - Use one block per distinct fix location.\n"
        "  - The SEARCH text must match the original exactly.\n"
        "  - Keep each block as small as possible.\n"
        "  - Use multiple blocks when fixes are in different parts of the file.\n"
        "  - If the fix requires changing more than ~30% of the script, output the complete corrected Python script instead.\n"
        "  - Output ONLY the blocks (or the full script) — no prose, no explanation, no markdown fences."
    )

    @staticmethod
    def _extract_error_context(script: str, error: str) -> str:
        """
        Return the lines around the crashing line, annotated with an arrow.

        Parses the first "line N" reference in the traceback and returns a
        ±4-line window so the model can see exactly which code is problematic
        without reading the whole script.
        """
        import re as _re
        m = _re.search(r'line (\d+)', error)
        if not m:
            return ""
        line_num = int(m.group(1))
        lines = script.splitlines()
        if line_num < 1 or line_num > len(lines):
            return ""
        start = max(0, line_num - 5)
        end   = min(len(lines), line_num + 4)
        parts = []
        for i, line in enumerate(lines[start:end], start=start + 1):
            arrow = ">>>" if i == line_num else "   "
            parts.append(f"{arrow} {i:4d}: {line}")
        return "\n".join(parts)

    def fix_game(
        self,
        script: str,
        error: str,
        game_name: str,
        *,
        model: str | None = None,
        prior_errors: list[str] | None = None,
        on_status: Optional[Callable[[str], None]] = None,
    ) -> str | None:
        """
        Ask the LLM to fix a crashed Pygame script (streaming).

        The response is streamed so *on_status* is called with live labels.
        SEARCH/REPLACE blocks are applied if they match; otherwise the full
        response is used as a complete-script rewrite.

        The model is first prompted for surgical SEARCH/REPLACE blocks.  If the
        response contains valid blocks that apply cleanly, only the patched
        lines change.  If blocks are absent or fail to apply (search text not
        found), the full response is used as a complete-script rewrite — giving
        the same behaviour as the original single-shot approach.

        Parameters
        ----------
        script:        The Python source that crashed.
        error:         Captured stderr / traceback text.
        game_name:     Used in the prompt for context.
        model:         Model override (e.g. the fallback model ID).
        prior_errors:  Errors from previous failed fix attempts, oldest first.
                       Included in the prompt so the model avoids repeating
                       the same wrong change.

        Returns
        -------
        Fixed Python script string, or None on error.
        """
        # ── Ollama routing ───────────────────────────────────────────────────
        is_ollama, ollama_model = self._is_ollama_model(model)
        if is_ollama:
            return self._get_ollama_client().fix_game(
                script, error, game_name,
                model=ollama_model or None,
                prior_errors=prior_errors,
                on_status=on_status,
            )
        if self._should_use_ollama("fix"):
            return self._get_ollama_client().fix_game(
                script, error, game_name,
                model=model,
                prior_errors=prior_errors,
                on_status=on_status,
            )

        # ── Local backend ────────────────────────────────────────────────────
        effective_model = model or self.config.model

        # ── Build user message ──────────────────────────────────────────────────
        parts: list[str] = []
        parts.append(f"The Pygame game '{game_name}' crashed:\n\n{error}")

        context = self._extract_error_context(script, error)
        if context:
            parts.append(f"\nLines around the crash (>>> marks the failing line):\n{context}")

        if prior_errors:
            n = len(prior_errors)
            summary = (
                f"\nNote: {n} previous fix attempt(s) were applied but the game "
                "still crashed with the same error.  The prior approach did not "
                "work — try a different fix strategy (e.g. rename the variable, "
                "add a missing initialisation, or restructure the logic)."
            )
            # Include the key error line from each prior attempt so the model
            # can see the repeating pattern.
            for i, pe in enumerate(prior_errors, 1):
                key = next((l.strip() for l in reversed(pe.splitlines()) if l.strip()), pe.strip())
                summary += f"\n  Prior attempt {i}: {key}"
            parts.append(summary)

        parts.append(f"\nFull script:\n\n```python\n{script}\n```")
        user_content = "\n".join(parts)
        try:
            payload = {
                "model":       effective_model,
                "messages": [
                    {"role": "system", "content": self._FIX_SYSTEM},
                    {"role": "user",   "content": user_content},
                ],
                "temperature": self.config.temperature,
                "max_tokens":  self.config.max_tokens,
                "stream":      True,
            }

            with requests.post(
                f"{self.config.backend_url}/v1/chat/completions",
                json=payload,
                timeout=self.config.timeout,
                stream=True,
            ) as response:
                if response.status_code != 200:
                    print(f"Fix request error: {response.status_code} - {response.text}")
                    return None

                full_content = ""
                line_buf     = ""
                detector     = FixStageDetector()

                for raw_line in response.iter_lines():
                    if not raw_line:
                        continue
                    decoded = raw_line.decode("utf-8") if isinstance(raw_line, bytes) else raw_line
                    if not decoded.startswith("data: "):
                        continue
                    data_str = decoded[6:].strip()
                    if data_str == "[DONE]":
                        break
                    try:
                        chunk = json.loads(data_str)
                        delta = chunk["choices"][0]["delta"]
                    except (json.JSONDecodeError, KeyError, IndexError):
                        continue

                    # reasoning_content (Qwen3, DeepSeek-R1, etc.)
                    reasoning = delta.get("reasoning_content", "")
                    if reasoning and on_status:
                        stage = detector.feed_reasoning(reasoning)
                        if stage:
                            on_status(stage)

                    content_delta = delta.get("content", "")
                    if not content_delta:
                        continue

                    full_content += content_delta
                    line_buf     += content_delta

                    while "\n" in line_buf:
                        complete, line_buf = line_buf.split("\n", 1)
                        if on_status:
                            stage = detector.feed_line(complete)
                            if stage:
                                on_status(stage)

                if not full_content:
                    return None

                # ── Try surgical patch first ────────────────────────────────────────────
                if has_patches(full_content):
                    patches = parse_patches(full_content)
                    patched = apply_patches(script, patches)
                    if patched is not None:
                        return patched
                    print(
                        f"[fix_game] {len(patches)} patch block(s) found but "
                        "failed to apply; falling back to full-script rewrite."
                    )

                # ── Fall back: full-script rewrite ──────────────────────────────────────────────
                return self._strip_code_fence(full_content)

        except requests.exceptions.RequestException as e:
            print(f"Fix request failed: {e}")
            return None

    def is_server_running(self) -> bool:
        """Check if the LLM server is reachable via GET /v1/models."""
        try:
            response = requests.get(
                f"{self.config.backend_url}/v1/models", timeout=5
            )
            return response.status_code == 200
        except requests.exceptions.RequestException:
            return False
