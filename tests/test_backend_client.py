"""
tests/test_backend_client.py

Tests for BackendClient.generate_game() and BackendClient.is_server_running().
All HTTP calls are mocked — no real network traffic is made.
Tests are written against the INTENDED/FIXED behavior:
  - generate_game() uses POST /v1/chat/completions with a `messages` array
  - is_server_running() uses GET /v1/models
  - timeout passed to requests.post is at least 60 seconds
"""
import pytest
import requests
import requests.exceptions
from unittest.mock import patch, MagicMock

from config import Config
from backend_client import BackendClient


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _make_client(timeout: int = 120) -> BackendClient:
    """Return a BackendClient backed by a deterministic Config (no file I/O)."""
    cfg = Config(
        backend_url="http://localhost:8080",
        model="local-model",
        timeout=timeout,
        temperature=0.7,
        max_tokens=4096,
    )
    return BackendClient(config=cfg)


def _mock_response(status_code: int, json_data: dict | None = None, text: str = "") -> MagicMock:
    mock_resp = MagicMock()
    mock_resp.status_code = status_code
    mock_resp.text = text
    if json_data is not None:
        mock_resp.json.return_value = json_data
    return mock_resp


def _chat_response(content: str) -> dict:
    return {"choices": [{"message": {"content": content}}]}


# ---------------------------------------------------------------------------
# generate_game() — success cases
# ---------------------------------------------------------------------------

class TestGenerateGameSuccess:

    def test_generate_game_success(self):
        """A well-formed response returns the extracted code string."""
        raw = "```python\nimport pygame\n```"
        mock_resp = _mock_response(200, _chat_response(raw))
        with patch("requests.post", return_value=mock_resp) as mock_post:
            client = _make_client()
            result = client.generate_game("BreakOut")
        assert result == "import pygame"

    def test_generate_game_strips_code_fence(self):
        """Code fences (```python ... ```) are stripped from the returned value."""
        raw = "```python\nimport pygame\npygame.init()\n```"
        mock_resp = _mock_response(200, _chat_response(raw))
        with patch("requests.post", return_value=mock_resp):
            result = _make_client().generate_game("Pong")
        assert "```" not in result
        assert "import pygame" in result
        assert "pygame.init()" in result

    def test_generate_game_no_fence(self):
        """When no code fences are present the full content is returned as-is."""
        raw = "import pygame\npygame.init()"
        mock_resp = _mock_response(200, _chat_response(raw))
        with patch("requests.post", return_value=mock_resp):
            result = _make_client().generate_game("Tetris")
        assert result == raw.strip()

    def test_generate_game_non_200(self):
        """A non-200 status code causes generate_game() to return None."""
        mock_resp = _mock_response(500, text="Internal Server Error")
        with patch("requests.post", return_value=mock_resp):
            result = _make_client().generate_game("Snake")
        assert result is None

    def test_generate_game_request_exception(self):
        """A RequestException (e.g. connection refused) causes generate_game() to return None."""
        with patch("requests.post", side_effect=requests.exceptions.RequestException("connection refused")):
            result = _make_client().generate_game("SpaceInvaders")
        assert result is None


# ---------------------------------------------------------------------------
# generate_game() — request shape assertions
# ---------------------------------------------------------------------------

class TestGenerateGameRequestShape:

    def test_generate_game_uses_correct_endpoint(self):
        """requests.post must be called with a URL that contains /v1/chat/completions."""
        raw = "```python\npass\n```"
        mock_resp = _mock_response(200, _chat_response(raw))
        with patch("requests.post", return_value=mock_resp) as mock_post:
            _make_client().generate_game("Maze")
        call_url = mock_post.call_args[0][0]
        assert "/v1/chat/completions" in call_url

    def test_generate_game_sends_system_message(self):
        """The JSON payload must contain a `messages` list with a system-role entry."""
        raw = "```python\npass\n```"
        mock_resp = _mock_response(200, _chat_response(raw))
        with patch("requests.post", return_value=mock_resp) as mock_post:
            _make_client().generate_game("Asteroids")
        payload = mock_post.call_args[1]["json"]
        assert "messages" in payload
        roles = [m["role"] for m in payload["messages"]]
        assert "system" in roles

    def test_generate_game_timeout_is_large(self):
        """The timeout passed to requests.post must be at least 60 seconds."""
        raw = "```python\npass\n```"
        mock_resp = _mock_response(200, _chat_response(raw))
        with patch("requests.post", return_value=mock_resp) as mock_post:
            _make_client().generate_game("Galaga")
        timeout_value = mock_post.call_args[1]["timeout"]
        assert timeout_value >= 60, (
            f"Expected timeout >= 60, got {timeout_value}. "
            "LLM generation can take a long time — use a generous timeout."
        )


