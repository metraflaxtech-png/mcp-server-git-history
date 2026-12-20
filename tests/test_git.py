import pytest
from conftest import git

from git_history.git import GitError, Repo


def test_not_a_repo(tmp_path):
    with pytest.raises(GitError):
        Repo(tmp_path)
    with pytest.raises(GitError):
        Repo(tmp_path / "missing")


def test_root_is_toplevel_from_subdir(repo):
    (repo / "sub").mkdir()
    assert Repo(repo / "sub").root == repo.resolve()


def test_log_basic_and_filters(repo):
    r = Repo(repo)
    subjects = [c.subject for c in r.log()]
    assert subjects == ["feat: add mul", "refactor: rename app.py to calc.py", "fix: avoid negative zero in sub", "feat: initial calculator"]
    assert [c.subject for c in r.log(author="grace")] == ["feat: add mul", "fix: avoid negative zero in sub"]
    assert [c.subject for c in r.log(grep="NEGATIVE")] == ["fix: avoid negative zero in sub"]
    assert len(r.log(max_count=1)) == 1
    assert [c.subject for c in r.log(since="2026-01-09")] == ["feat: add mul", "refactor: rename app.py to calc.py"]
    first = r.log()[-1]
    assert set(first.files) == {"app.py", "README.md"} and first.date.startswith("2026-01-01")


def test_log_reports_insertions_and_deletions(repo):
    commit = next(c for c in Repo(repo).log() if c.subject == "feat: add mul")
    assert (commit.insertions, commit.deletions) == (4, 0)
    assert commit.files == ["calc.py"]


def test_file_history_follows_renames(repo):
    hist = Repo(repo).file_history("calc.py")
    assert [c.subject for c in hist][-1] == "feat: initial calculator"
    assert len(hist) == 4 - 0  # every commit touched app.py/calc.py
    with pytest.raises(GitError):
        Repo(repo).file_history("never.py")


def test_refs_lists_branches_and_tags(repo):
    r = Repo(repo)
    all_refs = r.refs()
    names = {name for name, _, _ in all_refs}
    assert {"main", "feature/list-refs", "v1.0"} <= names
    assert all(len(sha) >= 7 and date for _, sha, date in all_refs)

    branches = {name for name, _, _ in r.refs("branches")}
    tags = {name for name, _, _ in r.refs("tags")}
    assert "feature/list-refs" in branches and "v1.0" not in branches
    assert "v1.0" in tags and "main" not in tags

    with pytest.raises(GitError):
        r.refs("nope")


def test_blame_runs_and_range(repo):
    runs = Repo(repo).blame("calc.py")
    by_summary = {r["summary"] for r in runs}
    assert {"feat: initial calculator", "fix: avoid negative zero in sub", "feat: add mul"} <= by_summary
    fix = next(r for r in runs if r["summary"].startswith("fix"))
    assert fix["author"] == "Grace Hopper" and fix["start"] == 6 and fix["end"] == 7
    only = Repo(repo).blame("calc.py", 1, 2)
    assert len(only) == 1 and only[0]["start"] == 1 and only[0]["end"] == 2


def test_line_history(repo):
    out = Repo(repo).line_history("calc.py", 6, 7)
    assert "fix: avoid negative zero in sub" in out and "+    return a - b or 0" in out


def test_show_and_diff(repo):
    r = Repo(repo)
    sha = r.log(grep="negative")[0].sha
    shown = r.show(sha[:8])
    assert "Grace Hopper" in shown and "+    return a - b or 0" in shown
    assert "+    return a - b or 0" not in r.show(sha, patch=False)
    assert r.diff() == "(no differences)"
    (repo / "calc.py").write_text("changed\n")
    assert "-def add(a, b):" in r.diff()
    assert "calc.py" in r.diff(stat_only=True)
    first = r.log()[-1].sha
    assert "calc.py" in r.diff(first, "HEAD", stat_only=True)


def test_show_uses_configured_output_limit(repo):
    (repo / "large.txt").write_text("x" * 2_000)
    git(repo, "add", "large.txt")
    git(repo, "commit", "-q", "-m", "add large file")

    shown = Repo(repo, max_output=1_000).show("HEAD")
    assert "[truncated " in shown
    assert len(shown) < 2_000


def test_diff_stat_lists_changed_files_between_commits(repo):
    git(repo, "mv", "calc.py", "engine.py")
    (repo / "README.md").unlink()
    (repo / "new notes.txt").write_text("first\nsecond\n")
    (repo / "asset.bin").write_bytes(b"\x00\x01")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "Replace and move files")
    (repo / "engine.py").write_text("uncommitted\n")

    r = Repo(repo)
    assert set(r.diff_stat("v1.0", "HEAD").splitlines()) == {
        "0\t1\tREADME.md",
        "-\t-\tasset.bin",
        "0\t0\tcalc.py => engine.py",
        "2\t0\tnew notes.txt",
    }
    assert r.diff_stat("HEAD", "HEAD") == "(no differences)"


def test_diff_stat_honors_output_limit(repo):
    for n in range(30):
        (repo / f"file-{n}-{'x' * 40}.txt").write_text("hello\n")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "Add files")

    out = Repo(repo, max_output=1000).diff_stat("v1.0", "HEAD")
    assert "[truncated " in out and "compare closer revisions" in out
    assert len(out) < 1200


def test_repo_rejects_output_limit_below_minimum(repo):
    with pytest.raises(GitError, match="at least 1000"):
        Repo(repo, max_output=999)


def test_hot_files(repo):
    rows = Repo(repo).hot_files()
    assert rows[0][0] == "calc.py" and rows[0][2] == 2  # two authors
    assert ("app.py", 2, 2) in rows


@pytest.mark.parametrize("bad", ["--output=/tmp/x", "-p", "HEAD..main", "", "a b", "nope-branch"])
def test_bad_refs_rejected(repo, bad):
    with pytest.raises(GitError):
        Repo(repo).ref(bad)


def test_ref_variants(repo):
    r = Repo(repo)
    assert len(r.ref("HEAD~1")) == 40
    git(repo, "tag", "v1")
    assert r.ref("v1") == r.ref("HEAD")


@pytest.mark.parametrize("bad", ["../outside.py", "/etc/passwd", "", "a\x00b"])
def test_bad_paths_rejected(repo, bad):
    with pytest.raises(GitError):
        Repo(repo).path(bad)


def test_integer_validation(repo):
    with pytest.raises(GitError):
        Repo(repo).log(max_count="lots")
