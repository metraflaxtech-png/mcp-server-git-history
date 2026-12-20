import io
import json
import subprocess
import sys

from conftest import git

from git_history.cli import main
from git_history.git import Repo
from git_history.server import TOOLS, handle, serve


def call(repo, name, args):
    return handle(Repo(repo), {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": name, "arguments": args}})["result"]


def test_tools_list_and_initialize(repo):
    r = Repo(repo)
    init = handle(r, {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2024-11-05"}})
    assert init["result"]["protocolVersion"] == "2024-11-05"
    names = [t["name"] for t in handle(r, {"jsonrpc": "2.0", "id": 2, "method": "tools/list"})["result"]["tools"]]
    assert names == ["git_log", "file_history", "list_refs", "git_blame", "line_history", "show_commit", "git_diff", "hot_files"]
    for t in TOOLS:  # every parameter documented, so models fill them correctly
        for prop in t["inputSchema"]["properties"].values():
            assert prop.get("description")


def test_each_tool_returns_text(repo):
    recent = call(repo, "git_log", {"max_count": 2})["content"][0]["text"]
    assert "feat: add mul" in recent and "(+4 -0)" in recent
    assert "files: calc.py" in call(repo, "git_log", {"max_count": 1})["content"][0]["text"]
    assert "feat: initial calculator" in call(repo, "file_history", {"path": "calc.py"})["content"][0]["text"]
    blame = call(repo, "git_blame", {"path": "calc.py", "start_line": 6, "end_line": 7})["content"][0]["text"]
    assert blame.startswith("L6-7  ") and "Grace Hopper" in blame
    assert "negative zero" in call(repo, "line_history", {"path": "calc.py", "start_line": 6, "end_line": 7})["content"][0]["text"]
    assert "commit " in call(repo, "show_commit", {"rev": "HEAD", "patch": False})["content"][0]["text"]
    assert call(repo, "git_diff", {})["content"][0]["text"] == "(no differences)"
    hot = call(repo, "hot_files", {"top": 3})["content"][0]["text"]
    assert hot.splitlines()[0].startswith("file") and "calc.py" in hot


def test_git_log_can_exclude_merges(repo):
    git(repo, "switch", "-c", "topic")
    git(repo, "commit", "--allow-empty", "-m", "topic change", date="2026-01-13T10:00:00+00:00")
    git(repo, "switch", "main")
    git(repo, "merge", "--no-ff", "-m", "merge topic", "topic", date="2026-01-14T10:00:00+00:00")

    default = call(repo, "git_log", {"max_count": 1})["content"][0]["text"]
    included = call(repo, "git_log", {"max_count": 1, "no_merges": False})["content"][0]["text"]
    filtered = call(repo, "git_log", {"max_count": 1, "no_merges": True})["content"][0]["text"]
    assert "merge topic" in default
    assert included == default
    assert "merge topic" not in filtered
    assert "topic change" in filtered


def test_list_refs_tool(repo):
    all_refs = call(repo, "list_refs", {})["content"][0]["text"]
    assert "main" in all_refs and "feature/list-refs" in all_refs and "v1.0" in all_refs
    branches = call(repo, "list_refs", {"kind": "branches"})["content"][0]["text"]
    assert "feature/list-refs" in branches and "v1.0" not in branches
    tags = call(repo, "list_refs", {"kind": "tags"})["content"][0]["text"]
    assert "v1.0" in tags and "main" not in tags


def test_errors_are_tool_results(repo):
    assert call(repo, "show_commit", {"rev": "--output=/tmp/pwn"})["isError"] is True
    assert call(repo, "git_blame", {"path": "../../etc/passwd"})["isError"] is True
    assert call(repo, "file_history", {})["isError"] is True
    r = Repo(repo)
    assert handle(r, {"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "rm"}})["error"]["code"] == -32602
    assert handle(r, {"jsonrpc": "2.0", "id": 4, "method": "tools/call", "params": {"name": "git_log", "arguments": []}})["error"]["code"] == -32602
    assert handle(r, {"jsonrpc": "2.0", "id": 5, "method": "nope"})["error"]["code"] == -32601
    assert handle(r, {"jsonrpc": "2.0", "method": "notifications/initialized"}) is None


def test_serve_parse_error(repo):
    out = io.StringIO()
    serve(Repo(repo), io.StringIO('{bad\n{"jsonrpc":"2.0","id":7,"method":"ping"}\n'), out)
    rows = [json.loads(x) for x in out.getvalue().splitlines()]
    assert rows[0]["error"]["code"] == -32700 and rows[1] == {"jsonrpc": "2.0", "id": 7, "result": {}}


def test_cli_call(repo, capsys):
    assert main(["call", "git_log", '{"max_count": 1}', "--root", str(repo)]) == 0
    assert "feat: add mul" in capsys.readouterr().out
    assert main(["call", "show_commit", '{"rev": "nope"}', "--root", str(repo)]) == 1
    assert main(["call", "git_log", "[1]", "--root", str(repo)]) == 2
    assert main(["call", "git_log", "--root", str(repo.parent)]) == 2


def test_cli_max_output_applies_to_call_and_serve(repo, monkeypatch, capsys):
    captured = []

    def fake_serve(r):
        captured.append(r.max_output)

    monkeypatch.setattr("git_history.cli.serve", fake_serve)
    assert main(["serve", "--root", str(repo), "--max-output", "1200"]) == 0
    assert captured == [1200]

    monkeypatch.chdir(repo)
    assert main([]) == 0
    assert captured == [1200, 60_000]

    (repo / "large.txt").write_text("x" * 2_000)
    git(repo, "add", "large.txt")
    git(repo, "commit", "-q", "-m", "add large file")
    assert main(
        ["call", "show_commit", '{"rev": "HEAD"}', "--root", str(repo), "--max-output", "1000"]
    ) == 0
    assert "[truncated " in capsys.readouterr().out


def test_cli_rejects_max_output_below_minimum(repo):
    import pytest

    with pytest.raises(SystemExit):
        main(["call", "git_log", "{}", "--root", str(repo), "--max-output", "999"])


def test_stdio_subprocess(repo):
    msgs = [{"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}},
            {"jsonrpc": "2.0", "method": "notifications/initialized"},
            {"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": "hot_files", "arguments": {}}}]
    proc = subprocess.run([sys.executable, "-m", "git_history", "serve", "--root", str(repo)],
                          input="\n".join(json.dumps(m) for m in msgs) + "\n", capture_output=True, text=True, timeout=60)
    rows = [json.loads(x) for x in proc.stdout.splitlines()]
    assert [r["id"] for r in rows] == [1, 2] and "calc.py" in rows[1]["result"]["content"][0]["text"]
