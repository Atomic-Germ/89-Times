import library as library_module
from library import GameLibrary


def _make_library(tmp_path, monkeypatch) -> GameLibrary:
    monkeypatch.setattr(
        library_module.Path,
        "home",
        classmethod(lambda cls: tmp_path),
    )
    return GameLibrary()


def test_load_game_resolves_name_case_insensitively(tmp_path, monkeypatch):
    lib = _make_library(tmp_path, monkeypatch)
    lib.save_game("BreakOut", "print('hi')\n")

    assert lib.resolve_name("breakout") == "BreakOut"
    assert lib.load_game("breakout") == "print('hi')\n"


def test_delete_game_resolves_name_case_insensitively(tmp_path, monkeypatch):
    lib = _make_library(tmp_path, monkeypatch)
    lib.save_game("SpaceInvaders", "print('zap')\n")

    assert lib.delete_game("spaceinvaders") is True
    assert lib.load_game("SpaceInvaders") is None
