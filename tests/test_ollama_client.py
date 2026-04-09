"""
tests/test_ollama_client.py

Tests for OllamaClient — all HTTP calls are mocked, no real network traffic.
"""

import json
import pytest
import requests
import requests.exceptions
from unittest.mock import patch, MagicMock, call

from config import OllamaConfig
from ollama_client import OllamaClient


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _make_client(**overrides) -> OllamaClient:
    """Return an OllamaClient backed by a deterministic config."""
    defaults = dict(
        enabled=True,
        url="http://localhost:11434",
        model="qwen3:8b",
        timeout=300,
        temperature=0.6,
        max_tokens=8192,
        think=False,
    )
    defaults.update(overrides)
    return OllamaClient(config=OllamaConfig(**defaults))


def _ndjson_stream(chunks: list[dict]) -> MagicMock:
    """
    Build a mock response whose iter_lines() yields NDJSON lines,
    matching Ollama's native streaming format.
    """
    lines = [json.dumps(c).encode("utf-8") for c in chunks]
    mock_resp = MagicMock()
    mock_resp.status_code = 200
    mock_resp.iter_lines.return_value = iter(lines)
    mock_resp.__enter__ = lambda s: s
    mock_resp.__exit__ = MagicMock(return_value=False)
    return mock_resp


def _chat_chunks(content: str, done: bool = True) -> list[dict]:
    """Build a simple sequence of NDJSON chat chunks for a given content string."""
    chunks = []
    for char in content:
        chunks.append({
            "model": "qwen3:8b",
            "message": {"role": "assistant", "content": char},
            "done": False,
        })
    if done:
        chunks.append({
            "model": "qwen3:8b",
            "message": {"role": "assistant", "content": ""},
            "done": True,
        })
    return chunks


# ---------------------------------------------------------------------------
# is_server_running
# ---------------------------------------------------------------------------

class TestIsServerRunning:

    def test_returns_true_on_200(self):
        mock_resp = MagicMock(status_code=200)
        with patch("requests.get", return_value=mock_resp):
            assert _make_client().is_server_running() is True

    def test_returns_false_on_connection_error(self):
        with patch("requests.get", side_effect=requests.exceptions.ConnectionError):
            assert _make_client().is_server_running() is False

    def test_returns_false_on_non_200(self):
        mock_resp = MagicMock(status_code=500)
        with patch("requests.get", return_value=mock_resp):
            assert _make_client().is_server_running() is False

    def test_uses_api_tags_endpoint(self):
        mock_resp = MagicMock(status_code=200)
        with patch("requests.get", return_value=mock_resp) as mock_get:
            _make_client().is_server_running()
        url = mock_get.call_args[0][0]
        assert "/api/tags" in url


# ---------------------------------------------------------------------------
# list_models
# ---------------------------------------------------------------------------

class TestListModels:

    def test_returns_model_list(self):
        models = [
            {"name": "qwen3:8b", "size": 4_000_000_000},
            {"name": "llama3:8b", "size": 5_000_000_000},
        ]
        mock_resp = MagicMock(status_code=200)
        mock_resp.json.return_value = {"models": models}
        with patch("requests.get", return_value=mock_resp):
            result = _make_client().list_models()
        assert result == models

    def test_returns_none_on_error(self):
        with patch("requests.get", side_effect=requests.exceptions.ConnectionError):
            assert _make_client().list_models() is None

    def test_returns_none_on_non_200(self):
        mock_resp = MagicMock(status_code=500)
        with patch("requests.get", return_value=mock_resp):
            assert _make_client().list_models() is None


# ---------------------------------------------------------------------------
# show_model
# ---------------------------------------------------------------------------

class TestShowModel:

    def test_returns_model_info(self):
        info = {"modelfile": "FROM qwen3:8b", "parameters": "temperature 0.6"}
        mock_resp = MagicMock(status_code=200)
        mock_resp.json.return_value = info
        with patch("requests.post", return_value=mock_resp):
            result = _make_client().show_model("qwen3:8b")
        assert result == info

    def test_returns_none_on_error(self):
        with patch("requests.post", side_effect=requests.exceptions.ConnectionError):
            assert _make_client().show_model("qwen3:8b") is None


# ---------------------------------------------------------------------------
# pull_model
# ---------------------------------------------------------------------------

