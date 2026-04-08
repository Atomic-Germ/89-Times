from __future__ import annotations

import json
from typing import Any

EVENT_PREFIX = "@@RETROTV_TRAIN_EVENT@@ "


def emit_training_event(event: str, **payload: Any) -> None:
    """Print a machine-readable training event for the supervising UI."""
    message = {"event": event, **payload}
    print(EVENT_PREFIX + json.dumps(message, sort_keys=True), flush=True)


def parse_training_event_line(line: str) -> dict[str, Any] | None:
    """Parse a structured training event line emitted by emit_training_event()."""
    stripped = line.strip()
    if not stripped.startswith(EVENT_PREFIX):
        return None

    payload = stripped[len(EVENT_PREFIX):].strip()
    if not payload:
        return None

    try:
        data = json.loads(payload)
    except json.JSONDecodeError:
        return None

    if not isinstance(data, dict) or "event" not in data:
        return None
    return data
