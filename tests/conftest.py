import os
import subprocess
from pathlib import Path

import pytest


def git(repo: Path, *args: str, date: str | None = None, author: str = "Ada Lovelace", email: str = "ada@example.com") -> str:
    env = dict(os.environ, GIT_AUTHOR_NAME=author, GIT_AUTHOR_EMAIL=email, GIT_COMMITTER_NAME=author,
               GIT_COMMITTER_EMAIL=email, GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1")
    if date:
        env.update(GIT_AUTHOR_DATE=date, GIT_COMMITTER_DATE=date)
    return subprocess.run(["git", *args], cwd=repo, env=env, check=True, capture_output=True, text=True).stdout


@pytest.fixture()
def repo(tmp_path: Path) -> Path:
    """A small repo with history: 4 commits, 2 authors, a rename, and a later line edit."""
    r = tmp_path / "proj"
    r.mkdir()
    git(r, "init", "-q", "-b", "main")
    (r / "app.py").write_text("def add(a, b):\n    return a + b\n\n\ndef sub(a, b):\n    return a - b\n")
    (r / "README.md").write_text("# Proj\n")
    git(r, "add", ".")
    git(r, "commit", "-q", "-m", "feat: initial calculator", date="2026-01-01T10:00:00+00:00")
    (r / "app.py").write_text("def add(a, b):\n    return a + b\n\n\ndef sub(a, b):\n    # fix: negative zero bug\n    return a - b or 0\n")
    git(r, "commit", "-q", "-am", "fix: avoid negative zero in sub", date="2026-01-05T10:00:00+00:00", author="Grace Hopper", email="grace@example.com")
    git(r, "mv", "app.py", "calc.py")
    git(r, "commit", "-q", "-m", "refactor: rename app.py to calc.py", date="2026-01-10T10:00:00+00:00")
    (r / "calc.py").write_text((r / "calc.py").read_text() + "\n\ndef mul(a, b):\n    return a * b\n")
    git(r, "commit", "-q", "-am", "feat: add mul", date="2026-01-12T10:00:00+00:00", author="Grace Hopper", email="grace@example.com")
    git(r, "branch", "feature/list-refs")
    git(r, "tag", "v1.0")
    return r