# ---------------------------------------------------------------------------
# is_server_running()
# ---------------------------------------------------------------------------

class TestIsServerRunning:

    def test_is_server_running_true(self):
        """A 200 response from the health/status endpoint returns True."""
        mock_resp = _mock_response(200)
        with patch("requests.get", return_value=mock_resp):
            assert _make_client().is_server_running() is True

    def test_is_server_running_false(self):
        """A RequestException (server offline) returns False."""
        with patch("requests.get", side_effect=requests.exceptions.RequestException("offline")):
            assert _make_client().is_server_running() is False

    def test_is_server_running_uses_v1_models(self):
        """is_server_running() should probe the /v1/models endpoint."""
        mock_resp = _mock_response(200)
        with patch("requests.get", return_value=mock_resp) as mock_get:
            _make_client().is_server_running()
        call_url = mock_get.call_args[0][0]
        assert "/v1/models" in call_url, (
            f"Expected URL to contain '/v1/models', got: {call_url}"
        )


class TestGenerateGameDescription:

    def test_description_included_in_prompt(self):
        """Description text must appear in the user message sent to the LLM."""
        mock_resp = _mock_response(200, _chat_response("import pygame"))
        with patch("requests.post", return_value=mock_resp) as mock_post:
            _make_client().generate_game("Breakout", description="with boss fights")
        payload = mock_post.call_args[1]["json"]
        user_msg = next(m["content"] for m in payload["messages"] if m["role"] == "user")
        assert "with boss fights" in user_msg

    def test_description_absent_when_none(self):
        """No extra text must appear when description is not provided."""
        mock_resp = _mock_response(200, _chat_response("import pygame"))
        with patch("requests.post", return_value=mock_resp) as mock_post:
            _make_client().generate_game("Pong")
        payload = mock_post.call_args[1]["json"]
        user_msg = next(m["content"] for m in payload["messages"] if m["role"] == "user")
        assert "Additional direction" not in user_msg

    def test_description_truncated_to_120_in_prompt(self):
        """Oversized descriptions are truncated before reaching the LLM."""
        long_desc = "z" * 200
        mock_resp = _mock_response(200, _chat_response("import pygame"))
        with patch("requests.post", return_value=mock_resp) as mock_post:
            _make_client().generate_game("Tetris", description=long_desc)
        payload = mock_post.call_args[1]["json"]
        user_msg = next(m["content"] for m in payload["messages"] if m["role"] == "user")
        # The prompt must not contain more than 120 z's
        assert "z" * 121 not in user_msg
        assert "z" * 120 in user_msg


class TestImproveGameDescription:

    def test_build_improve_prompt_includes_direction(self):
        prompt = BackendClient.build_improve_user_prompt(
            "Breakout",
            "print('old')",
            description="add combos and screen shake",
        )
        assert "Improve the existing Breakout Pygame game" in prompt
        assert "Additional direction: add combos and screen shake" in prompt
        assert "print('old')" in prompt

    def test_build_improve_prompt_omits_direction_when_none(self):
        prompt = BackendClient.build_improve_user_prompt("Pong", "print('old')")
        assert "Additional direction" not in prompt

    def test_build_improve_prompt_truncates_direction(self):
        long_desc = "q" * 200
        prompt = BackendClient.build_improve_user_prompt(
            "Tetris",
            "print('old')",
            description=long_desc,
        )
        assert "q" * 121 not in prompt
        assert "q" * 120 in prompt
