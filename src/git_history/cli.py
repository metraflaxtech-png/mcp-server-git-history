"""Command line: run the MCP server, or call any tool from the terminal."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from . import __version__
from .git import DEFAULT_TIMEOUT, MAX_OUTPUT_CHARS, GitError, Repo
from .server import TOOLS, call_tool, serve


def _positive_int(value: str) -> int:
    try:
        n = int(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError("must be an integer") from exc
    if n < 1000:
        raise argparse.ArgumentTypeError("must be >= 1000")
    return n


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="mcp-server-git-history", description="Read-only git history tools (log, blame, line history, diffs, churn) for AI coding agents over MCP.")
    p.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    sub = p.add_subparsers(dest="command")
    s = sub.add_parser("serve", help="Run the MCP server on stdio (default)")
    s.add_argument("--root", default=".", help="Any directory inside the git repository (default: current directory)")
    s.add_argument("--max-output", type=_positive_int, default=MAX_OUTPUT_CHARS, help=f"Maximum characters of tool output before truncation (default: {MAX_OUTPUT_CHARS}, minimum: 1000)")
    c = sub.add_parser("call", help="Call one tool from the terminal, e.g.: call hot_files '{\"top\": 5}'")
    c.add_argument("tool", choices=[t["name"] for t in TOOLS])
    c.add_argument("arguments", nargs="?", default="{}", help="JSON object of tool arguments")
    c.add_argument("--root", default=".")
    c.add_argument("--max-output", type=_positive_int, default=MAX_OUTPUT_CHARS, help=f"Maximum characters of tool output before truncation (default: {MAX_OUTPUT_CHARS}, minimum: 1000)")
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        repo = Repo(Path(getattr(args, "root", ".")), max_output=getattr(args, "max_output", MAX_OUTPUT_CHARS))
    except GitError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    if args.command == "call":
        try:
            tool_args = json.loads(args.arguments)
            if not isinstance(tool_args, dict):
                raise ValueError
        except ValueError:
            print("error: arguments must be a JSON object", file=sys.stderr)
            return 2
        result = call_tool(repo, args.tool, tool_args)
        text = result["content"][0]["text"]
        print(text, file=sys.stderr if result["isError"] else sys.stdout)
        return 1 if result["isError"] else 0
    print(f"mcp-server-git-history: serving {repo.root}", file=sys.stderr)
    serve(repo)
    return 0
