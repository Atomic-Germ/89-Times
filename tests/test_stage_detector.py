"""
tests/test_stage_detector.py — Unit tests for detect_stage() and
generate_game_streaming() in backend_client.py.
"""

from __future__ import annotations

import json
from unittest.mock import MagicMock, patch

import pytest

from backend_client import BackendClient, detect_stage


# --------------------------------------------------------------------------- #
# detect_stage — pure function tests
# --------------------------------------------------------------------------- #

class TestDetectStage:

    # ── lines that produce a label ──────────────────────────────────────────

    def test_import_statement(self):
        assert detect_stage("import pygame") == "INITIALIZING"

    def test_from_import_statement(self):
        assert detect_stage("from sys import exit") == "INITIALIZING"

    def test_indented_import_is_still_initializing(self):
        # e.g. inside a try/except block
        assert detect_stage("    import pygame") == "INITIALIZING"

    def test_pygame_init(self):
        assert detect_stage("pygame.init()") == "STARTING PYGAME"

    def test_display_set_mode(self):
        assert detect_stage("screen = pygame.display.set_mode((800, 600))") == "SETTING UP DISPLAY"

    def test_display_set_caption(self):
        assert detect_stage('pygame.display.set_caption("My Game")') == "SETTING UP DISPLAY"

    def test_class_definition_uppercases_name(self):
        assert detect_stage("class Paddle:") == "WRITING CLASS PADDLE"

    def test_class_definition_with_base(self):
        assert detect_stage("class Ball(pygame.sprite.Sprite):") == "WRITING CLASS BALL"

    def test_class_definition_indented(self):
        assert detect_stage("    class InnerClass:") == "WRITING CLASS INNERCLASS"

    def test_function_definition(self):
        assert detect_stage("def draw_score(screen, score):") == "WRITING DRAW_SCORE"

    def test_method_definition_indented(self):
        assert detect_stage("    def move(self, dx):") == "WRITING MOVE"

    def test_game_loop_running(self):
        assert detect_stage("while running:") == "WRITING GAME LOOP"

    def test_game_loop_true(self):
        assert detect_stage("while True:") == "WRITING GAME LOOP"

    def test_game_loop_game_running(self):
        assert detect_stage("while game_running:") == "WRITING GAME LOOP"

    def test_event_get(self):
        assert detect_stage("    for event in pygame.event.get():") == "WRITING INPUT HANDLER"

    def test_display_flip(self):
        assert detect_stage("    pygame.display.flip()") == "RENDERING"

    def test_display_update(self):
        assert detect_stage("pygame.display.update()") == "RENDERING"

    def test_pygame_quit(self):
        assert detect_stage("pygame.quit()") == "FINALIZING"

    # ── lines that produce None ─────────────────────────────────────────────

    def test_blank_line_returns_none(self):
        assert detect_stage("") is None

    def test_whitespace_only_returns_none(self):
        assert detect_stage("    ") is None

    def test_comment_returns_none(self):
        assert detect_stage("# This is a comment") is None

    def test_indented_comment_returns_none(self):
        assert detect_stage("    # set up screen") is None

    def test_code_fence_returns_none(self):
        assert detect_stage("```python") is None
        assert detect_stage("```") is None

    def test_plain_assignment_returns_none(self):
        assert detect_stage("WIDTH = 800") is None

    def test_unknown_call_returns_none(self):
        assert detect_stage("clock.tick(60)") is None

    # ── dunder methods are suppressed ───────────────────────────────────────

    def test_dunder_init_suppressed(self):
        assert detect_stage("    def __init__(self):") is None

    def test_dunder_str_suppressed(self):
        assert detect_stage("def __str__(self):") is None

    def test_dunder_repr_suppressed(self):
        assert detect_stage("    def __repr__(self):") is None

    # ── stage labels are unique strings ─────────────────────────────────────

    def test_class_name_included_in_label(self):
        label = detect_stage("class Brick:")
        assert label is not None
        assert "BRICK" in label

    def test_function_name_included_in_label(self):
        label = detect_stage("def reset_game():")
        assert label is not None
        assert "RESET_GAME" in label


