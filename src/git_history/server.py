"""Minimal Model Context Protocol server over stdio (newline-delimited JSON-RPC 2.0). No dependencies."""

from __future__ import annotations

import json
import sys
from datetime import datetime, timezone
from typing import IO, Any

from . import __version__
from .git import Commit, GitError, Repo

SUPPORTED_PROTOCOLS = ["2025-06-18", "2025-03-26", "2024-11-05"]

_PATH = {"type": "string", "description": "File or directory path relative to the repository root"}
_MAX = {"type": "integer", "minimum": 1, "maximum": 200, "description": "Maximum commits to return (default 20)"}
_REV = {"type": "string", "description": "Commit, branch or tag (default HEAD)"}

TOOLS: list[dict[str, Any]] = [
    {"name": "git_log",
     "description": "List recent commits (sha, date, author, subject, files changed). Filter by path, author, date or message text. Use to see what changed recently or find the commit that introduced something.",
     "inputSchema": {"type": "object", "properties": {
         "path": _PATH, "max_count": _MAX, "rev": _REV,
         "author": {"type": "string", "description": "Author name or email substring"},
         "since": {"type": "string", "description": "Only commits after this date, e.g. '2 weeks ago' or '2026-01-01'"},
         "grep": {"type": "string", "description": "Only commits whose message contains this text (case-insensitive)"}}}},
    {"name": "file_history",
     "description": "Commits that changed one file, following renames. Use before editing a file to learn why it looks the way it does.",
     "inputSchema": {"type": "object", "properties": {"path": _PATH, "max_count": _MAX}, "required": ["path"]}},
    {"name": "list_refs",
     "description": "List branches and tags with their short commit SHA and committer date, newest first. Use to find a revision before calling git_diff or git_log.",
     "inputSchema": {"type": "object", "properties": {
         "kind": {"type": "string", "enum": ["branches", "tags", "all"], "description": "Which refs to list: branches, tags, or all (default: all)"}}}},
    {"name": "git_blame",
     "description": "Who last changed each line of a file and in which commit, grouped into runs of lines. Optionally limit to a line range.",
     "inputSchema": {"type": "object", "properties": {
         "path": _PATH, "rev": _REV,
         "start_line": {"type": "integer", "minimum": 1, "description": "First line (1-based)"},
         "end_line": {"type": "integer", "minimum": 1, "description": "Last line (inclusive)"}}, "required": ["path"]}},
    {"name": "line_history",
     "description": "The full history of a range of lines (git log -L): every commit that changed them, with the diff. Answers 'why is this code like this?'.",
     "inputSchema": {"type": "object", "properties": {
         "path": _PATH,
         "start_line": {"type": "integer", "minimum": 1, "description": "First line (1-based)"},
         "end_line": {"type": "integer", "minimum": 1, "description": "Last line (inclusive)"},
         "max_count": {"type": "integer", "minimum": 1, "maximum": 50, "description": "Maximum commits (default 10)"}},
         "required": ["path", "start_line", "end_line"]}},
    {"name": "show_commit",
     "description": "Full message, changed-file stats and (optionally) the patch of one commit.",
     "inputSchema": {"type": "object", "properties": {
         "rev": {"type": "string", "description": "Commit sha, branch or tag"},
         "patch": {"type": "boolean", "description": "Include the diff (default true)"},
         "path": {"type": "string", "description": "Only show changes to this path"}}, "required": ["rev"]}},
    {"name": "git_diff",
     "description": "Diff between two revisions, or uncommitted changes against HEAD when no revisions are given.",
     "inputSchema": {"type": "object", "properties": {
         "base": {"type": "string", "description": "Base revision (default HEAD)"},
         "head": {"type": "string", "description": "Head revision (default: the working tree)"},
         "path": {"type": "string", "description": "Only diff this path"},
         "stat_only": {"type": "boolean", "description": "Only show changed files and line counts"}}}},
    {"name": "hot_files",
     "description": "Files changed most often (churn) and by how many authors. Use to find risky or central code before a refactor.",
     "inputSchema": {"type": "object", "properties": {
         "since": {"type": "string", "description": "Only count commits after this date, e.g. '3 months ago'"},
         "path": {"type": "string", "description": "Only count files under this path"},
         "top": {"type": "integer", "minimum": 1, "maximum": 100, "description": "Number of files to return (default 15)"},
         "max_commits": {"type": "integer", "minimum": 1, "maximum": 5000, "description": "How many recent commits to scan (default 300)"}}}},
    {"name": "search_history",
     "description": "Find commits that added or removed occurrences of text, or changed lines matching a regular expression.",
     "inputSchema": {"type": "object", "properties": {
         "text": {"type": "string", "minLength": 1, "description": "Literal text or regular expression to find in historical changes"},
         "regex": {"type": "boolean", "description": "Match changed lines by regular expression instead of counting literal occurrences (default false)"},
         "path": _PATH, "max_count": _MAX}, "required": ["text"]}},
]


def _text(value: str, is_error: bool = False) -> dict[str, Any]:
    return {"content": [{"type": "text", "text": value}], "isError": is_error}


