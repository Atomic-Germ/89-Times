import json
import os
import sys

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

    def get_entries(self) -> list[dict]:
        """Returns a list of all parsed JSONL entries."""
        if not os.path.exists(self.dataset_path):
            return []
        entries = []
        try:
            with open(self.dataset_path, "r", encoding="utf-8") as f:
                for line in f:
                    line = line.strip()
                    if line:
                        entries.append(json.loads(line))
        except Exception:
            pass
        return entries

    def prepare_training_data(self, train_dir: str) -> bool:
        """
        Splits the dataset into train.jsonl and valid.jsonl in the target directory.
        Returns True if successful, False if there isn't enough data.
        """
        entries = self.get_entries()
        if len(entries) < 2:
            return False
            
        import random
        random.seed(42)
        random.shuffle(entries)
        
        # Use roughly 10% for validation, but at least 1 entry if we have >= 2 total
        split_idx = max(1, int(len(entries) * 0.9))
        train_data = entries[:split_idx]
        valid_data = entries[split_idx:]
        
        os.makedirs(train_dir, exist_ok=True)
        try:
            with open(os.path.join(train_dir, "train.jsonl"), "w", encoding="utf-8") as f:
                for e in train_data:
                    f.write(json.dumps(e) + "\n")
                    
            with open(os.path.join(train_dir, "valid.jsonl"), "w", encoding="utf-8") as f:
                for e in valid_data:
                    f.write(json.dumps(e) + "\n")
            return True
        except Exception as e:
            print(f"Error preparing training data: {e}", file=sys.stderr)
            return False

    def remove_entry(self, index: int) -> bool:
        """Removes an entry by its 0-based index. Returns True if successful."""
        entries = self.get_entries()
        if 0 <= index < len(entries):
            entries.pop(index)
            try:
                # Rewrite the file
                with open(self.dataset_path, "w", encoding="utf-8") as f:
                    for entry in entries:
                        f.write(json.dumps(entry) + "\n")
                return True
            except Exception:
                return False
        return False