class TestPullModel:

    def test_pull_success(self):
        chunks = [
            {"status": "pulling manifest"},
            {"status": "downloading", "total": 1000, "completed": 500},
            {"status": "downloading", "total": 1000, "completed": 1000},
            {"status": "success"},
        ]
        mock_resp = _ndjson_stream(chunks)
        with patch("requests.post", return_value=mock_resp):
            progress = []
            result = _make_client().pull_model("qwen3:8b", on_progress=progress.append)
        assert result is True
        assert any("50%" in p for p in progress)

    def test_pull_failure_on_error_chunk(self):
        chunks = [
            {"status": "pulling manifest"},
            {"error": "model not found"},
        ]
        mock_resp = _ndjson_stream(chunks)
        with patch("requests.post", return_value=mock_resp):
            result = _make_client().pull_model("nonexistent:latest")
        assert result is False

    def test_pull_failure_on_non_200(self):
        mock_resp = MagicMock()
        mock_resp.status_code = 404
        mock_resp.__enter__ = lambda s: s
        mock_resp.__exit__ = MagicMock(return_value=False)
        with patch("requests.post", return_value=mock_resp):
            result = _make_client().pull_model("bad-model")
        assert result is False


# ---------------------------------------------------------------------------
# _stream_chat (via generate_game_streaming)
# ---------------------------------------------------------------------------

class TestGenerateGameStreaming:

    def test_returns_generated_script(self):
        script = "import pygame\npygame.init()\n"
        chunks = _chat_chunks(script)
        mock_resp = _ndjson_stream(chunks)
        with patch("requests.post", return_value=mock_resp):
            result = _make_client().generate_game_streaming("Pong")
        assert result is not None
        assert "import pygame" in result
        assert "pygame.init()" in result

    def test_strips_code_fence(self):
        raw = "```python\nimport pygame\n```\n"
        chunks = _chat_chunks(raw)
        mock_resp = _ndjson_stream(chunks)
        with patch("requests.post", return_value=mock_resp):
            result = _make_client().generate_game_streaming("Pong")
        assert result is not None
        assert "```" not in result
        assert "import pygame" in result

    def test_returns_none_on_non_200(self):
        mock_resp = MagicMock()
        mock_resp.status_code = 500
        mock_resp.__enter__ = lambda s: s
        mock_resp.__exit__ = MagicMock(return_value=False)
        with patch("requests.post", return_value=mock_resp):
            result = _make_client().generate_game_streaming("Pong")
        assert result is None

    def test_returns_none_on_connection_error(self):
        with patch("requests.post", side_effect=requests.exceptions.ConnectionError):
            result = _make_client().generate_game_streaming("Pong")
        assert result is None

    def test_uses_api_chat_endpoint(self):
        chunks = _chat_chunks("import pygame\n")
        mock_resp = _ndjson_stream(chunks)
        with patch("requests.post", return_value=mock_resp) as mock_post:
            _make_client().generate_game_streaming("Pong")
        url = mock_post.call_args[0][0]
        assert "/api/chat" in url

    def test_sends_model_in_payload(self):
        chunks = _chat_chunks("import pygame\n")
        mock_resp = _ndjson_stream(chunks)
        with patch("requests.post", return_value=mock_resp) as mock_post:
            _make_client(model="codellama:13b").generate_game_streaming("Pong")
        payload = mock_post.call_args[1]["json"]
        assert payload["model"] == "codellama:13b"

    def test_includes_difficulty_in_prompt(self):
        chunks = _chat_chunks("import pygame\n")
        mock_resp = _ndjson_stream(chunks)
        with patch("requests.post", return_value=mock_resp) as mock_post:
            _make_client().generate_game_streaming("Pong", difficulty="hard")
        payload = mock_post.call_args[1]["json"]
        user_msg = next(m["content"] for m in payload["messages"] if m["role"] == "user")
        assert "hard" in user_msg.lower()

    def test_includes_description_in_prompt(self):
        chunks = _chat_chunks("import pygame\n")
        mock_resp = _ndjson_stream(chunks)
        with patch("requests.post", return_value=mock_resp) as mock_post:
            _make_client().generate_game_streaming("Pong", description="with power-ups")
        payload = mock_post.call_args[1]["json"]
        user_msg = next(m["content"] for m in payload["messages"] if m["role"] == "user")
        assert "with power-ups" in user_msg

    def test_calls_on_status(self):
        """Stage detector fires for recognisable code lines."""
        script = "import pygame\npygame.init()\nscreen = pygame.display.set_mode((800, 600))\n"
        chunks = _chat_chunks(script)
        mock_resp = _ndjson_stream(chunks)
        stages = []
        with patch("requests.post", return_value=mock_resp):
            _make_client().generate_game_streaming("Pong", on_status=stages.append)
        assert len(stages) > 0

    def test_think_flag_sent_when_enabled(self):
        chunks = _chat_chunks("import pygame\n")
        mock_resp = _ndjson_stream(chunks)
        with patch("requests.post", return_value=mock_resp) as mock_post:
            _make_client(think=True).generate_game_streaming("Pong")
        payload = mock_post.call_args[1]["json"]
        assert payload.get("think") is True

    def test_think_flag_absent_when_disabled(self):
        chunks = _chat_chunks("import pygame\n")
        mock_resp = _ndjson_stream(chunks)
        with patch("requests.post", return_value=mock_resp) as mock_post:
            _make_client(think=False).generate_game_streaming("Pong")
        payload = mock_post.call_args[1]["json"]
        assert "think" not in payload

    def test_handles_thinking_content(self):
        """When Ollama returns thinking tokens, they are processed without error."""
        chunks = [
            {"model": "qwen3:8b", "message": {"role": "assistant", "content": "", "thinking": "Let me think..."}, "done": False},
            {"model": "qwen3:8b", "message": {"role": "assistant", "content": "", "thinking": "about this game"}, "done": False},
            {"model": "qwen3:8b", "message": {"role": "assistant", "content": "import pygame\n"}, "done": False},
            {"model": "qwen3:8b", "message": {"role": "assistant", "content": ""}, "done": True},
        ]
        mock_resp = _ndjson_stream(chunks)
        with patch("requests.post", return_value=mock_resp):
            result = _make_client().generate_game_streaming("Pong")
        assert result is not None
        assert "import pygame" in result

    def test_handles_error_chunk_gracefully(self):
        """An error chunk from Ollama returns None."""
        chunks = [
            {"error": "model not found"},
        ]
        mock_resp = _ndjson_stream(chunks)
        with patch("requests.post", return_value=mock_resp):
            result = _make_client().generate_game_streaming("Pong")
        assert result is None


