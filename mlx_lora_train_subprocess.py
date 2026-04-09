from __future__ import annotations

import argparse
import os
import sys
import threading
import time
import traceback
import types
from pathlib import Path

from training_support import emit_training_event


def _apply_runtime_env() -> None:
    os.environ.setdefault("MLX_METAL_JIT_CACHE", "1")
    os.environ.setdefault("HF_HUB_DISABLE_PROGRESS_BARS", "1")
    os.environ.setdefault("TQDM_DISABLE", "1")
    os.environ.setdefault("JOBLIB_MULTIPROCESSING", "0")
    os.environ.setdefault("OMP_NUM_THREADS", "1")
    os.environ.setdefault("TOKENIZERS_PARALLELISM", "true")


class StageTracker:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._stage = "booting"
        self._message = "Booting training subprocess"

    def set(self, stage: str, message: str) -> None:
        with self._lock:
            self._stage = stage
            self._message = message
        emit_training_event("status", stage=stage, message=message, at=time.time())

    def snapshot(self) -> tuple[str, str]:
        with self._lock:
            return self._stage, self._message


class HeartbeatThread(threading.Thread):
    def __init__(self, tracker: StageTracker, started_at: float, stop_event: threading.Event) -> None:
        super().__init__(daemon=True)
        self._tracker = tracker
        self._started_at = started_at
        self._stop_event = stop_event

    def run(self) -> None:
        while not self._stop_event.wait(15.0):
            stage, message = self._tracker.snapshot()
            emit_training_event(
                "heartbeat",
                stage=stage,
                message=message,
                elapsed_seconds=round(time.time() - self._started_at, 1),
                at=time.time(),
            )


def _build_args_namespace(cli_args: argparse.Namespace):
    from mlx_lm.lora import CONFIG_DEFAULTS

    config = dict(CONFIG_DEFAULTS)
    config.update(
        {
            "model": cli_args.model,
            "data": cli_args.train_dir,
            "train": True,
            "test": False,
            "fine_tune_type": cli_args.fine_tune_type,
            "optimizer": cli_args.optimizer,
            "seed": cli_args.seed,
            "batch_size": cli_args.batch_size,
            "num_layers": cli_args.num_layers,
            "iters": cli_args.iters,
            "learning_rate": cli_args.learning_rate,
            "adapter_path": cli_args.adapter_path,
            "steps_per_report": cli_args.steps_per_report,
            "steps_per_eval": cli_args.steps_per_eval,
            "val_batches": cli_args.val_batches,
            "max_seq_length": cli_args.max_seq_length,
            "save_every": cli_args.save_every,
            "grad_checkpoint": cli_args.grad_checkpoint,
            "grad_accumulation_steps": cli_args.grad_accumulation_steps,
            "clear_cache_threshold": cli_args.clear_cache_threshold,
            "mask_prompt": cli_args.mask_prompt,
            "resume_adapter_file": cli_args.resume_adapter_file,
            "lora_parameters": {
                "rank": cli_args.lora_rank,
                "dropout": cli_args.lora_dropout,
                "scale": cli_args.lora_scale,
            },
        }
    )
    return types.SimpleNamespace(**config)


