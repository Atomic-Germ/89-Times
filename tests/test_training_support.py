from __future__ import annotations

from training_support import EVENT_PREFIX, parse_training_event_line


def test_parse_training_event_line_returns_payload_for_valid_event():
    line = EVENT_PREFIX + '{"event":"train_progress","iteration":10,"total_iters":200}'

    parsed = parse_training_event_line(line)

    assert parsed == {"event": "train_progress", "iteration": 10, "total_iters": 200}


def test_parse_training_event_line_returns_none_for_invalid_json():
    assert parse_training_event_line(EVENT_PREFIX + "{not-json}") is None


def test_parse_training_event_line_returns_none_for_plain_text():
    assert parse_training_event_line("Loading pretrained model") is None
