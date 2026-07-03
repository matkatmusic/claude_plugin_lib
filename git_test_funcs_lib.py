"""Git-test scaffolding helpers extracted from plate_lib.py.

These functions build small disposable git repos, simulate user edits,
and produce timestamps for trash-session directories. They are used by
the /plate sequence test harness and by tests/test_git_lib.py.

Extracted per MIGRATION_TO_PYTHON.md (NEEDS_MIGRATION_TO: git_test_funcs_lib.py).

`plate_createRandomBranchName` and `plate_random_string` were folded in
from jot's plate_helpers_lib when this module migrated to
claude_plugin_lib; jot's plate_helpers_lib re-exports them from here.
The TEST_* constants mirror jot's plate_constants.py (kept zero-import
there by design).
"""
from __future__ import annotations

import random
import string
import time
from pathlib import Path

try:
    from .git_lib import (
        QUIET_OUTPUT,
        CREATE_BRANCH_AND_CHECKOUT_FLAG,
        git_addFile,
        git_checkOutBranch,
        git_createBranch,
        git_createCommit,
        git_createUserConfig,
        git_writeGitignore,
    )
    from .util_lib import run
except ImportError:  # loaded as a top-level module (bare import via sys.path)
    from git_lib import (
        QUIET_OUTPUT,
        CREATE_BRANCH_AND_CHECKOUT_FLAG,
        git_addFile,
        git_checkOutBranch,
        git_createBranch,
        git_createCommit,
        git_createUserConfig,
        git_writeGitignore,
    )
    from util_lib import run

# Test-scaffolding constants (mirrored from jot's plate_constants.py).
TEST_COMMIT_MESSAGE = "test commit"
TEST_FILENAME = "a.txt"
TEST_FILE_CONTENTS = "A\n"
B_FILENAME = "b.txt"
B_FILE_CONTENTS = "B\n"
F1_FILENAME = "fix.txt"
F1_FILE_CONTENTS = "F1\n"


def plate_createRandomBranchName() -> str:
    """Generate a varied branch name to simulate real user environments
    with diverse branch naming conventions. Uses one of several common
    prefixes plus a random alphanumeric suffix."""
    prefixes = [
        "feature-",
        "fix-",
        "hotfix-",
        "refactor-",
        "wip-",
        "experiment-",
        "task-",
    ]
    prefix = random.choice(prefixes)
    suffix = "".join(random.choices(string.ascii_lowercase + string.digits, k=8))
    return prefix + suffix


def plate_random_string(length: int = 8, rng: random.Random = random) -> str:
    return "".join(rng.choices(string.ascii_lowercase, k=length))


def git_test_makeEmptyRepo(path: Path) -> Path:
    """Create a new, empty repo with a single main branch."""
    repo = path / "repo"
    repo.mkdir(parents=True)
    run(["git", "init", QUIET_OUTPUT, CREATE_BRANCH_AND_CHECKOUT_FLAG, "main"],
cwd=repo)
    return repo

# def git_getStatus(repo: Path) -> dict[str, str]:
#     return run(["git", "status", "--porcelain"], cwd=repo).splitlines()

def git_test_makeTestRepo(base: Path) -> Path:
    repo = git_test_makeEmptyRepo(path=base)
    git_createUserConfig(repo)
    return repo


def git_test_makeRepoWithSingleCommit(base: Path) -> Path:
    repo = git_test_makeTestRepo(base=base)
    # Ignore .plate/ so the skill's stash dir survives `git clean -fd`.
    git_writeGitignore(repo)
    git_addFile(repo, ".gitignore")
    # add the test file
    git_addFile(repo, git_test_makeTestFile(repo, TEST_FILENAME))
    # commit both files together as the initial commit
    git_createCommit(repo, TEST_COMMIT_MESSAGE)
    return repo


def git_test_makeTestFile(repo: Path, fileName: str) -> Path:
    file = repo / fileName
    file.write_text(TEST_FILE_CONTENTS)
    return file


# ── Implemented: simulate user edits ──────────────────────────────────
def git_test_modifyTrackedFile(repo: Path, file: str, rng: random.Random) -> dict:
    path = repo / file
    path.write_text(path.read_text() + f"random-{plate_random_string(rng=rng)}\n")
    return {"action": "modify_tracked", "file": path.name}

