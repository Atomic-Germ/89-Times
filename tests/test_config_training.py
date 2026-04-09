from __future__ import annotations

from pathlib import Path

from config import Config, TrainingConfig, load_config, save_config


def test_load_config_reads_training_section(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    config_dir = tmp_path / ".retrotv"
    config_dir.mkdir(parents=True, exist_ok=True)
    (config_dir / "config.toml").write_text(
        "\n".join(
            [
                'backend_url = "http://localhost:8080"',
                'model = "base-model"',
                "timeout = 123",
                "",
                "[training]",
                'model = "train-model"',
                "num_layers = 8",
                "iters = 42",
                "max_seq_length = 1024",
                "chunk_overlap = 64",
                "grad_checkpoint = false",
                "pre_split_long_examples = false",
                "lora_rank = 16",
            ]
        ),
        encoding="utf-8",
    )

    cfg = load_config()

    assert cfg.model == "base-model"
    assert cfg.training.model == "train-model"
    assert cfg.training.num_layers == 8
    assert cfg.training.iters == 42
    assert cfg.training.max_seq_length == 1024
    assert cfg.training.chunk_overlap == 64
    assert cfg.training.grad_checkpoint is False
    assert cfg.training.pre_split_long_examples is False
    assert cfg.training.lora_rank == 16


def test_save_config_writes_training_section(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))

    save_config(
        Config(
            model="base-model",
            training=TrainingConfig(
                model="train-model",
                num_layers=8,
                iters=99,
                max_seq_length=1536,
                chunk_overlap=96,
            ),
        )
    )

    content = (tmp_path / ".retrotv" / "config.toml").read_text(encoding="utf-8")
    assert "[training]" in content
    assert 'model = "train-model"' in content
    assert "num_layers = 8" in content
    assert "iters = 99" in content
    assert "max_seq_length = 1536" in content
    assert "chunk_overlap = 96" in content
