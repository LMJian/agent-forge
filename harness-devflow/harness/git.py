"""Git operations use argument vectors and the explicit consumer checkout."""
from __future__ import annotations

import hashlib
import os
import stat
from pathlib import Path
import subprocess

from .model import HarnessError, require


EXCLUDES = (":(exclude).harness/runs/**", ":(exclude).harness/worktrees/**")


def content_fingerprint(root: Path) -> str:
    """Actual working bytes, names and executable bits, independent of index/HEAD.

    Submodules are deliberately unsupported for reusable evidence: their checked-out
    dependencies need a separate recursive contract. Delivery still uses fingerprint().
    """
    tracked = git(root, "ls-files", "--stage", "-z", "--", ".", *EXCLUDES)
    require(not any(entry.startswith("160000 ") for entry in tracked.split("\0")),
            "Check reuse does not support submodules")
    names = git(root, "ls-files", "--cached", "--others", "--exclude-standard", "-z", "--", ".", *EXCLUDES, strip=False)
    value = hashlib.sha256()
    for name in sorted(set(names.split("\0")) - {""}):
        path = root / name
        try:
            mode = path.lstat().st_mode
        except (FileNotFoundError, NotADirectoryError):
            continue  # A deleted tracked file and its committed deletion have identical inputs.
        value.update(name.encode("utf-8", errors="surrogateescape") + b"\0")
        if stat.S_ISLNK(mode):
            value.update(b"link\0" + os.fsencode(os.readlink(path)) + b"\0")
        else:
            require(stat.S_ISREG(mode), f"Unsupported check input: {name}")
            value.update(b"exec\0" if mode & 0o111 else b"file\0")
            content = hashlib.sha256()
            with path.open("rb") as stream:
                for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                    content.update(chunk)
            value.update(content.digest())
    return value.hexdigest()


def git(root: Path, *args: str, check: bool = True, strip: bool = True) -> str:
    try:
        result = subprocess.run(["git", "-C", str(root), *args], capture_output=True, timeout=60)
    except (OSError, subprocess.TimeoutExpired) as error:
        raise HarnessError(f"Git failed: {error}") from error
    if check and result.returncode:
        raise HarnessError(f"git {' '.join(args[:3])}: {result.stderr.decode(errors='replace').strip()}")
    # Text-mode subprocesses translate CR in NUL-delimited paths into LF.
    output = result.stdout.decode("utf-8", errors="surrogateescape")
    return output.strip() if check and strip else output


def repo_root(path: Path) -> Path:
    return Path(git(path.resolve(), "rev-parse", "--show-toplevel")).resolve()


def branch(root: Path) -> str | None:
    # --short may return heads/<branch> when a tag shares the branch name.
    ref = git(root, "symbolic-ref", "--quiet", "HEAD", check=False).strip()
    return ref.removeprefix("refs/heads/") or None


def common_dir(root: Path) -> str:
    return str((root / git(root, "rev-parse", "--git-common-dir")).resolve())


def checkout_identity(root: Path) -> tuple[str | None, str]:
    """Read both task ownership fields in one Git process, freshly on each load."""
    output = git(root, "rev-parse", "--git-common-dir", "--symbolic-full-name", "--verify", "HEAD", strip=False)
    # A directory may contain newlines. Git ref names cannot.
    directory, _, ref = output.removesuffix("\n").rpartition("\n")
    require(directory and (ref == "HEAD" or ref.startswith("refs/heads/")), "Cannot verify checkout identity")
    return (None if ref == "HEAD" else ref.removeprefix("refs/heads/")), str((root / directory).resolve())


def head(root: Path) -> str:
    return git(root, "rev-parse", "--verify", "HEAD")


def clean(root: Path) -> bool:
    return not git(root, "status", "--porcelain", "--untracked-files=all", "--", ".", *EXCLUDES)


def fingerprint(root: Path) -> str:
    """Include HEAD, unstaged/staged bytes, untracked bytes, names and modes."""
    value = hashlib.sha256(head(root).encode())
    # A working copy can undo an index edit. Record staged paths, modes and
    # full blob IDs separately without generating a second binary patch.
    staged = git(root, "diff-index", "--cached", "--no-renames", "--no-abbrev", "-z",
                 "HEAD", "--", ".", *EXCLUDES, strip=False)
    value.update(staged.encode("utf-8", errors="surrogateescape"))
    diff = git(root, "diff", "--no-ext-diff", "--no-textconv", "--binary", "HEAD", "--", ".", *EXCLUDES, strip=False)
    value.update(diff.encode("utf-8", errors="surrogateescape"))
    files = git(root, "ls-files", "--others", "--exclude-standard", "-z", "--", ".", *EXCLUDES, strip=False)
    for name in sorted(files.split("\0")):
        if not name:
            continue
        path = root / name
        value.update(name.encode("utf-8", errors="surrogateescape") + b"\0")
        if path.is_symlink():
            value.update(os.readlink(path).encode("utf-8", errors="surrogateescape"))
        elif path.is_file():
            value.update(str(path.stat().st_mode).encode())
            with path.open("rb") as stream:
                for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                    value.update(chunk)
    return value.hexdigest()


def is_ancestor(root: Path, older: str, newer: str = "HEAD") -> bool:
    result = subprocess.run(["git", "-C", str(root), "merge-base", "--is-ancestor", older, newer],
                            capture_output=True, timeout=60)
    require(result.returncode in (0, 1), "Could not verify Git ancestry")
    return result.returncode == 0