def git_test_modifyRandomlyChosenTrackedFile(
    repo: Path,
    files: list[str],
    rng: random.Random = random,
):
    # randomly choose a file from <files> using the supplied rng so that
    # callers passing a seeded rng get deterministic behavior.
    fileName = rng.choice(files)
    return git_test_modifyTrackedFile(repo, fileName, rng=rng)

def git_test_createUntrackedFile(repo: Path, rng: random.Random) -> dict:
    name = f"new-{plate_random_string(rng=rng)}.txt"
    path = repo / name
    path.write_text(f"content-{plate_random_string(rng=rng)}\n")
    return {"action": "create_untracked", "file": name}


def git_test_setup_plate_test_repo(base: Path) -> Path:
    """Create a fresh git repo at base/repo and return its path.

    Topology:
        main:      A         (root commit)
                   \\
        <random>:   B - F1   (checked out, clean WT)

    The non-main branch name is randomized per call to mimic real-world
    variance. Tests should query it via git_getCurrentBranchName(repo) rather
    than hardcoding a value.

    Files:
        a.txt   on main,           content "A"
        b.txt   on <random branch>, content "B"
        fix.txt on <random branch>, content "F1"
    """
    repo = git_test_makeEmptyRepo(path=base)
    git_createUserConfig(repo)

    # main: commit A — also stages .gitignore so .plate/ is ignored
    # and survives `git clean -fd` during plate_trash(clean_wt=True).
    git_writeGitignore(repo)
    git_addFile(repo, ".gitignore")
    (repo / TEST_FILENAME).write_text(TEST_FILE_CONTENTS)
    git_addFile(repo, TEST_FILENAME)
    git_createCommit(repo=repo, message="A")

    # randomly-named branch off main, with B and F1 commits
    branch_name = plate_createRandomBranchName()
    git_createBranch(repo, branch_name)
    git_checkOutBranch(repo=repo, branch_name=branch_name)

    (repo / B_FILENAME).write_text(B_FILE_CONTENTS)
    git_addFile(repo, B_FILENAME)
    git_createCommit(repo=repo, message="B")

    (repo / F1_FILENAME).write_text(F1_FILE_CONTENTS)
    git_addFile(repo, F1_FILENAME)
    git_createCommit(repo=repo, message="F1")

    return repo


def git_test_setup_repo(base: Path) -> Path:
    """Create a fresh git repo at base/repo and return its path.

    Topology:
        main:      A         (root commit)
                   \\
        <random>:   B - F1   (checked out, clean WT)

    The non-main branch name is randomized per call to mimic real-world
    variance. Tests should query it via getCurrentBranchName(repo) rather
    than hardcoding a value.

    Files:
        a.txt   on main,           content "A"
        b.txt   on <random branch>, content "B"
        fix.txt on <random branch>, content "F1"
    """
    repo = git_test_makeEmptyRepo(path=base)
    git_createUserConfig(repo)

    # main: commit A — also stages .gitignore so .plate/ is ignored
    # and survives `git clean -fd` during plate_trash(clean_wt=True).
    git_writeGitignore(repo)
    git_addFile(repo, ".gitignore")
    (repo / TEST_FILENAME).write_text(TEST_FILE_CONTENTS)
    git_addFile(repo, TEST_FILENAME)
    git_createCommit(repo=repo, message="A")

    # randomly-named branch off main, with B and F1 commits
    branch_name = plate_createRandomBranchName()
    git_createBranch(repo, branch_name)
    git_checkOutBranch(repo=repo, branch_name=branch_name)

    (repo / B_FILENAME).write_text(B_FILE_CONTENTS)
    git_addFile(repo, B_FILENAME)
    git_createCommit(repo=repo, message="B")

    (repo / F1_FILENAME).write_text(F1_FILE_CONTENTS)
    git_addFile(repo, F1_FILENAME)
    git_createCommit(repo=repo, message="F1")

    return repo


def git_test_currentTimestampUtcCompact() -> str:
    """UTC ISO8601-compact timestamp for trash session-dir naming.

    Format: YYYYMMDDTHHMMSSZ (lex-sortable → chronological).
    """
    return time.strftime("%Y%m%dT%H%M%SZ", time.gmtime())
