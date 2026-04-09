from __future__ import annotations

import json
import os
import random
import sys
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any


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
    token_length_report_path: str | None = None
    dataset_format: str = "messages"
    max_seq_length: int | None = None
    overlong_examples: int = 0
    chunked_examples: int = 0
    max_tokens_seen: int | None = None


@dataclass
class DatasetAnalysisResult:
    success: bool
    dataset_path: str
    target_model: str | None = None
    usable_entries: int = 0
    invalid_entries: int = 0
    max_seq_length: int | None = None
    chunk_overlap: int = 0
    overlong_examples: int = 0
    chunked_examples: int = 0
    projected_examples: int = 0
    min_tokens_seen: int | None = None
    max_tokens_seen: int | None = None
    avg_tokens_seen: float | None = None
    longest_examples: list[dict[str, int]] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    report_path: str | None = None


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

    def _chunk_token_ids(
        self,
        token_ids: list[int],
        *,
        max_seq_length: int,
        chunk_overlap: int,
    ) -> list[list[int]]:
        if len(token_ids) <= max_seq_length:
            return [token_ids]

        overlap = max(0, min(chunk_overlap, max_seq_length - 1))
        stride = max(1, max_seq_length - overlap)
        chunks: list[list[int]] = []
        start = 0
        while start < len(token_ids):
            chunk = token_ids[start:start + max_seq_length]
            if not chunk:
                break
            chunks.append(chunk)
            if start + max_seq_length >= len(token_ids):
                break
            start += stride
        return chunks

    def _analyze_and_chunk_split(
        self,
        entries: list[dict],
        *,
        tokenizer: Any,
        max_seq_length: int,
        chunk_overlap: int,
        split_name: str,
    ) -> tuple[list[dict], dict[str, Any]]:
        chunked_entries: list[dict] = []
        max_tokens_seen = 0
        overlong_examples = 0
        chunked_examples = 0
        entry_reports: list[dict[str, int]] = []

        for idx, entry in enumerate(entries):
            rendered = tokenizer.apply_chat_template(
                entry["messages"],
                tokenize=False,
            )
            token_ids = tokenizer.encode(rendered)
            token_count = len(token_ids)
            max_tokens_seen = max(max_tokens_seen, token_count)
            chunks = self._chunk_token_ids(
                token_ids,
                max_seq_length=max_seq_length,
                chunk_overlap=chunk_overlap,
            )
            if token_count > max_seq_length:
                overlong_examples += 1
            if len(chunks) > 1:
                chunked_examples += 1

            entry_reports.append(
                {
                    "source_index": idx,
                    "tokens": token_count,
                    "chunks": len(chunks),
                }
            )

            for chunk_index, chunk_ids in enumerate(chunks, start=1):
                chunked_entries.append(
                    {
                        "text": tokenizer.decode(chunk_ids, skip_special_tokens=False),
                        "source_index": idx,
                        "chunk_index": chunk_index,
                        "chunk_count": len(chunks),
                        "split": split_name,
                    }
                )

        return chunked_entries, {
            "split": split_name,
            "source_examples": len(entries),
            "output_examples": len(chunked_entries),
            "overlong_examples": overlong_examples,
            "chunked_examples": chunked_examples,
            "max_tokens_seen": max_tokens_seen,
            "entries": entry_reports,
        }

    def analyze_dataset(
        self,
        *,
        target_model: str,
        max_seq_length: int = 2048,
        chunk_overlap: int = 128,
        report_path: str | None = None,
    ) -> DatasetAnalysisResult:
        load_result = self.load_entries()
        entries = list(load_result.entries)

        warnings: list[str] = []
        if load_result.errors:
            warnings.append(
                f"Skipped {len(load_result.errors)} invalid dataset line(s) during analysis."
            )

        if not entries:
            return DatasetAnalysisResult(
                success=False,
                dataset_path=self.dataset_path,
                target_model=target_model,
                usable_entries=0,
                invalid_entries=len(load_result.errors),
                max_seq_length=max_seq_length,
                chunk_overlap=chunk_overlap,
                warnings=warnings,
                errors=["No valid dataset entries found to analyze."],
                report_path=report_path,
            )

        try:
            from transformers import AutoTokenizer

            tokenizer = AutoTokenizer.from_pretrained(
                target_model,
                trust_remote_code=True,
            )
            _chunked_entries, report = self._analyze_and_chunk_split(
                entries,
                tokenizer=tokenizer,
                max_seq_length=max_seq_length,
                chunk_overlap=chunk_overlap,
                split_name="all",
            )
        except Exception as e:
            return DatasetAnalysisResult(
                success=False,
                dataset_path=self.dataset_path,
                target_model=target_model,
                usable_entries=len(entries),
                invalid_entries=len(load_result.errors),
                max_seq_length=max_seq_length,
                chunk_overlap=chunk_overlap,
                warnings=warnings,
                errors=[f"Could not analyze token lengths for '{target_model}': {e}"],
                report_path=report_path,
            )

        token_counts = [entry["tokens"] for entry in report["entries"]]
        longest_examples = sorted(
            report["entries"],
            key=lambda entry: entry["tokens"],
            reverse=True,
        )[:5]
        analysis = {
            "prepared_at": datetime.now(timezone.utc).isoformat(),
            "target_model": target_model,
            "dataset_path": self.dataset_path,
            "max_seq_length": max_seq_length,
            "chunk_overlap": chunk_overlap,
            "usable_entries": len(entries),
            "invalid_entries": len(load_result.errors),
            "overlong_examples": report["overlong_examples"],
            "chunked_examples": report["chunked_examples"],
            "projected_examples": report["output_examples"],
            "min_tokens_seen": min(token_counts),
            "max_tokens_seen": max(token_counts),
            "avg_tokens_seen": sum(token_counts) / len(token_counts),
            "longest_examples": longest_examples,
            "warnings": warnings,
            "errors": [],
        }

        if report_path:
            os.makedirs(os.path.dirname(report_path), exist_ok=True)
            with open(report_path, "w", encoding="utf-8") as f:
                json.dump(analysis, f, indent=2)

        return DatasetAnalysisResult(
            success=True,
            dataset_path=self.dataset_path,
            target_model=target_model,
            usable_entries=len(entries),
            invalid_entries=len(load_result.errors),
            max_seq_length=max_seq_length,
            chunk_overlap=chunk_overlap,
            overlong_examples=report["overlong_examples"],
            chunked_examples=report["chunked_examples"],
            projected_examples=report["output_examples"],
            min_tokens_seen=min(token_counts),
            max_tokens_seen=max(token_counts),
            avg_tokens_seen=sum(token_counts) / len(token_counts),
            longest_examples=longest_examples,
            warnings=warnings,
            report_path=report_path,
        )

    def prepare_training_data(
        self,
        train_dir: str,
        *,
        target_model: str | None = None,
        max_seq_length: int = 2048,
        chunk_overlap: int = 128,
        pre_split_long_examples: bool = True,
    ) -> TrainingDataPrepResult:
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
                max_seq_length=max_seq_length,
            )

        random.seed(42)
        random.shuffle(entries)

        split_idx = max(1, int(len(entries) * 0.9))
        if split_idx >= len(entries):
            split_idx = len(entries) - 1

        train_data = entries[:split_idx]
        valid_data = entries[split_idx:]
        final_train_data = train_data
        final_valid_data = valid_data
        dataset_format = "messages"
        token_length_report_path = os.path.join(train_dir, "token_length_report.json")
        metadata_path = os.path.join(train_dir, "dataset_prep.json")
        overlong_examples = 0
        chunked_examples = 0
        max_tokens_seen = None
        token_report: dict[str, Any] | None = None

        os.makedirs(train_dir, exist_ok=True)

        if target_model:
            try:
                from transformers import AutoTokenizer

                tokenizer = AutoTokenizer.from_pretrained(
                    target_model,
                    trust_remote_code=True,
                )
                chunked_train, train_report = self._analyze_and_chunk_split(
                    train_data,
                    tokenizer=tokenizer,
                    max_seq_length=max_seq_length,
                    chunk_overlap=chunk_overlap,
                    split_name="train",
                )
                chunked_valid, valid_report = self._analyze_and_chunk_split(
                    valid_data,
                    tokenizer=tokenizer,
                    max_seq_length=max_seq_length,
                    chunk_overlap=chunk_overlap,
                    split_name="valid",
                )
                overlong_examples = (
                    train_report["overlong_examples"] + valid_report["overlong_examples"]
                )
                chunked_examples = (
                    train_report["chunked_examples"] + valid_report["chunked_examples"]
                )
                max_tokens_seen = max(
                    train_report["max_tokens_seen"],
                    valid_report["max_tokens_seen"],
                )

                token_report = {
                    "prepared_at": datetime.now(timezone.utc).isoformat(),
                    "target_model": target_model,
                    "max_seq_length": max_seq_length,
                    "chunk_overlap": chunk_overlap,
                    "train": train_report,
                    "valid": valid_report,
                }

                if overlong_examples > 0:
                    if pre_split_long_examples:
                        dataset_format = "text"
                        final_train_data = chunked_train
                        final_valid_data = chunked_valid
                        warnings.append(
                            f"{overlong_examples} example(s) exceeded {max_seq_length} tokens; converted the dataset to chunked text format to avoid MLX truncation."
                        )
                        warnings.append(
                            f"Longest example was {max_tokens_seen} tokens; chunk overlap is {chunk_overlap} tokens."
                        )
                    else:
                        warnings.append(
                            f"{overlong_examples} example(s) exceed {max_seq_length} tokens and will be truncated by MLX because pre_split_long_examples=false."
                        )
            except Exception as e:
                warnings.append(
                    f"Could not analyze token lengths for '{target_model}': {e}. Training data will be written without chunking."
                )

        try:
            with open(os.path.join(train_dir, "train.jsonl"), "w", encoding="utf-8") as f:
                for entry in final_train_data:
                    f.write(json.dumps(entry) + "\n")

            with open(os.path.join(train_dir, "valid.jsonl"), "w", encoding="utf-8") as f:
                for entry in final_valid_data:
                    f.write(json.dumps(entry) + "\n")

            if token_report is not None:
                with open(token_length_report_path, "w", encoding="utf-8") as f:
                    json.dump(token_report, f, indent=2)
            else:
                token_length_report_path = None

            metadata = {
                "prepared_at": datetime.now(timezone.utc).isoformat(),
                "source_dataset": self.dataset_path,
                "usable_entries": len(entries),
                "train_examples": len(final_train_data),
                "validation_examples": len(final_valid_data),
                "dataset_format": dataset_format,
                "max_seq_length": max_seq_length,
                "overlong_examples": overlong_examples,
                "chunked_examples": chunked_examples,
                "max_tokens_seen": max_tokens_seen,
                "warnings": warnings,
                "errors": [],
                "token_length_report_path": token_length_report_path,
            }
            with open(metadata_path, "w", encoding="utf-8") as f:
                json.dump(metadata, f, indent=2)

            return TrainingDataPrepResult(
                success=True,
                train_dir=train_dir,
                dataset_path=self.dataset_path,
                usable_entries=len(entries),
                train_examples=len(final_train_data),
                validation_examples=len(final_valid_data),
                warnings=warnings,
                metadata_path=metadata_path,
                token_length_report_path=token_length_report_path,
                dataset_format=dataset_format,
                max_seq_length=max_seq_length,
                overlong_examples=overlong_examples,
                chunked_examples=chunked_examples,
                max_tokens_seen=max_tokens_seen,
            )
        except Exception as e:
            return TrainingDataPrepResult(
                success=False,
                train_dir=train_dir,
                dataset_path=self.dataset_path,
                usable_entries=len(entries),
                train_examples=len(final_train_data),
                validation_examples=len(final_valid_data),
                warnings=warnings,
                errors=[f"Error preparing training data: {e}"],
                metadata_path=metadata_path,
                token_length_report_path=token_length_report_path,
                dataset_format=dataset_format,
                max_seq_length=max_seq_length,
                overlong_examples=overlong_examples,
                chunked_examples=chunked_examples,
                max_tokens_seen=max_tokens_seen,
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
