"""
tests/test_patcher.py — Tests for patcher.parse_patches(), apply_patches(),
and the patch-aware fix_game() integration in BackendClient.
"""

from __future__ import annotations

from unittest.mock import MagicMock, patch

import json
import pytest
from unittest.mock import MagicMock

from patcher import _normalise, apply_patches, has_patches, parse_patches


def _streaming_fix_response(body: str, status: int = 200) -> MagicMock:
    """Return a mock streaming requests.Response for fix_game()."""
    resp = MagicMock()
    resp.__enter__ = MagicMock(return_value=resp)
    resp.__exit__  = MagicMock(return_value=False)
    resp.status_code = status
    resp.text = body
    # Emit the whole body as a single SSE chunk, then DONE
    payload = {"choices": [{"delta": {"content": body}}]}
    sse_line = f"data: {json.dumps(payload)}".encode()
    resp.iter_lines = MagicMock(return_value=iter([sse_line, b"data: [DONE]"]))
    return resp


# --------------------------------------------------------------------------- #
# parse_patches
# --------------------------------------------------------------------------- #

class TestParsePatches:

    def test_single_block(self):
        text = (
            "<<<SEARCH>>>\n"
            "old line\n"
            "<<<REPLACE>>>\n"
            "new line\n"
            "<<<END>>>"
        )
        patches = parse_patches(text)
        assert len(patches) == 1
        assert patches[0] == ("old line\n", "new line\n")

    def test_multiple_blocks(self):
        text = (
            "<<<SEARCH>>>\nfoo\n<<<REPLACE>>>\nbar\n<<<END>>>\n"
            "<<<SEARCH>>>\nbaz\n<<<REPLACE>>>\nqux\n<<<END>>>"
        )
        patches = parse_patches(text)
        assert len(patches) == 2
        assert patches[0][0] == "foo\n"
        assert patches[1][0] == "baz\n"

    def test_multiline_search_body(self):
        text = (
            "<<<SEARCH>>>\n"
            "line one\n"
            "line two\n"
            "<<<REPLACE>>>\n"
            "line one fixed\n"
            "<<<END>>>"
        )
        patches = parse_patches(text)
        assert patches[0][0] == "line one\nline two\n"

    def test_no_blocks_returns_empty(self):
        assert parse_patches("import pygame\npygame.init()") == []

    def test_prose_around_block_is_ignored(self):
        text = (
            "Here is the fix:\n"
            "<<<SEARCH>>>\nbroken\n<<<REPLACE>>>\nfixed\n<<<END>>>\n"
            "That should do it."
        )
        patches = parse_patches(text)
        assert len(patches) == 1
        assert patches[0] == ("broken\n", "fixed\n")

    def test_has_patches_true(self):
        assert has_patches("<<<SEARCH>>>\nfoo\n<<<REPLACE>>>\nbar\n<<<END>>>")

    def test_has_patches_false(self):
        assert not has_patches("import pygame\n# full script here")


# --------------------------------------------------------------------------- #
# apply_patches
# --------------------------------------------------------------------------- #

SCRIPT = """\
import pygame

class Paddle:
    def __init__(self):
        self.speed = 5

    def move(self, dx):
        self.x += dx

pygame.init()
while running:
    pass
"""


class TestApplyPatches:

    def test_exact_single_patch(self):
        patches = [("        self.speed = 5\n", "        self.speed = 8\n")]
        result = apply_patches(SCRIPT, patches)
        assert result is not None
        assert "self.speed = 8" in result
        assert "self.speed = 5" not in result

    def test_multiple_patches_applied_in_order(self):
        patches = [
            ("        self.speed = 5\n", "        self.speed = 8\n"),
            ("        self.x += dx\n", "        self.x = max(0, self.x + dx)\n"),
        ]
        result = apply_patches(SCRIPT, patches)
        assert result is not None
        assert "self.speed = 8" in result
        assert "max(0" in result

    def test_returns_none_when_search_not_found(self):
        patches = [("this text does not exist\n", "replacement\n")]
        assert apply_patches(SCRIPT, patches) is None

    def test_first_patch_fails_returns_none(self):
        """If the first patch fails, the whole operation must abort."""
        patches = [
            ("nonexistent\n", "replacement\n"),
            ("import pygame\n", "import pygame  # ok\n"),
        ]
        assert apply_patches(SCRIPT, patches) is None

    def test_whitespace_normalised_fallback(self):
        """Model may emit trailing spaces in SEARCH; strip and retry."""
        # Add trailing space to the search text the model would emit
        search_with_trailing = "        self.speed = 5   \n"
        patches = [(search_with_trailing, "        self.speed = 8\n")]
        result = apply_patches(SCRIPT, patches)
        assert result is not None
        assert "self.speed = 8" in result

    def test_empty_patches_list_returns_original(self):
        result = apply_patches(SCRIPT, [])
        assert result == SCRIPT

    def test_replace_with_empty_string_deletes_lines(self):
        patches = [("pygame.init()\n", "")]
        result = apply_patches(SCRIPT, patches)
        assert result is not None
        assert "pygame.init()" not in result

    def test_patch_is_only_applied_once(self):
        """replace() with count=1 — duplicate search text only fixed once."""
        script = "x = 1\nx = 1\n"
        patches = [("x = 1\n", "x = 2\n")]
        result = apply_patches(script, patches)
        assert result is not None
        assert result.count("x = 2") == 1
        assert result.count("x = 1") == 1  # second occurrence untouched

    def test_normalise_strips_trailing_whitespace(self):
        assert _normalise("hello   \nworld  ") == "hello\nworld"