# --------------------------------------------------------------------------- #
# generate_game_streaming — integration with mock SSE stream
# --------------------------------------------------------------------------- #

def _sse(content: str) -> bytes:
    """Encode a single SSE data line carrying *content* as a chat delta."""
    payload = {"choices": [{"delta": {"content": content}}]}
    return f"data: {json.dumps(payload)}".encode()


def _make_streaming_response(lines: list[bytes]) -> MagicMock:
    """Return a mock requests.Response usable as a context manager."""
    resp = MagicMock()
    resp.__enter__ = MagicMock(return_value=resp)
    resp.__exit__ = MagicMock(return_value=False)
    resp.status_code = 200
    resp.iter_lines = MagicMock(return_value=iter(lines))
    return resp


class TestGenerateGameStreaming:

    def _client(self) -> BackendClient:
        from config import Config
        return BackendClient(config=Config(backend_url="http://localhost:8080"))

    def test_returns_assembled_script(self):
        lines = [
            _sse("import pygame\n"),
            _sse("pygame.init()\n"),
            b"data: [DONE]",
        ]
        with patch("requests.post", return_value=_make_streaming_response(lines)):
            result = self._client().generate_game_streaming("Pong")
        assert result is not None
        assert "import pygame" in result
        assert "pygame.init()" in result

    def test_on_status_called_for_recognised_stages(self):
        lines = [
            _sse("import pygame\n"),
            _sse("class Paddle:\n"),
            _sse("    def move(self):\n"),
            _sse("while running:\n"),
            b"data: [DONE]",
        ]
        statuses: list[str] = []
        with patch("requests.post", return_value=_make_streaming_response(lines)):
            self._client().generate_game_streaming("Breakout", on_status=statuses.append)

        assert "INITIALIZING"       in statuses
        assert "WRITING CLASS PADDLE" in statuses
        assert "WRITING MOVE"        in statuses
        assert "WRITING GAME LOOP"   in statuses

    def test_on_status_not_called_for_unrecognised_lines(self):
        lines = [
            _sse("WIDTH = 800\n"),
            _sse("HEIGHT = 600\n"),
            b"data: [DONE]",
        ]
        statuses: list[str] = []
        with patch("requests.post", return_value=_make_streaming_response(lines)):
            self._client().generate_game_streaming("Pong", on_status=statuses.append)
        assert statuses == []

    def test_duplicate_stages_not_repeated(self):
        """Consecutive identical stages must fire on_status only once."""
        lines = [
            _sse("import pygame\n"),
            _sse("import sys\n"),       # same stage — should be suppressed
            _sse("import random\n"),    # still same stage
            b"data: [DONE]",
        ]
        statuses: list[str] = []
        with patch("requests.post", return_value=_make_streaming_response(lines)):
            self._client().generate_game_streaming("Snake", on_status=statuses.append)
        assert statuses.count("INITIALIZING") == 1

    def test_returns_none_on_non_200(self):
        resp = _make_streaming_response([])
        resp.status_code = 500
        with patch("requests.post", return_value=resp):
            result = self._client().generate_game_streaming("Pong")
        assert result is None

    def test_returns_none_on_request_exception(self):
        import requests as req
        with patch("requests.post", side_effect=req.exceptions.RequestException):
            result = self._client().generate_game_streaming("Pong")
        assert result is None

    def test_stream_true_in_payload(self):
        """The streaming flag must be set in the request payload."""
        lines = [b"data: [DONE]"]
        with patch("requests.post", return_value=_make_streaming_response(lines)) as mock_post:
            self._client().generate_game_streaming("Pong")
        payload = mock_post.call_args[1]["json"]
        assert payload.get("stream") is True

    def test_delta_chunks_reassembled_across_lines(self):
        """A newline may arrive split across two delta chunks."""
        lines = [
            _sse("import pyga"),   # partial token — no newline yet
            _sse("me\n"),          # newline arrives here
            _sse("pygame.init()\n"),
            b"data: [DONE]",
        ]
        statuses: list[str] = []
        with patch("requests.post", return_value=_make_streaming_response(lines)):
            result = self._client().generate_game_streaming("Pong", on_status=statuses.append)
        assert result is not None
        assert "import pygame" in result
        assert "INITIALIZING" in statuses

    def test_improve_game_streaming_returns_assembled_script(self):
        lines = [
            _sse("import pygame\n"),
            _sse("pygame.init()\n"),
            b"data: [DONE]",
        ]
        with patch("requests.post", return_value=_make_streaming_response(lines)):
            result = self._client().improve_game_streaming("Pong", "print('old')")
        assert result is not None
        assert "import pygame" in result
        assert "pygame.init()" in result

    def test_improve_game_streaming_includes_original_script_in_prompt(self):
        lines = [b"data: [DONE]"]
        original_script = "import pygame\nprint('old version')\n"
        with patch("requests.post", return_value=_make_streaming_response(lines)) as mock_post:
            self._client().improve_game_streaming("Pong", original_script)
        payload = mock_post.call_args[1]["json"]
        user_msg = next(m["content"] for m in payload["messages"] if m["role"] == "user")
        assert "Improve the existing Pong Pygame game" in user_msg
        assert "print('old version')" in user_msg

    def test_improve_game_streaming_includes_extra_direction(self):
        lines = [b"data: [DONE]"]
        with patch("requests.post", return_value=_make_streaming_response(lines)) as mock_post:
            self._client().improve_game_streaming(
                "Pong",
                "print('old version')",
                description="add particles and smarter AI",
            )
        payload = mock_post.call_args[1]["json"]
        user_msg = next(m["content"] for m in payload["messages"] if m["role"] == "user")
        assert "Additional direction: add particles and smarter AI" in user_msg


