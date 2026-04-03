import re
import requests
from config import Config, load_config


class BackendClient:
    """
    Client for the local OpenAI-compatible LLM server (llama.cpp, mlx-lm, etc.).
    Uses the /v1/chat/completions endpoint with a messages array.
    Configuration is read from ~/.retrotv/config.toml via load_config().
    """

    SYSTEM_PROMPT = (
        "You are a game designer with expertise in retro 80s-style games. "
        "Generate a complete, self-contained Pygame game using only built-in Pygame "
        "modules and no external assets. The game must be fun, playable, and obey "
        "game theory principles (e.g., balance, player agency, clear objectives). "
        "Output only the Python script — no explanation, no markdown fences."
    )

    def __init__(self, config: Config | None = None):
        self.config = config if config is not None else load_config()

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

    def fix_game(
        self,
        script: str,
        error: str,
        game_name: str,
        *,
        model: str | None = None,
    ) -> str | None:
        """
        Ask the LLM to fix a crashed Pygame script.

        Parameters
        ----------
        script:     The Python source that crashed.
        error:      Captured stderr / traceback text.
        game_name:  Used in the prompt for context.
        model:      Model override — pass the fallback model ID here.

        Returns
        -------
        Fixed Python script string, or None on error.
        """
        effective_model = model or self.config.model
        user_content = (
            f"The following Pygame game called '{game_name}' crashed with this error:\n\n"
            f"{error}\n\n"
            f"Here is the full code:\n\n```python\n{script}\n```\n\n"
            "Return the complete fixed Python script. "
            "Output only the Python code — no explanation, no markdown fences."
        )
        try:
            payload = {
                "model": effective_model,
                "messages": [
                    {
                        "role": "system",
                        "content": (
                            "You are a Python debugging expert specialising in Pygame games. "
                            "When given a broken Pygame script and its error output, you return "
                            "a corrected, complete, self-contained Python script. "
                            "Output ONLY the fixed Python code — no explanation, no markdown."
                        ),
                    },
                    {"role": "user", "content": user_content},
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
                raw = response.json()["choices"][0]["message"]["content"]
                return self._strip_code_fence(raw)
            else:
                print(f"Fix request error: {response.status_code} - {response.text}")
                return None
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