# --------------------------------------------------------------------------- #
# BackendClient.fix_game — patch path integration
# --------------------------------------------------------------------------- #

def _mock_fix_response(body: str, status: int = 200) -> MagicMock:
    resp = MagicMock()
    resp.status_code = status
    resp.json.return_value = {
        "choices": [{"message": {"content": body}}]
    }
    resp.text = body
    return resp


BROKEN_SCRIPT = """\
import pygame
pygame.init()
screen = pygame.display.set_mode((800, 600))
clock = pygame.time.Clock()
running = Ture   # typo — should be True
while running:
    for event in pygame.event.get():
        if event.type == pygame.QUIT:
            running = False
    pygame.display.flip()
    clock.tick(60)
pygame.quit()
"""

PATCH_RESPONSE = (
    "<<<SEARCH>>>\n"
    "running = Ture   # typo — should be True\n"
    "<<<REPLACE>>>\n"
    "running = True\n"
    "<<<END>>>"
)


class TestFixGamePatchIntegration:

    def _client(self):
        from backend_client import BackendClient
        from config import Config
        return BackendClient(config=Config())

    def test_patch_applied_when_blocks_present(self):
        with patch("requests.post", return_value=_streaming_fix_response(PATCH_RESPONSE)):
            result = self._client().fix_game(BROKEN_SCRIPT, "NameError: Ture", "Test")
        assert result is not None
        assert "running = True" in result
        assert "Ture" not in result

    def test_original_code_preserved_outside_patch(self):
        """Lines not mentioned in SEARCH/REPLACE must be unchanged."""
        with patch("requests.post", return_value=_streaming_fix_response(PATCH_RESPONSE)):
            result = self._client().fix_game(BROKEN_SCRIPT, "NameError: Ture", "Test")
        assert "pygame.init()" in result
        assert "pygame.display.flip()" in result

    def test_falls_back_to_full_rewrite_when_patch_fails(self):
        """If the SEARCH text doesn't match, the response is used as-is (full script)."""
        bad_patch = (
            "<<<SEARCH>>>\n"
            "THIS LINE DOES NOT EXIST IN THE SCRIPT\n"
            "<<<REPLACE>>>\n"
            "running = True\n"
            "<<<END>>>"
        )
        full_script = "import pygame\nrunning = True\npygame.quit()\n"
        # Model's response is a bad patch followed by nothing useful —
        # fallback strips code fence and returns the raw text
        with patch("requests.post", return_value=_streaming_fix_response(bad_patch)):
            result = self._client().fix_game(BROKEN_SCRIPT, "error", "Test")
        # Result is the raw patch text (not None), because fallback kicks in
        assert result is not None

    def test_falls_back_to_full_rewrite_when_no_blocks(self):
        """No SEARCH markers → treat whole response as a full script."""
        full_rewrite = "import pygame\nrunning = True\npygame.quit()\n"
        with patch("requests.post", return_value=_streaming_fix_response(full_rewrite)):
            result = self._client().fix_game(BROKEN_SCRIPT, "error", "Test")
        # _strip_code_fence may strip a trailing newline — check content not exact equality
        assert result is not None
        assert "import pygame" in result
        assert "running = True" in result
        assert "pygame.quit()" in result

    def test_returns_none_on_non_200(self):
        with patch("requests.post", return_value=_streaming_fix_response("", status=500)):
            result = self._client().fix_game(BROKEN_SCRIPT, "error", "Test")
        assert result is None

    def test_returns_none_on_request_exception(self):
        import requests as req
        with patch("requests.post", side_effect=req.exceptions.RequestException):
            result = self._client().fix_game(BROKEN_SCRIPT, "error", "Test")
        assert result is None

    def test_multiple_patch_blocks_all_applied(self):
        multi_patch = (
            "<<<SEARCH>>>\n"
            "running = Ture   # typo — should be True\n"
            "<<<REPLACE>>>\n"
            "running = True\n"
            "<<<END>>>\n"
            "<<<SEARCH>>>\n"
            "clock.tick(60)\n"
            "<<<REPLACE>>>\n"
            "clock.tick(30)\n"
            "<<<END>>>"
        )
        with patch("requests.post", return_value=_streaming_fix_response(multi_patch)):
            result = self._client().fix_game(BROKEN_SCRIPT, "error", "Test")
        assert result is not None
        assert "running = True" in result
        assert "clock.tick(30)" in result
        assert "clock.tick(60)" not in result

    def test_fix_system_prompt_mentions_search_replace(self):
        """The system prompt must explain the SEARCH/REPLACE format."""
        with patch("requests.post", return_value=_streaming_fix_response("x")) as mock_post:
            self._client().fix_game("script", "error", "Game")
        payload = mock_post.call_args[1]["json"]
        system_msg = next(m["content"] for m in payload["messages"] if m["role"] == "system")
        assert "SEARCH" in system_msg
        assert "REPLACE" in system_msg