# --------------------------------------------------------------------------- #
# FixStageDetector
# --------------------------------------------------------------------------- #

from backend_client import FixStageDetector


class TestFixStageDetector:

    def _det(self):
        return FixStageDetector()

    # ── reasoning_content ────────────────────────────────────────────────────

    def test_reasoning_content_emits_thinking(self):
        d = self._det()
        assert d.feed_reasoning("let me think") == "THINKING"

    def test_empty_reasoning_content_suppressed(self):
        d = self._det()
        assert d.feed_reasoning("") is None
        assert d.feed_reasoning("   ") is None

    def test_thinking_not_repeated(self):
        d = self._det()
        d.feed_reasoning("step 1")
        assert d.feed_reasoning("step 2") is None  # same stage

    # ── <think> tags in content ──────────────────────────────────────────────

    def test_think_open_tag_emits_thinking(self):
        d = self._det()
        assert d.feed_line("<think>") == "THINKING"

    def test_think_close_tag_emits_analyzing(self):
        d = self._det()
        d.feed_line("<think>")
        assert d.feed_line("</think>") == "ANALYZING CODE"

    def test_lines_inside_think_block_suppressed(self):
        d = self._det()
        d.feed_line("<think>")
        assert d.feed_line("import pygame") is None   # suppressed during think

    def test_code_visible_after_think_block_closes(self):
        d = self._det()
        d.feed_line("<think>")
        d.feed_line("some reasoning")
        d.feed_line("</think>")
        # After think, code lines should work normally
        assert d.feed_line("import pygame") == "INITIALIZING"

    # ── SEARCH / REPLACE / END markers ───────────────────────────────────────

    def test_search_marker_emits_locating(self):
        d = self._det()
        assert d.feed_line("<<<SEARCH>>>") == "LOCATING CODE"

    def test_replace_marker_emits_writing_fix(self):
        d = self._det()
        d.feed_line("<<<SEARCH>>>")
        assert d.feed_line("<<<REPLACE>>>") == "WRITING FIX"

    def test_end_marker_emits_patch_complete(self):
        d = self._det()
        d.feed_line("<<<SEARCH>>>")
        d.feed_line("<<<REPLACE>>>")
        assert d.feed_line("<<<END>>>") == "PATCH COMPLETE"

    def test_code_inside_search_block_suppressed(self):
        d = self._det()
        d.feed_line("<<<SEARCH>>>")
        assert d.feed_line("import pygame") is None

    def test_code_inside_replace_block_suppressed(self):
        d = self._det()
        d.feed_line("<<<SEARCH>>>")
        d.feed_line("<<<REPLACE>>>")
        assert d.feed_line("class Paddle:") is None

    def test_code_after_end_marker_detected(self):
        d = self._det()
        d.feed_line("<<<SEARCH>>>")
        d.feed_line("<<<REPLACE>>>")
        d.feed_line("<<<END>>>")
        # After patch complete, a second patch's SEARCH should be detected
        assert d.feed_line("<<<SEARCH>>>") == "LOCATING CODE"

    # ── Full-rewrite path ─────────────────────────────────────────────────────

    def test_code_fence_emits_writing_rewrite(self):
        d = self._det()
        assert d.feed_line("```python") == "WRITING REWRITE"
        # Closing fence is the same stage — deduplicated
        assert d.feed_line("```") is None

    def test_code_stage_detected_during_rewrite(self):
        d = self._det()
        # After code fence, individual code lines trigger detect_stage
        d.feed_line("```python")   # WRITING REWRITE
        assert d.feed_line("import pygame") == "INITIALIZING"

    # ── Deduplication ─────────────────────────────────────────────────────────

    def test_same_stage_not_repeated(self):
        d = self._det()
        assert d.feed_line("<<<SEARCH>>>") == "LOCATING CODE"
        # A second SEARCH block after END — same stage fires again
        d.feed_line("<<<REPLACE>>>")
        d.feed_line("<<<END>>>")
        assert d.feed_line("<<<SEARCH>>>") == "LOCATING CODE"  # new block → fires

    # ── fix_game on_status integration ───────────────────────────────────────

    def test_fix_game_calls_on_status_for_thinking(self):
        """on_status must fire when reasoning_content is present."""
        import json
        from unittest.mock import MagicMock, patch

        def _sse_reasoning(chunk):
            payload = {"choices": [{"delta": {"reasoning_content": chunk, "content": ""}}]}
            return f"data: {json.dumps(payload)}".encode()

        resp = MagicMock()
        resp.__enter__ = MagicMock(return_value=resp)
        resp.__exit__  = MagicMock(return_value=False)
        resp.status_code = 200
        resp.iter_lines  = MagicMock(return_value=iter([
            _sse_reasoning("let me think about this"),
            b"data: [DONE]",
        ]))

        statuses = []
        with patch("requests.post", return_value=resp):
            BackendClient(config=__import__('config').Config()).fix_game(
                "import pygame", "error", "Test", on_status=statuses.append
            )
        assert "THINKING" in statuses

    def test_fix_game_calls_on_status_for_patch_markers(self):
        """on_status must fire for SEARCH/REPLACE/END markers."""
        import json
        from unittest.mock import MagicMock, patch

        def _sse(content):
            payload = {"choices": [{"delta": {"content": content}}]}
            return f"data: {json.dumps(payload)}".encode()

        resp = MagicMock()
        resp.__enter__ = MagicMock(return_value=resp)
        resp.__exit__  = MagicMock(return_value=False)
        resp.status_code = 200
        resp.iter_lines  = MagicMock(return_value=iter([
            _sse("<<<SEARCH>>>\nold line\n<<<REPLACE>>>\nnew line\n<<<END>>>\n"),
            b"data: [DONE]",
        ]))

        statuses = []
        with patch("requests.post", return_value=resp):
            BackendClient(config=__import__('config').Config()).fix_game(
                "old line", "error", "Test", on_status=statuses.append
            )
        assert "LOCATING CODE" in statuses
        assert "WRITING FIX"   in statuses
        assert "PATCH COMPLETE" in statuses