def run_training(cli_args: argparse.Namespace) -> int:
    _apply_runtime_env()
    started_at = time.time()
    tracker = StageTracker()
    stop_event = threading.Event()
    heartbeat = HeartbeatThread(tracker, started_at, stop_event)
    heartbeat.start()

    try:
        tracker.set("importing", "Importing MLX training dependencies...")
        import mlx_lm
        from mlx_lm.lora import load_dataset, train_model
        from mlx_lm.tuner.callbacks import TrainingCallback

        args = _build_args_namespace(cli_args)

        class RetroTVTrainingCallback(TrainingCallback):
            def on_train_loss_report(self, train_info: dict):
                emit_training_event(
                    "train_progress",
                    iteration=train_info.get("iteration", 0),
                    total_iters=args.iters,
                    train_loss=train_info.get("train_loss"),
                    learning_rate=train_info.get("learning_rate"),
                    iterations_per_second=train_info.get("iterations_per_second"),
                    tokens_per_second=train_info.get("tokens_per_second"),
                    trained_tokens=train_info.get("trained_tokens"),
                    peak_memory=train_info.get("peak_memory"),
                    at=time.time(),
                )

            def on_val_loss_report(self, val_info: dict):
                emit_training_event(
                    "val_progress",
                    iteration=val_info.get("iteration", 0),
                    total_iters=args.iters,
                    val_loss=val_info.get("val_loss"),
                    val_time=val_info.get("val_time"),
                    at=time.time(),
                )

        tracker.set("loading_model", f"Loading pretrained model: {args.model}")
        model, tokenizer = mlx_lm.load(
            args.model,
            tokenizer_config={"trust_remote_code": True},
        )

        tracker.set("loading_dataset", f"Loading dataset from {args.data}")
        train_set, valid_set, test_set = load_dataset(args, tokenizer)
        emit_training_event(
            "dataset_ready",
            train_examples=len(train_set),
            validation_examples=len(valid_set),
            test_examples=len(test_set),
            at=time.time(),
        )

        if args.resume_adapter_file:
            tracker.set("resuming", f"Loading adapter checkpoint: {args.resume_adapter_file}")

        tracker.set("training", "Training LoRA adapter...")
        train_model(
            args=args,
            model=model,
            train_set=train_set,
            valid_set=valid_set,
            training_callback=RetroTVTrainingCallback(),
        )

        adapter_dir = Path(args.adapter_path)
        adapter_file = adapter_dir / "adapters.safetensors"
        tracker.set("complete", "Training completed successfully")
        emit_training_event(
            "complete",
            adapter_path=str(adapter_dir),
            adapter_file=str(adapter_file),
            elapsed_seconds=round(time.time() - started_at, 1),
            total_iters=args.iters,
            at=time.time(),
        )
        return 0
    except ImportError as e:
        emit_training_event(
            "error",
            stage="importing",
            message=f"Missing dependency: {e}",
            traceback=traceback.format_exc(),
            at=time.time(),
        )
        return 2
    except Exception as e:
        stage, _message = tracker.snapshot()
        emit_training_event(
            "error",
            stage=stage,
            message=str(e),
            traceback=traceback.format_exc(),
            at=time.time(),
        )
        return 1
    finally:
        stop_event.set()


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="RetroTV MLX LoRA training subprocess")
    parser.add_argument("--model", required=True)
    parser.add_argument("--train-dir", required=True)
    parser.add_argument("--adapter-path", required=True)
    parser.add_argument("--fine-tune-type", default="lora")
    parser.add_argument("--optimizer", default="adam")
    parser.add_argument("--seed", type=int, default=0)
    parser.add_argument("--iters", type=int, default=200)
    parser.add_argument("--batch-size", type=int, default=1)
    parser.add_argument("--num-layers", type=int, default=16)
    parser.add_argument("--learning-rate", type=float, default=1e-5)
    parser.add_argument("--steps-per-report", type=int, default=10)
    parser.add_argument("--steps-per-eval", type=int, default=100)
    parser.add_argument("--val-batches", type=int, default=10)
    parser.add_argument("--max-seq-length", type=int, default=2048)
    parser.add_argument("--save-every", type=int, default=100)
    parser.add_argument("--grad-checkpoint", action="store_true")
    parser.add_argument("--grad-accumulation-steps", type=int, default=1)
    parser.add_argument("--clear-cache-threshold", type=int, default=0)
    parser.add_argument("--mask-prompt", action="store_true")
    parser.add_argument("--resume-adapter-file", default=None)
    parser.add_argument("--lora-rank", type=int, default=8)
    parser.add_argument("--lora-dropout", type=float, default=0.0)
    parser.add_argument("--lora-scale", type=float, default=20.0)
    return parser


if __name__ == "__main__":
    parser = build_parser()
    args = parser.parse_args()
    sys.exit(run_training(args))
