import multiprocessing
import time
from pathlib import Path

import pytest

from util_lib import (
    FileLock,
    LockTimeout,
)


# --- FileLock / absorbed lock helpers ---


def _hold_lock_worker(lock_path: str, hold_seconds: float, ready_path: str) -> None:
    with FileLock(lock_path, timeout=5.0):
        Path(ready_path).write_text("ready", encoding="utf-8")
        time.sleep(hold_seconds)


def _try_acquire_worker(lock_path: str, timeout: float, result_path: str) -> None:
    try:
        with FileLock(lock_path, timeout=timeout):
            Path(result_path).write_text("acquired", encoding="utf-8")
    except LockTimeout:
        Path(result_path).write_text("timeout", encoding="utf-8")


def test_FileLock_competing_process_blocks_until_holder_releases(tmp_path: Path) -> None:
    # Scenario: a second process blocks while the first holds the lock, then succeeds once released.
    # Setup: spawn holder worker that grabs the lock for 0.6s.
    lock_path = str(tmp_path / "competing.lock")
    ready_path = str(tmp_path / "ready.flag")
    result_path = str(tmp_path / "result.txt")
    ctx = multiprocessing.get_context("spawn")
    holder = ctx.Process(target=_hold_lock_worker, args=(lock_path, 0.6, ready_path))
    holder.start()
    try:
        deadline = time.monotonic() + 3.0
        while not Path(ready_path).exists():
            if time.monotonic() >= deadline:
                pytest.fail("holder process never signalled ready")
            time.sleep(0.02)
        # Test action: contender tries to acquire with a timeout longer than the hold.
        contender = ctx.Process(target=_try_acquire_worker, args=(lock_path, 3.0, result_path))
        start = time.monotonic()
        contender.start()
        contender.join(timeout=5.0)
        elapsed = time.monotonic() - start
        # Test verification: contender eventually acquired and had to wait for the holder.
        assert contender.exitcode == 0
        assert Path(result_path).read_text(encoding="utf-8") == "acquired"
        assert elapsed >= 0.4, f"contender acquired too fast: {elapsed:.3f}s"
    finally:
        holder.join(timeout=5.0)
        if holder.is_alive():
            holder.terminate()


def test_FileLock_timeout_elapses_when_lock_is_held(tmp_path: Path) -> None:
    # Scenario: contender with a short timeout raises LockTimeout while holder still owns the lock.
    # Setup: holder grabs the lock for 2s.
    lock_path = str(tmp_path / "timeout.lock")
    ready_path = str(tmp_path / "ready.flag")
    result_path = str(tmp_path / "result.txt")
    ctx = multiprocessing.get_context("spawn")
    holder = ctx.Process(target=_hold_lock_worker, args=(lock_path, 2.0, ready_path))
    holder.start()
    try:
        deadline = time.monotonic() + 3.0
        while not Path(ready_path).exists():
            if time.monotonic() >= deadline:
                pytest.fail("holder process never signalled ready")
            time.sleep(0.02)
        # Test action: contender with timeout far shorter than the hold.
        contender = ctx.Process(target=_try_acquire_worker, args=(lock_path, 0.3, result_path))
        start = time.monotonic()
        contender.start()
        contender.join(timeout=5.0)
        elapsed = time.monotonic() - start
        # Test verification: timeout is reported and the elapsed wall time matches the short timeout.
        assert contender.exitcode == 0
        assert Path(result_path).read_text(encoding="utf-8") == "timeout"
        assert 0.25 <= elapsed < 1.5, f"timeout window wrong: {elapsed:.3f}s"
    finally:
        holder.join(timeout=5.0)
        if holder.is_alive():
            holder.terminate()


def _write_lock(debate_dir: Path, stage: str, agent: str, payload: str) -> Path:
    lock = debate_dir / f".{stage}_{agent}.lock"
    lock.write_text(payload)
    return lock


def _write_lock_at_path(lock_path: Path, pane_id: str) -> None:
    """Write a lock file with the canonical debate:<pane_id> format."""
    lock_path.write_text(f"debate:{pane_id}\n")


def _make_lock(dir_path: Path, name: str, pane_id: str | None) -> Path:
    """Create a hidden lock file with optional `debate:<pane_id>` line."""
    lock = dir_path / name
    body = f"debate:{pane_id}\n" if pane_id else ""
    lock.write_text(body, encoding="utf-8")
    return lock


def _write(path: Path, body: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(body, encoding="utf-8")
