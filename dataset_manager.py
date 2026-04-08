from __future__ import annotations

import json
import os
import random
import sys
from dataclasses import dataclass, field
from datetime import datetime, timezone


@dataclass
class DatasetLoadResult:
    entries: list[dict] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)


@dataclass
class TrainingDataPrepResult:
    success: bool
    train_dir: str
    dataset_path: str
    usable_entries: int = 0
    train_examples: int = 0
    validation_examples: int = 0
    warnings: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    metadata_path: str | None = None


class DatasetManager:
    """Manages the local Hugging Face JSONL dataset of user successes."""

    def __init__(self) -> None:
        self.dataset_dir = os.path.expanduser("~/.retrotv/datasets")
        self.dataset_path = os.path.join(self.dataset_dir, "user_successes.jsonl")
        os.makedirs(self.dataset_dir, exist_ok=True)

    def add_entry(self, prompt: str, script: str) -> None:
        entry = {
            "messages": [
                {
                    "role": "system",
                    "content": "You are 89-Times, an expert retro game developer. You write clean, self-contained Pygame scripts. Generate only the python code, no markdown formatting."
                },
                {"role": "user", "content": prompt},
                {"role": "assistant", "content": script}
            ]
        }
        try:
            with open(self.dataset_path, "a", encoding="utf-8") as f:
                f.write(json.dumps(entry) + "\n")
        except Exception as e:
            print(f"Error saving to dataset: {e}", file=sys.stderr)

    def load_entries(self) -> DatasetLoadResult:
        """Return parsed dataset entries plus per-line validation errors."""
        if not os.path.exists(self.dataset_path):
            return DatasetLoadResult()

        entries: list[dict] = []
        errors: list[str] = []

        try:
            with open(self.dataset_path, "r", encoding="utf-8") as f:
                for line_no, raw_line in enumerate(f, start=1):
                    line = raw_line.strip()
                    if not line:
                        continue
                    try:
                        entry = json.loads(line)
                    except json.JSONDecodeError as e:
                        errors.append(f"Line {line_no}: invalid JSON ({e.msg})")
                        continue

                    messages = entry.get("messages")
                    if not isinstance(messages, list) or len(messages) < 2:
                        errors.append(f"Line {line_no}: missing or invalid 'messages' list")
                        continue

                    entries.append(entry)
        except Exception as e:
            errors.append(f"Could not read dataset file: {e}")

        return DatasetLoadResult(entries=entries, errors=errors)

    def get_entries(self) -> list[dict]:
        """Returns a list of all valid parsed JSONL entries."""
        return self.load_entries().entries

    def prepare_training_data(self, train_dir: str) -> TrainingDataPrepResult:
        """Split the dataset into train/valid JSONL files with validation feedback."""
        load_result = self.load_entries()
        entries = list(load_result.entries)

        warnings: list[str] = []
        if load_result.errors:
            warnings.append(
                f"Skipped {len(load_result.errors)} invalid dataset line(s) while preparing training data."
            )
            warnings.extend(load_result.errors[:5])
            if len(load_result.errors) > 5:
                warnings.append(
                    f"... plus {len(load_result.errors) - 5} additional invalid dataset line(s)."
                )

        if len(entries) < 2:
            return TrainingDataPrepResult(
                success=False,
                train_dir=train_dir,
                dataset_path=self.dataset_path,
                usable_entries=len(entries),
                warnings=warnings,
                errors=[
                    "You need at least 2 valid dataset entries to train a LoRA adapter."
                ],
            )

        random.seed(42)
        random.shuffle(entries)

        split_idx = max(1, int(len(entries) * 0.9))
        if split_idx >= len(entries):
            split_idx = len(entries) - 1

        train_data = entries[:split_idx]
        valid_data = entries[split_idx:]

        metadata_path = os.path.join(train_dir, "dataset_prep.json")
        os.makedirs(train_dir, exist_ok=True)

        try:
            with open(os.path.join(train_dir, "train.jsonl"), "w", encoding="utf-8") as f:
                for entry in train_data:
                    f.write(json.dumps(entry) + "\n")

            with open(os.path.join(train_dir, "valid.jsonl"), "w", encoding="utf-8") as f:
                for entry in valid_data:
                    f.write(json.dumps(entry) + "\n")

            metadata = {
                "prepared_at": datetime.now(timezone.utc).isoformat(),
                "source_dataset": self.dataset_path,
                "usable_entries": len(entries),
                "train_examples": len(train_data),
                "validation_examples": len(valid_data),
                "warnings": warnings,
                "errors": [],
            }
            with open(metadata_path, "w", encoding="utf-8") as f:
                json.dump(metadata, f, indent=2)

            return TrainingDataPrepResult(
                success=True,
                train_dir=train_dir,
                dataset_path=self.dataset_path,
                usable_entries=len(entries),
                train_examples=len(train_data),
                validation_examples=len(valid_data),
                warnings=warnings,
                metadata_path=metadata_path,
            )
        except Exception as e:
            return TrainingDataPrepResult(
                success=False,
                train_dir=train_dir,
                dataset_path=self.dataset_path,
                usable_entries=len(entries),
                train_examples=len(train_data),
                validation_examples=len(valid_data),
                warnings=warnings,
                errors=[f"Error preparing training data: {e}"],
                metadata_path=metadata_path,
            )

    def remove_entry(self, index: int) -> bool:
        """Removes an entry by its 0-based index. Returns True if successful."""
        entries = self.get_entries()
        if 0 <= index < len(entries):
            entries.pop(index)
            try:
                with open(self.dataset_path, "w", encoding="utf-8") as f:
                    for entry in entries:
                        f.write(json.dumps(entry) + "\n")
                return True
            except Exception:
                return False
        return False
