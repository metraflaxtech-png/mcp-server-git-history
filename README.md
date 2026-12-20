# mcp-server-git-history

**MCP server (Model Context Protocol) that gives Claude Code, Cursor, and other AI coding agents read-only access to your git history: log, file history across renames, blame, line history (`git log -L`), diffs, and churn hot spots. Python, zero dependencies.**

[![Indexed on TensorBlock MCP Index](https://mcp-index.tensorblock.co/v1/servers/github-metraflaxtech-png-mcp-server-git-history-27e6ea1e/badge.svg)](https://www.tensorblock.co/mcp/servers/github-metraflaxtech-png-mcp-server-git-history-27e6ea1e)

[![CI](https://github.com/metraflaxtech-png/mcp-server-git-history/actions/workflows/ci.yml/badge.svg)](https://github.com/metraflaxtech-png/mcp-server-git-history/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)
![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-blue)
![Dependencies: none](https://img.shields.io/badge/dependencies-none-brightgreen)
![MCP](https://img.shields.io/badge/MCP-stdio%20server-8A2BE2)
[![metraflaxtech-png/mcp-server-git-history MCP server](https://glama.ai/mcp/servers/metraflaxtech-png/mcp-server-git-history/badges/score.svg)](https://glama.ai/mcp/servers/metraflaxtech-png/mcp-server-git-history)

Code tells an agent *what*. History tells it *why*. Before an agent "simplifies" a weird line, it should know that line was a bug fix three months ago. This server lets it ask: *who changed this, when, and in which commit? what did the fix look like? which files churn the most?* Every tool is read-only, with validated revisions and paths.

## Quick start (under a minute)

```bash
pipx install git+https://github.com/metraflaxtech-png/mcp-server-git-history.git
# or: uvx --from git+https://github.com/metraflaxtech-png/mcp-server-git-history.git mcp-server-git-history --help
```

**Claude Code**

```bash
claude mcp add git-history -- mcp-server-git-history serve --root .
```

**Cursor** (`.cursor/mcp.json`)

```json
{
  "mcpServers": {
    "git-history": {
      "command": "mcp-server-git-history",
      "args": ["serve", "--root", "."]
    }
  }
}
```

**Claude Desktop / other MCP clients**: the same `command` and `args`, with an absolute `--root`.

Try any tool from the terminal, no MCP client needed:

```bash
mcp-server-git-history call hot_files '{"top": 5}'
mcp-server-git-history call line_history '{"path": "src/app.py", "start_line": 40, "end_line": 52}'
```

## Tools

| Tool | What it answers |
| --- | --- |
| `git_log` | What changed recently? Filter by `path`, `author`, `since` ("2 weeks ago"), `grep` (message text), `rev` |
| `file_history` | Every commit that touched this file, **following renames** |
| `list_refs` | Branches and tags with their short SHA and committer date, newest first |
| `git_blame` | Who last changed each line, grouped into runs, optionally for a line range |
| `line_history` | Why is this code like this? Every commit that changed these lines, with the diff (`git log -L`) |
| `show_commit` | Full message, file stats, and optionally the patch of one commit |
| `git_diff` | Uncommitted changes, or the diff between two revisions; `stat_only` for a summary |
| `hot_files` | Which files change most, and by how many authors (churn), optionally since a date or under a path |
| `search_history` | When were occurrences of `text` added or removed (`git log -S`)? Set `regex: true` to find changed lines that match a pattern (`-G`), or pass `path` to narrow the search |

## Example output

From a small demo repository (two authors; `app.py` was renamed to `calc.py`):

```text
$ mcp-server-git-history call git_blame '{"path": "calc.py", "start_line": 5, "end_line": 7}'
L5  8c929b1995  2026-01-01  Ada Lovelace  feat: initial calculator
    def sub(a, b):
L6-7  e169269ae0  2026-01-05  Grace Hopper  fix: avoid negative zero in sub
        # fix: negative zero bug
        return a - b or 0

$ mcp-server-git-history call line_history '{"path": "calc.py", "start_line": 6, "end_line": 7, "max_count": 1}'
commit e169269  2026-01-05  Grace Hopper
    fix: avoid negative zero in sub

diff --git a/app.py b/app.py
--- a/app.py
+++ b/app.py
@@ -6,1 +6,2 @@
-    return a - b
+    # fix: negative zero bug
+    return a - b or 0

$ mcp-server-git-history call file_history '{"path": "calc.py"}'
5cd782a482  2026-01-12  Grace Hopper  feat: add mul
            files: calc.py
ab21c0549f  2026-01-10  Ada Lovelace  refactor: rename app.py to calc.py
            files: calc.py
e169269ae0  2026-01-05  Grace Hopper  fix: avoid negative zero in sub
            files: app.py
8c929b1995  2026-01-01  Ada Lovelace  feat: initial calculator
            files: app.py

$ mcp-server-git-history call hot_files '{}'
file       commits  authors
calc.py          2        2
app.py           2        2
README.md        1        1
```

## Safety

- **Read-only.** The server only runs `git log`, `blame`, `show`, `diff`, and `rev-parse`.
- **No shell.** git is called with argument lists and a timeout (20 s), with no pager, `--no-ext-diff`, `--no-textconv`, and `core.fsmonitor=false`, so diff drivers and fsmonitor hooks are not run.
- **Validated input.** Revisions are checked with `git rev-parse --verify` and may not start with `-` (no option injection). Paths must stay inside the repository.
- **Bounded output.** Large diffs are truncated with a note telling the agent how to narrow the request.
- **Configurable output limit.** `serve` and `call` accept `--max-output N` (default `60000`, minimum `1000`) to tune the per-result character limit.

The repository's own local git config (for example clean/smudge filter drivers used when diffing the working tree) still applies, so point `--root` at repositories you trust. Whatever the agent reads goes to your model provider, as with any tool.

## FAQ

**How do I let Claude Code see git blame and git history?**
Run `claude mcp add git-history -- mcp-server-git-history serve --root .` in your repo. Claude can then call `git_blame`, `line_history`, and the other tools on its own when it needs context.

**Can't the agent just run git in a terminal?**
If it has shell access, yes. This server is for clients without a shell, for setups where you would rather not grant one, and for compact, structured output (blame grouped into runs, renames followed, churn computed) that costs fewer tokens than raw git output.

**Does it work with GitHub, GitLab, or Bitbucket?**
It reads the local clone, so it works with any host. It never fetches or pushes.

**What git version do I need?**
git 2.30 or newer.

**Does it work with shallow clones?**
Yes, but history stops at the shallow boundary. Run `git fetch --unshallow` for full history.

**Does it work with Windsurf, Zed, VS Code, or other MCP clients?**
Any client that runs MCP servers over stdio should work. It implements `initialize`, `ping`, `tools/list`, and `tools/call` (protocol versions 2025-06-18, 2025-03-26, 2024-11-05).

## Development

```bash
python3 -m pip install -e ".[dev]"
python3 -m pytest
```

Tests build a throwaway repository with known history. CI runs on Python 3.10–3.13 (Linux) and macOS, plus a real stdio smoke test against this repository. See [CONTRIBUTING.md](CONTRIBUTING.md) and the [good first issues](https://github.com/metraflaxtech-png/mcp-server-git-history/labels/good%20first%20issue). Questions or ideas? Open a [discussion](https://github.com/metraflaxtech-png/mcp-server-git-history/discussions). Please follow the [Code of Conduct](CODE_OF_CONDUCT.md).

## Contributors

Thanks to everyone who has contributed:

- [@Abdulrehman1978](https://github.com/Abdulrehman1978) — `--max-output` for `serve` and `call`
- [@thekarannagpal](https://github.com/thekarannagpal) — an equivalent `--max-output` implementation (#7) that informed the final design
- [@thekarannagpal](https://github.com/thekarannagpal) — `list_refs` for branches and tags, and `+insertions -deletions` in `git_log`


## License

[MIT](LICENSE) © 2026 Sangram More

## Glama listing

This server is listed on [Glama](https://glama.ai/mcp/servers/metraflaxtech-png/mcp-server-git-history), where you can browse its tools, check its quality score, and try it in [MCP Inspector](https://glama.ai/mcp/inspector).

## More from metraflaxtech-png

- [llm-output-extract](https://github.com/metraflaxtech-png/llm-output-extract): extract and validate structured output from LLM replies (Markdown fences, broken JSON, XML/tool-call tags, JSON Schema checks)
- [claude-code-subagents](https://github.com/metraflaxtech-png/claude-code-subagents): ready-to-use Claude Code subagents (code-reviewer, test-writer, doc-updater, debugger, security-auditor) plus a subagent front matter linter
- [claude-code-hooks-starter](https://github.com/metraflaxtech-png/claude-code-hooks-starter): tested Claude Code hooks that block secret-file edits, auto-format after edits, and run tests on Stop
- [mcp-server-test-runner](https://github.com/metraflaxtech-png/mcp-server-test-runner): MCP server that lets AI coding agents run your tests (pytest, go test, cargo, Jest, Vitest) and get structured failures
- [mcp-server-repo-context](https://github.com/metraflaxtech-png/mcp-server-repo-context): MCP server giving Claude Code and Cursor token-budgeted repo context
- [mcp-server-docs-search](https://github.com/metraflaxtech-png/mcp-server-docs-search): MCP server that lets AI agents search your local Markdown docs
- [llm-tool-schema-lint](https://github.com/metraflaxtech-png/llm-tool-schema-lint): lint LLM function-calling and MCP tool schemas before your model sees them
- [agents-md-sync](https://github.com/metraflaxtech-png/agents-md-sync): one source for AGENTS.md, CLAUDE.md, Cursor rules, and Copilot instructions
- [agent-toolbelt](https://github.com/metraflaxtech-png/agent-toolbelt): ready-to-use skills, rules, and prompts for AI coding agents (Claude Code, Cursor, AGENTS.md)
- [prompttest](https://github.com/metraflaxtech-png/prompttest): regression-test LLM prompts with YAML suites in CI
