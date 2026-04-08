from __future__ import annotations

import json
from pathlib import Path

from dataset_manager import DatasetManager


def _valid_entry(prompt: str = "Create Pong") -> dict:
    return {
        "messages": [
            {"role": "system", "content": "sys"},
            {"role": "user", "content": prompt},
            {"role": "assistant", "content": "print('pong')"},
        ]
    }


def test_load_entries_reports_invalid_lines(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    manager = DatasetManager()
    dataset_path = Path(manager.dataset_path)
    dataset_path.write_text(
        json.dumps(_valid_entry()) + "\n" + "{not json}\n",
        encoding="utf-8",
    )

    result = manager.load_entries()

    assert len(result.entries) == 1
    assert len(result.errors) == 1
    assert "Line 2" in result.errors[0]


def test_prepare_training_data_returns_metadata_and_warnings(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    manager = DatasetManager()
    dataset_path = Path(manager.dataset_path)
    dataset_path.write_text(
        "\n".join(
            [
                json.dumps(_valid_entry("Create Pong")),
                json.dumps(_valid_entry("Create Breakout")),
                "{broken json}",
            ]
        )
        + "\n",
        encoding="utf-8",
    )

    run_dir = tmp_path / "training-run"
    result = manager.prepare_training_data(str(run_dir))

    assert result.success is True
    assert result.usable_entries == 2
    assert result.train_examples == 1
    assert result.validation_examples == 1
    assert result.metadata_path is not None
    assert (run_dir / "train.jsonl").exists()
    assert (run_dir / "valid.jsonl").exists()
    assert any("Skipped 1 invalid dataset line" in warning for warning in result.warnings)


def test_prepare_training_data_fails_with_too_few_valid_entries(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    manager = DatasetManager()
    Path(manager.dataset_path).write_text(json.dumps(_valid_entry()) + "\n", encoding="utf-8")

    result = manager.prepare_training_data(str(tmp_path / "run"))

    assert result.success is False
    assert result.usable_entries == 1
    assert any("at least 2 valid dataset entries" in err for err in result.errors)
