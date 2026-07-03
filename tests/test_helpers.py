"""Shared test helpers for simulating file edits in plate tests."""
from __future__ import annotations

from pathlib import Path


def simulate_text_edit(repo: Path, file_name: str, new_content: str) -> None:
    """Simulate a text file edit (user or agent) by writing new_content."""
    target = repo / file_name
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(new_content)


def simulate_binary_edit(repo: Path, file_name: str, new_content: bytes) -> None:
    """Simulate a binary file edit (user or agent) by writing raw bytes."""
    (repo / file_name).write_bytes(new_content)