def format_commits(commits: list[Commit]) -> str:
    if not commits:
        return "No commits found."
    out = []
    for c in commits:
        line = f"{c.sha[:10]}  {c.date[:10]}  {c.author}  {c.subject}"
        if c.insertions is not None and c.deletions is not None:
            line += f" (+{c.insertions} -{c.deletions})"
        if c.files:
            shown = ", ".join(c.files[:8]) + (f" (+{len(c.files) - 8} more)" if len(c.files) > 8 else "")
            line += f"\n            files: {shown}"
        out.append(line)
    return "\n".join(out)


def call_tool(repo: Repo, name: str, a: dict[str, Any]) -> dict[str, Any]:
    try:
        if name == "git_log":
            return _text(format_commits(repo.log(a.get("max_count", 20), a.get("path"), a.get("author"), a.get("since"), a.get("grep"), a.get("rev"))))
        if name == "search_history":
            return _text(format_commits(repo.pickaxe(a["text"], a.get("regex", False), a.get("path"), a.get("max_count", 20))))
        if name == "file_history":
            return _text(format_commits(repo.file_history(a["path"], a.get("max_count", 20))))
        if name == "list_refs":
            rows = repo.refs(a.get("kind", "all"))
            if not rows:
                return _text("No refs found.")
            width = max(len(name) for name, _, _ in rows)
            lines = [f"{'ref'.ljust(width)}  sha        date"]
            lines += [f"{name.ljust(width)}  {sha}  {date[:10]}" for name, sha, date in rows]
            return _text("\n".join(lines))
        if name == "git_blame":
            runs = repo.blame(a["path"], a.get("start_line"), a.get("end_line"), a.get("rev"))
            parts = []
            for r in runs:
                when = datetime.fromtimestamp(r["time"], timezone.utc).strftime("%Y-%m-%d") if r["time"] else "?"
                span = f"L{r['start']}" if r["start"] == r["end"] else f"L{r['start']}-{r['end']}"
                parts.append(f"{span}  {r['sha'][:10]}  {when}  {r['author']}  {r['summary']}")
                parts.extend(f"    {t}" for t in r["text"][:6])
                if len(r["text"]) > 6:
                    parts.append(f"    … {len(r['text']) - 6} more lines")
            return _text("\n".join(parts) or "(empty file)")
        if name == "line_history":
            return _text(repo.line_history(a["path"], a["start_line"], a["end_line"], a.get("max_count", 10)))
        if name == "show_commit":
            return _text(repo.show(a["rev"], bool(a.get("patch", True)), a.get("path")))
        if name == "git_diff":
            return _text(repo.diff(a.get("base"), a.get("head"), a.get("path"), bool(a.get("stat_only", False))))
        if name == "hot_files":
            rows = repo.hot_files(a.get("max_commits", 300), a.get("since"), a.get("top", 15), a.get("path"))
            if not rows:
                return _text("No commits in range.")
            width = max(len(f) for f, _, _ in rows)
            lines = [f"{'file'.ljust(width)}  commits  authors"] + [f"{f.ljust(width)}  {n:>7}  {au:>7}" for f, n, au in rows]
            return _text("\n".join(lines))
    except KeyError as exc:
        return _text(f"missing required argument: {exc.args[0]}", True)
    except GitError as exc:
        return _text(str(exc), True)
    return _text(f"unknown tool: {name}", True)


def handle(repo: Repo, message: dict[str, Any]) -> dict[str, Any] | None:
    method = message.get("method")
    msg_id = message.get("id")
    params = message.get("params") or {}
    if msg_id is None:
        return None

    def ok(result: Any) -> dict[str, Any]:
        return {"jsonrpc": "2.0", "id": msg_id, "result": result}

    def err(code: int, text: str) -> dict[str, Any]:
        return {"jsonrpc": "2.0", "id": msg_id, "error": {"code": code, "message": text}}

    if method == "initialize":
        asked = params.get("protocolVersion")
        return ok({"protocolVersion": asked if asked in SUPPORTED_PROTOCOLS else SUPPORTED_PROTOCOLS[0],
                   "capabilities": {"tools": {"listChanged": False}},
                   "serverInfo": {"name": "mcp-server-git-history", "version": __version__}})
    if method == "ping":
        return ok({})
    if method == "tools/list":
        return ok({"tools": TOOLS})
    if method == "tools/call":
        name = params.get("name")
        if not any(t["name"] == name for t in TOOLS):
            return err(-32602, f"unknown tool: {name}")
        args = params.get("arguments")
        args = {} if args is None else args
        if not isinstance(args, dict):
            return err(-32602, "arguments must be an object")
        return ok(call_tool(repo, name, args))
    return err(-32601, f"method not found: {method}")


def serve(repo: Repo, stdin: IO[str] = sys.stdin, stdout: IO[str] = sys.stdout) -> None:
    for line in stdin:
        line = line.strip()
        if not line:
            continue
        try:
            message = json.loads(line)
            if not isinstance(message, dict):
                raise ValueError("not an object")
        except ValueError:
            reply: dict[str, Any] | None = {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "parse error"}}
        else:
            reply = handle(repo, message)
        if reply is not None:
            stdout.write(json.dumps(reply, separators=(",", ":")) + "\n")
            stdout.flush()
