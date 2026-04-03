"""
tests/test_main_app.py

Smoke tests for the Textual Main app using the pilot / run_test() API.

Requires:
  - pytest-asyncio  (pip install pytest-asyncio)
  - textual >= 0.27 (run_test / pilot support)

The BackendClient.is_server_running() call in on_mount() is mocked so
these tests work without a running LLM server.
"""

import pytest
from unittest.mock import patch

try:
    from main import Main
    from ui import MainView
    _IMPORT_OK = True
except Exception as _import_err:
    _IMPORT_OK = False
    _import_err_msg = str(_import_err)

_skip_if_no_import = pytest.mark.skipif(
    not _IMPORT_OK,
    reason=f"Could not import app: {'' if _IMPORT_OK else _import_err_msg}",  # type: ignore[name-defined]
)

pytestmark = pytest.mark.asyncio


@_skip_if_no_import
async def test_app_title():
    """App title must be 'RETRO LIVINGROOM'."""
    with patch("backend_client.requests.get") as mock_get:
        mock_get.return_value.status_code = 200
        async with Main().run_test() as pilot:
            assert pilot.app.title == "RETRO LIVINGROOM"


@_skip_if_no_import
async def test_app_subtitle():
    """App subtitle must be 'NAME YOUR GAME'."""
    with patch("backend_client.requests.get") as mock_get:
        mock_get.return_value.status_code = 200
        async with Main().run_test() as pilot:
            assert pilot.app.sub_title == "NAME YOUR GAME"


@_skip_if_no_import
async def test_app_mounts_main_view():
    """The DOM must contain a MainView widget after the app mounts."""
    with patch("backend_client.requests.get") as mock_get:
        mock_get.return_value.status_code = 200
        async with Main().run_test() as pilot:
            main_views = pilot.app.query(MainView)
            assert len(main_views) > 0, "Expected at least one MainView in the DOM"