# ---------------------------------------------------------------------------
# improve_game_streaming
# ---------------------------------------------------------------------------

class TestImproveGameStreaming:

    def test_returns_improved_script(self):
        improved = "import pygame\npygame.init()\n# improved!\n"
        chunks = _chat_chunks(improved)
        mock_resp = _ndjson_stream(chunks)
        with patch("requests.post", return_value=mock_resp):
            result = _make_client().improve_game_streaming(
                "Pong", "import pygame\npygame.init()\n"
            )
        assert result is not None
        assert "improved" in result


# ---------------------------------------------------------------------------
# fix_game
# ---------------------------------------------------------------------------

class TestFixGame:

    def test_fix_with_full_rewrite(self):
        fixed = "```python\nimport pygame\npygame.init()\nprint('fixed')\n```\n"
        chunks = _chat_chunks(fixed)
        mock_resp = _ndjson_stream(chunks)
        with patch("requests.post", return_value=mock_resp):
            result = _make_client().fix_game(
                "import pygame\nprint(undefined_var)\n",
                "NameError: name 'undefined_var' is not defined",
                "TestGame",
            )
        assert result is not None
        assert "fixed" in result
        assert "```" not in result

    def test_fix_with_search_replace_patch(self):
        patch_response = (
            "<<<SEARCH>>>\n"
            "print(undefined_var)\n"
            "<<<REPLACE>>>\n"
            "print('hello')\n"
            "<<<END>>>\n"
        )
        chunks = _chat_chunks(patch_response)
        mock_resp = _ndjson_stream(chunks)
        with patch("requests.post", return_value=mock_resp):
            result = _make_client().fix_game(
                "import pygame\nprint(undefined_var)\n",
                "NameError: name 'undefined_var' is not defined",
                "TestGame",
            )
        assert result is not None
        assert "print('hello')" in result
        assert "undefined_var" not in result

    def test_fix_returns_none_on_error(self):
        with patch("requests.post", side_effect=requests.exceptions.ConnectionError):
            result = _make_client().fix_game(
                "import pygame\n", "SomeError", "TestGame",
            )
        assert result is None

    def test_fix_model_override(self):
        fixed = "import pygame\n"
        chunks = _chat_chunks(fixed)
        mock_resp = _ndjson_stream(chunks)
        with patch("requests.post", return_value=mock_resp) as mock_post:
            _make_client().fix_game(
                "import pygame\n", "Error", "TestGame", model="codellama:34b",
            )
        payload = mock_post.call_args[1]["json"]
        assert payload["model"] == "codellama:34b"

    def test_fix_includes_prior_errors(self):
        fixed = "import pygame\n"
        chunks = _chat_chunks(fixed)
        mock_resp = _ndjson_stream(chunks)
        with patch("requests.post", return_value=mock_resp) as mock_post:
            _make_client().fix_game(
                "import pygame\n", "Error line 5",
                "TestGame",
                prior_errors=["Previous error 1", "Previous error 2"],
            )
        payload = mock_post.call_args[1]["json"]
        user_msg = next(m["content"] for m in payload["messages"] if m["role"] == "user")
        assert "2 previous fix attempt" in user_msg


# ---------------------------------------------------------------------------
# BackendClient Ollama routing
# ---------------------------------------------------------------------------

