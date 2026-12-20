import importlib.util
from pathlib import Path

import pytest

spec = importlib.util.spec_from_file_location(
    "prepare", Path(__file__).resolve().parents[2] / "npm/lib/prepare.py"
)
prepare = importlib.util.module_from_spec(spec)
spec.loader.exec_module(prepare)


@pytest.mark.parametrize("message,expected", [
    (b"pip: Network is unreachable", "connection"),
    (b"Temporary failure in name resolution", "connection"),
    (b"Could not fetch URL https://secret@example.org", "connection"),
    (b"Permission denied", "permissions"),
    (b"No space left on device", "space"),
    (b"Could not find a version that satisfies the requirement", "dependencies"),
])
def test_safe_setup_error(message, expected):
    hint = prepare.failure_hint(message)
    assert expected in hint
    assert "secret" not in hint


def test_corrupt_ready_marker_is_recoverable(tmp_path):
    marker = tmp_path / "ready"
    marker.write_bytes(b"invalid-utf8-\xff")
    assert prepare.prepared_python(tmp_path, "2.0.0") is None
