"""
ollama_client.py — Client for the Ollama LLM server.

Uses Ollama's native API (/api/chat, /api/tags, /api/show, /api/pull)
for streaming chat completions and model management.

Ollama speaks NDJSON (newline-delimited JSON) for its streaming responses,
which differs from the SSE format used by OpenAI-compatible servers.  This
client handles both the generation and fix workflows, mirroring the same
interface as BackendClient so they can be used interchangeably.
"""

from __future__ import annotations

import json
import re
import requests
from typing import Callable, Optional

from config import OllamaConfig


# --------------------------------------------------------------------------- #
# OllamaClient
# --------------------------------------------------------------------------- #

class OllamaClient:
    """
    Client for an Ollama server's native API.

    Provides the same public methods as BackendClient (generate_game_streaming,
    improve_game_streaming, fix_game, is_server_running) plus Ollama-specific
    model management (list_models, show_model, pull_model).
    """

    def __init__(self, config: OllamaConfig) -> None:
        self.config = config

    # ---------------------------------------------------------------------- #
    # Server & model management
    # ---------------------------------------------------------------------- #

    def is_server_running(self) -> bool:
        """Check if the Ollama server is reachable via GET /api/tags."""
        try:
            resp = requests.get(f"{self.config.url}/api/tags", timeout=5)
            return resp.status_code == 200
        except requests.exceptions.RequestException:
            return False

    def list_models(self) -> list[dict] | None:
        """
        List all locally available models on the Ollama server.

        Returns a list of model dicts (each with at least 'name' and 'size'),
        or None on error.
        """
        try:
            resp = requests.get(f"{self.config.url}/api/tags", timeout=10)
            if resp.status_code == 200:
                data = resp.json()
                return data.get("models", [])
            return None
        except requests.exceptions.RequestException:
            return None

    def show_model(self, model_name: str) -> dict | None:
        """
        Get detailed information about a model.

        Returns the model info dict, or None on error.
        """
        try:
            resp = requests.post(
                f"{self.config.url}/api/show",
                json={"model": model_name},
                timeout=15,
            )
            if resp.status_code == 200:
                return resp.json()
            return None
        except requests.exceptions.RequestException:
            return None

    def pull_model(
        self,
        model_name: str,
        on_progress: Optional[Callable[[str], None]] = None,
    ) -> bool:
        """
        Pull (download) a model from the Ollama registry.

        Streams progress events and calls *on_progress* with a human-readable
        status string as the download proceeds.

        Returns True on success, False on error.
        """
        try:
            with requests.post(
                f"{self.config.url}/api/pull",
                json={"model": model_name, "stream": True},
                timeout=7200,  # model downloads can be very slow
                stream=True,
            ) as resp:
                if resp.status_code != 200:
                    return False
                for line in resp.iter_lines():
                    if not line:
                        continue
                    try:
                        chunk = json.loads(line)
                        status = chunk.get("status", "")
                        if on_progress and status:
                            total = chunk.get("total", 0)
                            completed = chunk.get("completed", 0)
                            if total > 0:
                                pct = int(completed / total * 100)
                                on_progress(f"{status} ({pct}%)")
                            else:
                                on_progress(status)
                        # Check for errors in the stream
                        if "error" in chunk:
                            if on_progress:
                                on_progress(f"ERROR: {chunk['error']}")
                            return False
                    except json.JSONDecodeError:
                        continue
                return True
        except requests.exceptions.RequestException as e:
            if on_progress:
                on_progress(f"ERROR: {e}")
            return False

    # ---------------------------------------------------------------------- #
    # Core streaming chat
    # ---------------------------------------------------------------------- #

    def _stream_chat(
        self,
        messages: list[dict],
        *,
        model: str | None = None,
        on_status: Optional[Callable[[str], None]] = None,
        fix_mode: bool = False,
    ) -> Optional[str]:
        """
        Core streaming chat method using Ollama's native /api/chat endpoint.

        Ollama streams NDJSON — one JSON object per line.  Each chunk has
        ``message.content`` (and optionally ``message.thinking`` when the
        ``think`` flag is set).

        Parameters
        ----------
        messages:   Chat messages array [{role, content}, ...].
        model:      Model override (defaults to config.model).
        on_status:  Callback for stage-detection labels.
        fix_mode:   If True, uses FixStageDetector; otherwise uses detect_stage.

        Returns the complete content string, or None on error.
        """
        # Lazy imports to avoid circular dependency with backend_client
        from backend_client import FixStageDetector, detect_stage

        effective_model = model or self.config.model

        payload: dict = {
            "model": effective_model,
            "messages": messages,
            "stream": True,
            "options": {
                "temperature": self.config.temperature,
                "num_predict": self.config.max_tokens,
            },
        }

        # Enable thinking separation on capable models
        if self.config.think:
            payload["think"] = True

        try:
            with requests.post(
                f"{self.config.url}/api/chat",
                json=payload,
                timeout=self.config.timeout,
                stream=True,
            ) as response:
                if response.status_code != 200:
                    print(f"Ollama streaming error: {response.status_code}")
                    return None

                full_content = ""
                line_buf = ""
                last_stage: Optional[str] = None
                detector = FixStageDetector() if fix_mode else None

                for raw_line in response.iter_lines():
                    if not raw_line:
                        continue

                    try:
                        chunk = json.loads(raw_line)
                    except json.JSONDecodeError:
                        continue

                    if chunk.get("done", False):
                        break

                    # Check for error responses
                    if "error" in chunk:
                        print(f"Ollama error: {chunk['error']}")
                        return None

                    msg = chunk.get("message", {})

                    # ── Thinking content (Ollama think=true) ────────────
                    thinking = msg.get("thinking", "")
                    if thinking and on_status and detector is not None:
                        stage = detector.feed_reasoning(thinking)
                        if stage:
                            on_status(stage)

                    # ── Regular content ──────────────────────────────────
                    content_delta = msg.get("content", "")
                    if not content_delta:
                        continue

                    full_content += content_delta
                    line_buf += content_delta

                    # Process complete lines for stage detection
                    while "\n" in line_buf:
                        complete, line_buf = line_buf.split("\n", 1)
                        if on_status:
                            if detector is not None:
                                stage = detector.feed_line(complete)
                            else:
                                stage = detect_stage(complete)
                                if stage == last_stage:
                                    stage = None
                                elif stage:
                                    last_stage = stage
                            if stage:
                                on_status(stage)

                return full_content if full_content else None

        except requests.exceptions.RequestException as e:
            print(f"Ollama request failed: {e}")
            return None

    # ---------------------------------------------------------------------- #
    # Generation
    # ---------------------------------------------------------------------- #

    def generate_game_streaming(
        self,
        game_name: str,
        difficulty: Optional[str] = None,
        description: Optional[str] = None,
        on_status: Optional[Callable[[str], None]] = None,
    ) -> Optional[str]:
        """
        Stream a game-generation request via Ollama.

        Mirrors BackendClient.generate_game_streaming().
        """
        from backend_client import BackendClient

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

        messages = [
            {"role": "system", "content": BackendClient.SYSTEM_PROMPT},
            {"role": "user", "content": user_content},
        ]

        result = self._stream_chat(messages, on_status=on_status)
        return self._strip_code_fence(result) if result else None

    def improve_game_streaming(
        self,
        game_name: str,
        original_script: str,
        description: Optional[str] = None,
        on_status: Optional[Callable[[str], None]] = None,
    ) -> Optional[str]:
        """
        Stream an improvement pass via Ollama.

        Mirrors BackendClient.improve_game_streaming().
        """
        from backend_client import BackendClient

        user_content = BackendClient.build_improve_user_prompt(
            game_name, original_script, description=description,
        )
        messages = [
            {"role": "system", "content": BackendClient.SYSTEM_PROMPT},
            {"role": "user", "content": user_content},
        ]

        result = self._stream_chat(messages, on_status=on_status)
        return self._strip_code_fence(result) if result else None

    # ---------------------------------------------------------------------- #
    # Fix (debugging loop)
    # ---------------------------------------------------------------------- #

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
        Ask the Ollama model to fix a crashed Pygame script (streaming).

        Mirrors BackendClient.fix_game() — tries SEARCH/REPLACE patches first,
        then falls back to a full-script rewrite.
        """
        from backend_client import BackendClient
        from patcher import apply_patches, has_patches, parse_patches

        # ── Build user message ──────────────────────────────────────
        parts: list[str] = []
        parts.append(f"The Pygame game '{game_name}' crashed:\n\n{error}")

        context = BackendClient._extract_error_context(script, error)
        if context:
            parts.append(
                f"\nLines around the crash (>>> marks the failing line):\n{context}"
            )

        if prior_errors:
            n = len(prior_errors)
            summary = (
                f"\nNote: {n} previous fix attempt(s) were applied but the game "
                "still crashed with the same error.  The prior approach did not "
                "work \u2014 try a different fix strategy (e.g. rename the variable, "
                "add a missing initialisation, or restructure the logic)."
            )
            for i, pe in enumerate(prior_errors, 1):
                key = next(
                    (l.strip() for l in reversed(pe.splitlines()) if l.strip()),
                    pe.strip(),
                )
                summary += f"\n  Prior attempt {i}: {key}"
            parts.append(summary)

        parts.append(f"\nFull script:\n\n```python\n{script}\n```")
        user_content = "\n".join(parts)

        messages = [
            {"role": "system", "content": BackendClient._FIX_SYSTEM},
            {"role": "user", "content": user_content},
        ]

        result = self._stream_chat(
            messages, model=model, on_status=on_status, fix_mode=True,
        )

        if not result:
            return None

        # ── Try surgical patch first ────────────────────────────────
        if has_patches(result):
            patches = parse_patches(result)
            patched = apply_patches(script, patches)
            if patched is not None:
                return patched
            print(
                f"[fix_game/ollama] {len(patches)} patch block(s) found but "
                "failed to apply; falling back to full-script rewrite."
            )

        # ── Fall back: full-script rewrite ──────────────────────────
        return self._strip_code_fence(result)

    # ---------------------------------------------------------------------- #
    # Helpers
    # ---------------------------------------------------------------------- #

    @staticmethod
    def _strip_code_fence(text: str) -> str:
        """Remove markdown code fences from the response."""
        open_fence = re.search(r'^```[a-zA-Z]*\s*$', text, re.MULTILINE)
        if open_fence:
            text = text[open_fence.end():]
        close_fence = re.search(r'^```\s*$', text, re.MULTILINE)
        if close_fence:
            text = text[:close_fence.start()]
        return text.strip()
