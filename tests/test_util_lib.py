import multiprocessing
import time
import sys
from pathlib import Path
import pytest
from util_lib import (
    FileLock,
)
import json
import subprocess
from util_lib import (
    shell_runWithTimeout,
    shell_waitForFile,
)
import os
from unittest.mock import MagicMock, patch
import util_lib as mod
from util_lib import terminal_spawnIfNeeded
import shlex

from util_lib import run

REPO_ROOT = Path(__file__).resolve().parent.parent


def _hold_lock_worker(lock_path: str, hold_seconds: float, ready_path: str) -> None:
    with FileLock(lock_path, timeout=5.0):
        Path(ready_path).write_text("ready", encoding="utf-8")
        time.sleep(hold_seconds)


def test_terminal_spawnIfNeeded_returns_zero_when_darwin_popen_raises(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Scenario: osascript exists on Darwin, but spawning it raises OSError.
    # Setup: no tmux clients are attached and Popen fails.
    monkeypatch.setattr(mod, "_terminal_listTmuxClients", lambda _session: "")
    monkeypatch.setattr(mod.sys, "platform", "darwin")
    monkeypatch.setattr(mod.shutil, "which", lambda _cmd: "/usr/bin/osascript")
    monkeypatch.setattr(
        mod.subprocess,
        "Popen",
        lambda *_a, **_k: (_ for _ in ()).throw(OSError("spawn failed")),
    )

    # Test action: ask the helper to spawn a terminal.
    result = mod.terminal_spawnIfNeeded("jot")

    # Test verification: spawn failures are swallowed and reported as success.
    assert result == 0


def test_run():
    result = run(["ls", "-l"], cwd=Path("."))
    assert result is not None


def test_FileLock_acquire_succeeds_on_fresh_path(tmp_path: Path) -> None:
    # Scenario: no holder exists; acquire on fresh path must succeed.
    # Setup: lockfile path that has never been locked.
    lock_path = tmp_path / "fresh.lock"
    # Test action: acquire the lock.
    lock = FileLock(lock_path, timeout=2.0)
    lock.acquire()
    # Test verification: lock reports acquired and lockfile exists on disk.
    try:
        assert lock.acquired is True
        assert lock_path.exists()
    finally:
        lock.release()


def test_FileLock_release_clears_acquired_state(tmp_path: Path) -> None:
    # Scenario: after release, lock object reports not-acquired.
    # Setup: acquire the lock.
    lock_path = tmp_path / "release.lock"
    lock = FileLock(lock_path, timeout=2.0).acquire()
    # Test action: release.
    lock.release()
    # Test verification: acquired flag is False.
    assert lock.acquired is False


def test_FileLock_reacquire_after_release(tmp_path: Path) -> None:
    # Scenario: same process can re-acquire after releasing.
    # Setup: acquire then release.
    lock_path = tmp_path / "reacquire.lock"
    first = FileLock(lock_path, timeout=2.0).acquire()
    first.release()
    # Test action: acquire a second time.
    second = FileLock(lock_path, timeout=2.0).acquire()
    # Test verification: second acquire succeeds.
    try:
        assert second.acquired is True
    finally:
        second.release()


def test_FileLock_release_is_idempotent_when_not_held(tmp_path: Path) -> None:
    # Scenario: releasing a never-acquired FileLock is a no-op.
    # Setup: construct without acquiring.
    lock = FileLock(tmp_path / "never.lock", timeout=1.0)
    # Test action + verification: release does not raise.
    lock.release()
    assert lock.acquired is False


def test_FileLock_auto_released_when_holder_process_dies(tmp_path: Path) -> None:
    # Scenario: flock auto-releases if holder exits without an explicit release.
    # Setup: holder acquires briefly, then exits cleanly.
    lock_path = str(tmp_path / "autorelease.lock")
    ready_path = str(tmp_path / "ready.flag")
    ctx = multiprocessing.get_context("spawn")
    holder = ctx.Process(target=_hold_lock_worker, args=(lock_path, 0.1, ready_path))
    holder.start()
    holder.join(timeout=5.0)
    # Test action: after holder is reaped, acquire in this process.
    assert holder.exitcode == 0
    lock = FileLock(lock_path, timeout=2.0).acquire()
    # Test verification: lock acquired without timeout.
    try:
        assert lock.acquired is True
    finally:
        lock.release()


@pytest.mark.live
def test_shell_runWithTimeout_returns_zero_for_successful_fast_command():
    # Scenario: command exits 0 within budget; rc=0.
    # Setup: /usr/bin/true with generous timeout.
    # Test action + verification.
    assert shell_runWithTimeout(5, ["true"]) == 0


@pytest.mark.live
def test_shell_runWithTimeout_returns_nonzero_for_failing_fast_command():
    # Scenario: command exits non-zero before timeout.
    # Test action + verification.
    rc = shell_runWithTimeout(5, ["false"])
    assert rc == 1


@pytest.mark.live
def test_shell_runWithTimeout_kills_command_that_exceeds_timeout():
    # Scenario: sleep 10 with 1s budget; expect kill within ~3s wall-clock.
    start = time.monotonic()
    # Test action.
    rc = shell_runWithTimeout(1, ["sleep", "10"])
    elapsed = time.monotonic() - start
    # Test verification: returned well before 10s and rc nonzero.
    assert elapsed < 5.0
    assert rc != 0


@pytest.mark.live
def test_shell_runWithTimeout_returns_promptly_when_command_finishes_early():
    # Scenario: fast command must not block on the timeout.
    start = time.monotonic()
    # Test action.
    rc = shell_runWithTimeout(30, ["true"])
    elapsed = time.monotonic() - start
    # Test verification.
    assert rc == 0
    assert elapsed < 3.0


@pytest.mark.live
def test_shell_runWithTimeout_kills_process_that_ignores_sigterm():
    # Scenario: child traps SIGTERM (mirrors gemini); SIGKILL escalation must occur.
    argv = [
        sys.executable,
        "-c",
        "import signal, time;"
        "signal.signal(signal.SIGTERM, lambda *a: None);"
        "time.sleep(30)",
    ]
    start = time.monotonic()
    # Test action.
    rc = shell_runWithTimeout(1, argv)
    elapsed = time.monotonic() - start
    # Test verification: returned within a few seconds via SIGKILL.
    assert elapsed < 6.0
    assert rc != 0


def test_returns_true_when_file_already_nonempty(tmp_path):
    # Scenario: target file already has content before polling begins.
    # Setup: create a non-empty file in tmp_path.
    target = tmp_path / "synthesis.md"
    target.write_text("done")
    # Test action: invoke shell_waitForFile with a 5s timeout.
    result = shell_waitForFile(str(target), timeout=5, poll_interval=0.01)
    # Test verification: returns True (success) without sleeping out the timeout.
    assert result is True


def test_returns_false_when_file_never_appears(tmp_path):
    # Scenario: target file never exists; helper must time out.
    # Setup: tmp_path is empty; build a path that will never be created.
    target = tmp_path / "missing.md"
    # Test action: poll for it with a tiny timeout/interval to keep test fast.
    result = shell_waitForFile(str(target), timeout=0.05, poll_interval=0.01)
    # Test verification: returns False indicating timeout.
    assert result is False


def test_returns_false_when_file_exists_but_empty(tmp_path):
    # Scenario: bash uses `[ -s ]` (non-empty) so empty files do NOT satisfy.
    # Setup: create a zero-byte file.
    target = tmp_path / "empty.md"
    target.touch()
    # Test action: poll until short timeout.
    result = shell_waitForFile(str(target), timeout=0.05, poll_interval=0.01)
    # Test verification: empty file is treated as "not yet ready"; returns False.
    assert result is False


def test_returns_true_when_file_appears_during_polling(tmp_path, monkeypatch):
    # Scenario: file is written after several poll iterations.
    # Setup: counter-driven fake sleep that creates the file on the 3rd call.
    target = tmp_path / "late.md"
    calls = {"n": 0}

    def fake_sleep(_seconds):
        calls["n"] += 1
        if calls["n"] == 3:
            target.write_text("ready")

    monkeypatch.setattr("time.sleep", fake_sleep)
    # Test action: poll with timeout large enough to allow 3 fake sleeps.
    result = shell_waitForFile(str(target), timeout=10, poll_interval=1)
    # Test verification: helper observed the late-arriving file and returned True.
    assert result is True
    assert calls["n"] >= 3


def test_terminal_spawnIfNeeded_empty_session_raises_value_error():
    # Scenario: caller forgets the required session arg.
    # Test action + verification: ValueError surfaces.
    with pytest.raises(ValueError):
        terminal_spawnIfNeeded("")


def test_terminal_spawnIfNeeded_skips_spawn_when_clients_attached():
    # Scenario: tmux session already has an attached client.
    # Setup: stub tmux list to return a non-empty client line.
    with patch.object(mod, "_terminal_listTmuxClients", return_value="/dev/ttys001 ...\n"), \
         patch.object(mod.subprocess, "Popen") as popen, \
         patch.object(mod.sys, "platform", "darwin"):
        # Test action: call function on darwin.
        rc = terminal_spawnIfNeeded("sess1")
    # Test verification: osascript is not spawned and success is returned.
    assert rc == 0
    popen.assert_not_called()


def test_terminal_spawnIfNeeded_darwin_spawns_osascript_with_attach_command():
    # Scenario: no clients attached, osascript present, darwin host.
    # Setup: stub list_clients empty, which() finds osascript, mock Popen.
    fake_proc = MagicMock()
    with patch.object(mod, "_terminal_listTmuxClients", return_value=""), \
         patch.object(mod.shutil, "which", return_value="/usr/bin/osascript"), \
         patch.object(mod.sys, "platform", "darwin"), \
         patch.object(mod.subprocess, "Popen", return_value=fake_proc) as popen:
        # Test action: call with default maximize="".
        rc = terminal_spawnIfNeeded("mySess")
    # Test verification: Popen called with osascript and detached via
    # start_new_session=True; script written to stdin and stdin closed.
    assert rc == 0
    args, kwargs = popen.call_args
    assert args[0] == ["osascript"]
    assert kwargs.get("start_new_session") is True
    sent = fake_proc.stdin.write.call_args.args[0].decode("utf-8")
    assert "tmux attach -t mySess" in sent
    assert "set bounds of front window" not in sent
    fake_proc.stdin.close.assert_called_once()


def test_terminal_spawnIfNeeded_darwin_maximize_yes_includes_full_desktop_block():
    # Scenario: caller requests maximize="yes" for a large pane layout.
    # Setup: use darwin happy-path stubs.
    fake_proc = MagicMock()
    with patch.object(mod, "_terminal_listTmuxClients", return_value=""), \
         patch.object(mod.shutil, "which", return_value="/x/osascript"), \
         patch.object(mod.sys, "platform", "darwin"), \
         patch.object(mod.subprocess, "Popen", return_value=fake_proc):
        # Test action: invoke with maximize="yes".
        terminal_spawnIfNeeded("s", "/dev/null", "tmux", "yes")
    # Test verification: AppleScript stdin contains full-screen bounds assignment.
    sent = fake_proc.stdin.write.call_args.args[0].decode("utf-8")
    assert "set bounds of front window to screenBounds" in sent
    assert "winW to 1000" not in sent


def test_terminal_spawnIfNeeded_darwin_maximize_compact_includes_centred_1000x700_block():
    # Scenario: caller requests compact geometry for a single-pane spawner.
    # Setup: use darwin happy-path stubs.
    fake_proc = MagicMock()
    with patch.object(mod, "_terminal_listTmuxClients", return_value=""), \
         patch.object(mod.shutil, "which", return_value="/x/osascript"), \
         patch.object(mod.sys, "platform", "darwin"), \
         patch.object(mod.subprocess, "Popen", return_value=fake_proc):
        # Test action: invoke with maximize="compact".
        terminal_spawnIfNeeded("s", "/dev/null", "tmux", "compact")
    # Test verification: stdin includes 1000x700 centering math.
    sent = fake_proc.stdin.write.call_args.args[0].decode("utf-8")
    assert "winW to 1000" in sent
    assert "winH to 700" in sent


def test_terminal_spawnIfNeeded_darwin_missing_osascript_writes_advisory_and_returns_zero(tmp_path):
    # Scenario: darwin host but osascript binary is not on PATH.
    # Setup: which() returns None; real tmp log file.
    log = tmp_path / "spawn.log"
    with patch.object(mod, "_terminal_listTmuxClients", return_value=""), \
         patch.object(mod.shutil, "which", return_value=None), \
         patch.object(mod.sys, "platform", "darwin"), \
         patch.object(mod.subprocess, "Popen") as popen:
        # Test action: invoke with log_file pointing at tmp file.
        rc = terminal_spawnIfNeeded("abc", str(log), "myprefix")
    # Test verification: Popen never called, advisory line appended.
    assert rc == 0
    popen.assert_not_called()
    text = log.read_text()
    assert "myprefix: osascript unavailable" in text
    assert "tmux attach -t abc" in text


def test_terminal_spawnIfNeeded_non_darwin_writes_advisory_and_does_not_spawn(tmp_path):
    # Scenario: linux host invokes the spawner.
    # Setup: sys.platform stubbed to linux; real tmp log file.
    log = tmp_path / "spawn.log"
    with patch.object(mod, "_terminal_listTmuxClients", return_value=""), \
         patch.object(mod.sys, "platform", "linux"), \
         patch.object(mod.subprocess, "Popen") as popen:
        # Test action: invoke with custom log_prefix.
        rc = terminal_spawnIfNeeded("zzz", str(log), "plate")
    # Test verification: Popen never called, advisory contains non-Darwin.
    assert rc == 0
    popen.assert_not_called()
    text = log.read_text()
    assert "plate: non-Darwin host" in text
    assert "tmux attach -t zzz" in text


def test_terminal_spawnIfNeeded_dev_null_log_does_not_create_file(tmp_path, monkeypatch):
    # Scenario: caller passes default /dev/null log on non-darwin.
    # Setup: cwd switched to tmp_path so any accidental write would land here.
    monkeypatch.chdir(tmp_path)
    with patch.object(mod, "_terminal_listTmuxClients", return_value=""), \
         patch.object(mod.sys, "platform", "linux"):
        # Test action: invoke with log_file="/dev/null".
        rc = terminal_spawnIfNeeded("s", "/dev/null", "tmux")
    # Test verification: no spurious files created in cwd; rc 0.
    assert rc == 0
    assert list(tmp_path.iterdir()) == []


def test_terminal_spawnIfNeeded_advisory_write_failure_is_swallowed():
    # Scenario: log file path is unwritable.
    # Setup: monkeypatch open() to raise OSError.
    with patch.object(mod, "_terminal_listTmuxClients", return_value=""), \
         patch.object(mod.sys, "platform", "linux"), \
         patch("builtins.open", side_effect=OSError("EACCES")):
        # Test action + verification: function returns 0, no exception escapes.
        assert terminal_spawnIfNeeded("s", "/some/real/path.log", "tmux") == 0
