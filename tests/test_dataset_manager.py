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


class FakeTokenizer:
    def apply_chat_template(self, messages, tokenize=False):
        return " ".join(msg["content"] for msg in messages)

    def encode(self, text):
        return list(range(len(text.split())))

    def decode(self, token_ids, skip_special_tokens=False):
        return " ".join(f"tok{i}" for i in token_ids)


def test_prepare_training_data_chunks_overlong_examples(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setattr(
        "transformers.AutoTokenizer.from_pretrained",
        lambda *args, **kwargs: FakeTokenizer(),
    )

    manager = DatasetManager()
    long_script = " ".join(f"line{i}" for i in range(30))
    short_script = "print pong"
    dataset_entries = [
        {
            "messages": [
                {"role": "system", "content": "sys"},
                {"role": "user", "content": "Create LongGame"},
                {"role": "assistant", "content": long_script},
            ]
        },
        {
            "messages": [
                {"role": "system", "content": "sys"},
                {"role": "user", "content": "Create Pong"},
                {"role": "assistant", "content": short_script},
            ]
        },
    ]
    Path(manager.dataset_path).write_text(
        "".join(json.dumps(entry) + "\n" for entry in dataset_entries),
        encoding="utf-8",
    )

    run_dir = tmp_path / "chunked-run"
    result = manager.prepare_training_data(
        str(run_dir),
        target_model="fake/model",
        max_seq_length=8,
        chunk_overlap=2,
    )

    assert result.success is True
    assert result.dataset_format == "text"
    assert result.overlong_examples >= 1
    assert result.chunked_examples >= 1
    assert result.token_length_report_path is not None
    assert Path(result.token_length_report_path).exists()

    train_lines = [json.loads(line) for line in (run_dir / "train.jsonl").read_text().splitlines() if line.strip()]
    valid_lines = [json.loads(line) for line in (run_dir / "valid.jsonl").read_text().splitlines() if line.strip()]
    assert train_lines and valid_lines
    assert all("text" in row for row in train_lines + valid_lines)


def test_analyze_dataset_reports_projected_chunk_count(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setattr(
        "transformers.AutoTokenizer.from_pretrained",
        lambda *args, **kwargs: FakeTokenizer(),
    )

    manager = DatasetManager()
    dataset_entries = [
        {
            "messages": [
                {"role": "system", "content": "sys"},
                {"role": "user", "content": "Create LongGame"},
                {"role": "assistant", "content": " ".join(f"line{i}" for i in range(30))},
            ]
        },
        {
            "messages": [
                {"role": "system", "content": "sys"},
                {"role": "user", "content": "Create Pong"},
                {"role": "assistant", "content": "print pong"},
            ]
        },
    ]
    Path(manager.dataset_path).write_text(
        "".join(json.dumps(entry) + "\n" for entry in dataset_entries),
        encoding="utf-8",
    )
    report_path = tmp_path / "analysis.json"

    result = manager.analyze_dataset(
        target_model="fake/model",
        max_seq_length=8,
        chunk_overlap=2,
        report_path=str(report_path),
    )

    assert result.success is True
    assert result.usable_entries == 2
    assert result.overlong_examples >= 1
    assert result.projected_examples > result.usable_entries
    assert result.max_tokens_seen is not None
    assert result.report_path == str(report_path)
    assert report_path.exists()