class TestBackendClientOllamaRouting:

    def test_fix_game_routes_to_ollama_with_prefix(self):
        """model='ollama:qwen3:8b' should delegate to OllamaClient."""
        from config import Config, OllamaConfig
        from backend_client import BackendClient

        cfg = Config(
            ollama=OllamaConfig(enabled=True, model="qwen3:8b"),
        )
        client = BackendClient(config=cfg)

        fixed = "import pygame\n"
        chunks = _chat_chunks(fixed)
        mock_resp = _ndjson_stream(chunks)
        with patch("requests.post", return_value=mock_resp) as mock_post:
            result = client.fix_game(
                "import pygame\nbroken\n", "Error", "TestGame",
                model="ollama:qwen3:8b",
            )
        # Should have called /api/chat (Ollama), not /v1/chat/completions
        url = mock_post.call_args[0][0]
        assert "/api/chat" in url

    def test_fix_game_routes_to_ollama_via_fix_backend(self):
        """fix_backend='ollama' should delegate fix_game to OllamaClient."""
        from config import Config, OllamaConfig
        from backend_client import BackendClient

        cfg = Config(
            fix_backend="ollama",
            ollama=OllamaConfig(enabled=True, model="qwen3:8b"),
        )
        client = BackendClient(config=cfg)

        fixed = "import pygame\n"
        chunks = _chat_chunks(fixed)
        mock_resp = _ndjson_stream(chunks)
        with patch("requests.post", return_value=mock_resp) as mock_post:
            result = client.fix_game(
                "import pygame\nbroken\n", "Error", "TestGame",
            )
        url = mock_post.call_args[0][0]
        assert "/api/chat" in url

    def test_fix_game_stays_local_without_ollama(self):
        """Without Ollama config, fix_game uses the local backend."""
        from config import Config
        from backend_client import BackendClient

        cfg = Config(
            backend_url="http://localhost:8080",
            model="local-model",
            timeout=60,
        )
        client = BackendClient(config=cfg)

        # Mock the streaming response for local backend (SSE format)
        fixed_content = "import pygame\nprint('fixed')\n"
        sse_lines = []
        for char in fixed_content:
            chunk = {"choices": [{"delta": {"content": char}}]}
            sse_lines.append(f"data: {json.dumps(chunk)}".encode())
        sse_lines.append(b"data: [DONE]")

        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.iter_lines.return_value = iter(sse_lines)
        mock_resp.__enter__ = lambda s: s
        mock_resp.__exit__ = MagicMock(return_value=False)

        with patch("requests.post", return_value=mock_resp) as mock_post:
            result = client.fix_game(
                "import pygame\n", "Error", "TestGame",
            )
        url = mock_post.call_args[0][0]
        assert "/v1/chat/completions" in url

    def test_is_ollama_model_prefix(self):
        from backend_client import BackendClient
        assert BackendClient._is_ollama_model("ollama:qwen3:8b") == (True, "qwen3:8b")
        assert BackendClient._is_ollama_model("local-model") == (False, "local-model")
        assert BackendClient._is_ollama_model(None) == (False, "")

    def test_is_ollama_running_false_when_disabled(self):
        from config import Config, OllamaConfig
        from backend_client import BackendClient
        cfg = Config(ollama=OllamaConfig(enabled=False))
        client = BackendClient(config=cfg)
        assert client.is_ollama_running() is False


# ---------------------------------------------------------------------------
# Config integration
# ---------------------------------------------------------------------------

class TestOllamaConfig:

    def test_default_ollama_config(self):
        from config import Config
        cfg = Config()
        assert cfg.ollama.enabled is False
        assert cfg.ollama.url == "http://localhost:11434"
        assert cfg.ollama.model == "qwen3:8b"
        assert cfg.fix_backend == "local"

    def test_config_roundtrip(self, tmp_path, monkeypatch):
        """save_config → load_config preserves Ollama settings."""
        from config import Config, OllamaConfig, save_config, load_config

        config_path = tmp_path / ".retrotv" / "config.toml"
        config_path.parent.mkdir(parents=True)

        # Patch the config path
        monkeypatch.setattr("config._config_path", lambda: config_path)

        cfg = Config(
            fix_backend="ollama",
            ollama=OllamaConfig(
                enabled=True,
                url="http://10.0.0.5:11434",
                model="codellama:34b",
                timeout=900,
                temperature=0.3,
                max_tokens=16384,
                think=True,
            ),
        )
        save_config(cfg)
        loaded = load_config()

        assert loaded.fix_backend == "ollama"
        assert loaded.ollama.enabled is True
        assert loaded.ollama.url == "http://10.0.0.5:11434"
        assert loaded.ollama.model == "codellama:34b"
        assert loaded.ollama.timeout == 900
        assert loaded.ollama.temperature == 0.3
        assert loaded.ollama.max_tokens == 16384
        assert loaded.ollama.think is True
