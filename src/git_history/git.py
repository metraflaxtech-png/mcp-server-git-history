"""Read-only wrappers around the git CLI.

Every call runs ``git`` with an argument list (never a shell), a timeout, no pager,
no external diff or textconv drivers, and validated refs and paths, so an MCP client
cannot inject options or read outside the repository.
"""

from __future__ import annotations

import os
import re
import subprocess
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

SEP = "\x1f"   # unit separator between fields
REC = "\x1e"   # record separator between commits
DEFAULT_TIMEOUT = 20.0
DEFAULT_MAX_OUTPUT_CHARS = 60_000
_SAFE_REF = re.compile(r"^[A-Za-z0-9_./@{}~^:+-]{1,200}$")


class GitError(Exception):
    """Expected, user-facing failure (not a repo, bad ref, bad path, git error)."""


@dataclass
class Commit:
    sha: str
    author: str
    email: str
    date: str      # ISO 8601 with offset
    subject: str
    files: list[str] | None = None
    insertions: int | None = None
    deletions: int | None = None


class Repo:
    def __init__(
        self,
        root: Path,
        timeout: float = DEFAULT_TIMEOUT,
        max_output: int = DEFAULT_MAX_OUTPUT_CHARS,
    ) -> None:
        if isinstance(max_output, bool) or not isinstance(max_output, int) or max_output < 1_000:
            raise GitError("max_output must be an integer of at least 1000")
        self.timeout = timeout
        self.max_output = max_output
        root = Path(root).resolve()
        if not root.is_dir():
            raise GitError(f"not a directory: {root}")
        top = self._run(["rev-parse", "--show-toplevel"], cwd=root).strip()
        self.root = Path(top).resolve()

    # -- plumbing ---------------------------------------------------------
    def _run(self, args: list[str], cwd: Path | None = None, ok_codes: tuple[int, ...] = (0,),
             *, local_only: bool = False) -> str:
        env = dict(os.environ, GIT_PAGER="cat", PAGER="cat", GIT_TERMINAL_PROMPT="0", LC_ALL="C", GIT_OPTIONAL_LOCKS="0")
        if local_only:
            # Missing objects in a partial clone must not trigger a remote fetch.
            env.update(GIT_NO_LAZY_FETCH="1", GIT_ALLOW_PROTOCOL="")
        cmd = ["git", "-c", "core.quotepath=off", "-c", "color.ui=never", "-c", "core.fsmonitor=false", "--no-pager", *args]
        try:
            proc = subprocess.run(cmd, cwd=str(cwd or self.root), capture_output=True, text=True,
                                  encoding="utf-8", errors="replace", timeout=self.timeout, env=env)
        except FileNotFoundError as exc:
            raise GitError("git is not installed or not on PATH") from exc
        except subprocess.TimeoutExpired as exc:
            raise GitError(f"git {args[0]} timed out after {self.timeout:g}s") from exc
        if proc.returncode not in ok_codes:
            msg = (proc.stderr or proc.stdout).strip().splitlines()
            raise GitError(f"git {args[0]} failed: {msg[-1] if msg else 'exit ' + str(proc.returncode)}")
        return proc.stdout

    def ref(self, ref: str, *, local_only: bool = False) -> str:
        """Validate a user-supplied revision and return its full commit sha."""
        if not isinstance(ref, str) or not _SAFE_REF.match(ref) or ref.startswith("-") or ".." in ref:
            raise GitError(f"invalid revision: {ref!r}")
        out = self._run(["rev-parse", "--verify", "--quiet", "--end-of-options", f"{ref}^{{commit}}"],
                        ok_codes=(0, 1), local_only=local_only).strip()
        if not out:
            raise GitError(f"unknown revision: {ref!r}")
        return out

    def path(self, rel: str) -> str:
        """Validate a repo-relative path (it may no longer exist on disk) and return it in POSIX form."""
        if not isinstance(rel, str) or not rel.strip() or "\x00" in rel:
            raise GitError("path must be a non-empty string")
        target = (self.root / rel).resolve()
        if target != self.root and self.root not in target.parents:
            raise GitError(f"path escapes the repository: {rel!r}")
        return target.relative_to(self.root).as_posix() or "."

    @staticmethod
    def _parse(out: str, with_files: bool = False, with_numstat: bool = False) -> list[Commit]:
        commits: list[Commit] = []
        for block in out.split(REC):
            block = block.strip("\n")
            if not block:
                continue
            head, _, rest = block.partition("\n")
            parts = head.split(SEP)
            if len(parts) < 5:
                continue
            files = None
            insertions = deletions = None
            if with_files or with_numstat:
                files = []
                if with_numstat:
                    insertions = deletions = 0
                for line in rest.splitlines():
                    if not line.strip():
                        continue
                    if with_numstat:
                        fields = line.split("\t")
                        if len(fields) >= 3:
                            added, deleted, name = fields[0], fields[1], "\t".join(fields[2:])
                            files.append(name)
                            if added.isdigit():
                                insertions += int(added)
                            if deleted.isdigit():
                                deletions += int(deleted)
                            continue
                    files.append(line)
            commits.append(Commit(parts[0], parts[1], parts[2], parts[3], parts[4], files, insertions, deletions))
        return commits

    _FMT = f"--format={REC}%H{SEP}%an{SEP}%ae{SEP}%aI{SEP}%s"

    # -- tools --------------------------------------------------------------
    def log(self, max_count: int = 20, path: str | None = None, author: str | None = None,
            since: str | None = None, grep: str | None = None, rev: str | None = None) -> list[Commit]:
        args = ["log", self._FMT, "--numstat", f"--max-count={_clamp(max_count, 1, 200)}"]
        if author:
            args.append(f"--author={author}")
        if since:
            args.append(f"--since={since}")
        if grep:
            args += [f"--grep={grep}", "--regexp-ignore-case"]
        args += ["--end-of-options", self.ref(rev) if rev else "HEAD"]
        if path:
            args += ["--", self.path(path)]
        return self._parse(self._run(args), with_files=True, with_numstat=True)

    def file_history(self, path: str, max_count: int = 20) -> list[Commit]:
        """Commits that touched a file, following renames."""
        p = self.path(path)
        out = self._run(["log", self._FMT, "--name-only", "--follow", f"--max-count={_clamp(max_count, 1, 200)}", "--end-of-options", "HEAD", "--", p])
        commits = self._parse(out, with_files=True)
        if not commits:
            raise GitError(f"no history for {p!r} (never committed?)")
        return commits

    def refs(self, kind: str = "all") -> list[tuple[str, str, str]]:
        """Branches and tags as (name, short commit sha, committer date), newest first."""
        if kind not in ("branches", "tags", "all"):
            raise GitError(f"kind must be branches, tags or all, got {kind!r}")
        prefixes = {
            "branches": ["refs/heads"],
            "tags": ["refs/tags"],
            "all": ["refs/heads", "refs/tags"],
        }[kind]
        fmt = (
            "--format=%(refname:short)" + SEP + "%(objectname:short)" + SEP
            + "%(committerdate:iso-strict)" + SEP + "%(*objectname:short)" + SEP
            + "%(*committerdate:iso-strict)"
        )
        rows: list[tuple[str, str, str]] = []
        for line in self._run(["for-each-ref", fmt, *prefixes]).splitlines():
            parts = line.split(SEP)
            if len(parts) != 5:
                continue
            name, sha, date, peeled_sha, peeled_date = parts
            # Annotated tags point at a tag object, so prefer the peeled commit.
            rows.append((name, peeled_sha or sha, peeled_date or date or "?"))
        rows.sort(key=lambda row: row[2], reverse=True)
        return rows

    def blame(self, path: str, start_line: int | None = None, end_line: int | None = None, rev: str | None = None) -> list[dict]:
        """Blame grouped into runs of consecutive lines from the same commit."""
        p = self.path(path)
        args = ["blame", "--porcelain", "--no-textconv"]
        if start_line or end_line:
            s = _clamp(start_line or 1, 1, 10**7)
            e = _clamp(end_line or s, s, 10**7)
            args += ["-L", f"{s},{e}"]
        # ref() returns a validated 40-char sha, so it cannot be parsed as an option
        # (git blame mis-handles --end-of-options in some versions).
        args += [self.ref(rev or "HEAD"), "--", p]
        out = self._run(args)
        info: dict[str, dict] = {}
        lines: list[tuple[str, int, str]] = []
        cur = None
        for ln in out.splitlines():
            if ln.startswith("\t"):
                lines.append((cur["sha"], cur["line"], ln[1:]))
                continue
            parts = ln.split(" ")
            if len(parts) >= 3 and re.fullmatch(r"[0-9a-f]{40}", parts[0]):
                cur = {"sha": parts[0], "line": int(parts[2])}
                info.setdefault(parts[0], {})
            elif cur is not None:
                key, _, val = ln.partition(" ")
                if key in ("author", "author-mail", "author-time", "summary"):
                    info[cur["sha"]][key] = val
        runs: list[dict] = []
        for sha, lineno, text in lines:
            if runs and runs[-1]["sha"] == sha and runs[-1]["end"] == lineno - 1:
                runs[-1]["end"] = lineno
                runs[-1]["text"].append(text)
            else:
                meta = info.get(sha, {})
                runs.append({"sha": sha, "start": lineno, "end": lineno, "text": [text],
                             "author": meta.get("author", "?"), "time": int(meta.get("author-time", "0") or 0),
                             "summary": meta.get("summary", "")})
        return runs

    def line_history(self, path: str, start_line: int, end_line: int, max_count: int = 10) -> str:
        """`git log -L`: how a range of lines evolved, newest first, with the patch for each change."""
        p = self.path(path)
        s = _clamp(start_line, 1, 10**7)
        e = _clamp(end_line, s, 10**7)
        out = self._run(["log", f"-L{s},{e}:{p}", f"--max-count={_clamp(max_count, 1, 50)}", "--no-ext-diff", "--no-textconv",
                         "--format=commit %h  %as  %an%n    %s"])
        return _truncate(out, self.max_output)

    def show(self, rev: str, patch: bool = True, path: str | None = None) -> str:
        args = ["show", "--no-ext-diff", "--no-textconv", "--stat", "--format=commit %H%nAuthor: %an <%ae>%nDate:   %aI%n%n%B"]
        if patch:
            args.append("--patch")
        args += ["--end-of-options", self.ref(rev)]
        if path:
            args += ["--", self.path(path)]
        return _truncate(self._run(args), self.max_output)

    def diff(self, base: str | None = None, head: str | None = None, path: str | None = None, stat_only: bool = False) -> str:
        """Diff base..head; head omitted = working tree; base omitted = HEAD (uncommitted changes)."""
        args = ["diff", "--no-ext-diff", "--no-textconv", "--no-color"]
        args.append("--stat" if stat_only else "--patch-with-stat")
        args += ["--end-of-options", self.ref(base or "HEAD")]
        if head:
            args.append(self.ref(head))
        if path:
            args += ["--", self.path(path)]
        out = self._run(args)
        return _truncate(out, self.max_output) if out.strip() else "(no differences)"

    def diff_stat(self, base: str, head: str) -> str:
        """Return Git's per-file insertions and deletions between two commits, without patches."""
        base_sha = self.ref(base, local_only=True)
        head_sha = self.ref(head, local_only=True)
        out = self._run(["diff", "--numstat", "--find-renames", "--no-ext-diff", "--no-textconv",
                         "--no-color", "--end-of-options", base_sha, head_sha, "--"], local_only=True)
        return _truncate(out, self.max_output, hint="compare closer revisions") if out.strip() else "(no differences)"

    def hot_files(self, max_commits: int = 300, since: str | None = None, top: int = 15, path: str | None = None) -> list[tuple[str, int, int]]:
        """Files changed most often: (path, commits touching it, distinct authors)."""
        args = ["log", f"--format={REC}%an", "--name-only", f"--max-count={_clamp(max_commits, 1, 5000)}", "--no-merges"]
        if since:
            args.append(f"--since={since}")
        args += ["--end-of-options", "HEAD"]
        if path:
            args += ["--", self.path(path)]
        counts: Counter = Counter()
        authors: dict[str, set] = {}
        for block in self._run(args).split(REC):
            lines = [ln for ln in block.splitlines() if ln.strip()]
            if not lines:
                continue
            who, files = lines[0], set(lines[1:])
            for f in files:
                counts[f] += 1
                authors.setdefault(f, set()).add(who)
        return [(f, n, len(authors[f])) for f, n in counts.most_common(_clamp(top, 1, 100))]


def _clamp(v, lo: int, hi: int) -> int:
    try:
        v = int(v)
    except (TypeError, ValueError) as exc:
        raise GitError(f"expected an integer, got {v!r}") from exc
    return max(lo, min(hi, v))


def _truncate(text: str, limit: int = DEFAULT_MAX_OUTPUT_CHARS,
              *, hint: str = "narrow with path, a line range, or stat_only") -> str:
    if len(text) <= limit:
        return text
    return text[:limit] + f"\n… [truncated {len(text) - limit} characters; {hint}]"
