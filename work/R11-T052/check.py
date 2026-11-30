#!/usr/bin/env python3
"""Verify Git state transitions for R11-T052 ("Search change by content").

Builds the standard A/B/C temporary repository (main at C, topic at B) plus a
staged edit in todo.txt ("gamma") and an unstaged working-tree edit in
notes.txt ("delta") so HEAD, branch refs, commit ancestry, the index, and the
working tree are all distinguishable. Runs `git log -S` and asserts:
  1. -S'alpha' matches only commit A and -S'beta' matches only commit B.
  2. -S'gamma' (index only) and -S'delta' (working tree only) return nothing.
  3. HEAD, main, topic, commit ancestry, the staged index tree, status, and
     working-tree contents are identical before and after running `git log -S`.

Run: python3 work/R11-T052/check.py
Exits non-zero if any assertion fails. Saves evidence to work/R11-T052/evidence.json.
"""
import json
import os
import platform
import subprocess
import sys
import tempfile
from pathlib import Path

TASK = "R11-T052"
HERE = Path(__file__).resolve().parent
FIXED_DATE = "2026-01-01T00:00:00+0000"


def make_isolated_env(home: Path) -> dict[str, str]:
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env.update(
        HOME=str(home),
        GIT_CONFIG_NOSYSTEM="1",
        GIT_CONFIG_GLOBAL=str(home / "gitconfig"),
        XDG_CONFIG_HOME=str(home / ".config"),
        GIT_AUTHOR_NAME="Course Student",
        GIT_AUTHOR_EMAIL="student@example.invalid",
        GIT_COMMITTER_NAME="Course Student",
        GIT_COMMITTER_EMAIL="student@example.invalid",
        GIT_AUTHOR_DATE=FIXED_DATE,
        GIT_COMMITTER_DATE=FIXED_DATE,
        LC_ALL="C",
    )
    return env


def run_git(args: list[str], cwd: Path, env: dict[str, str]) -> str:
    res = subprocess.run(
        ["git", *args],
        cwd=cwd,
        env=env,
        check=True,
        capture_output=True,
        text=True,
    )
    return res.stdout.rstrip("\n")


def snapshot_state(repo: Path, env: dict[str, str]) -> dict:
    tree_files = {}
    for p in sorted(repo.rglob("*")):
        if p.is_file() and ".git" not in p.parts:
            tree_files[p.relative_to(repo).as_posix()] = p.read_text(encoding="utf-8")

    return {
        "head_ref": run_git(["symbolic-ref", "--quiet", "HEAD"], repo, env),
        "head_sha": run_git(["rev-parse", "HEAD"], repo, env),
        "head_tree": run_git(["rev-parse", "HEAD^{tree}"], repo, env),
        "main_sha": run_git(["rev-parse", "refs/heads/main"], repo, env),
        "topic_sha": run_git(["rev-parse", "refs/heads/topic"], repo, env),
        "commit_count_all": int(run_git(["rev-list", "--all", "--count"], repo, env)),
        "index_tree": run_git(["write-tree"], repo, env),
        "staged_files": run_git(["diff", "--cached", "--name-only"], repo, env).splitlines(),
        "unstaged_files": run_git(["diff", "--name-only"], repo, env).splitlines(),
        "status_porcelain": run_git(["status", "--porcelain"], repo, env).splitlines(),
        "tree_files": tree_files,
    }


def main() -> int:
    checks: list[dict] = []

    def expect(name: str, expected, actual) -> None:
        passed = expected == actual
        checks.append({
            "check": name,
            "expected": expected,
            "actual": actual,
            "passed": passed,
        })
        status = "PASS" if passed else "FAIL"
        print(f"[{status}] {name}")
        if not passed:
            print(f"       expected={expected!r}\n       actual={actual!r}")

    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        home = tmp_path / "home"
        home.mkdir()
        repo = tmp_path / "repo"
        repo.mkdir()
        env = make_isolated_env(home)

        run_git(["init", "-b", "main"], repo, env)

        def commit_file(rel_path: str, content: str, msg: str) -> str:
            (repo / rel_path).write_text(content, encoding="utf-8")
            run_git(["add", rel_path], repo, env)
            run_git(["commit", "-m", msg], repo, env)
            return run_git(["rev-parse", "HEAD"], repo, env)

        sha_a = commit_file("notes.txt", "alpha\n", "A: create notes.txt with alpha")
        sha_b = commit_file("notes.txt", "alpha\nbeta\n", "B: append beta to notes.txt")
        run_git(["branch", "topic", sha_b], repo, env)
        sha_c = commit_file("todo.txt", "one\n", "C: add todo.txt with one")

        # Distinguish staged index vs working tree from HEAD (commit C)
        (repo / "todo.txt").write_text("one\ngamma\n", encoding="utf-8")
        run_git(["add", "todo.txt"], repo, env)
        (repo / "notes.txt").write_text("alpha\nbeta\ndelta\n", encoding="utf-8")

        before = snapshot_state(repo, env)

        log_alpha = [
            line for line in run_git(["log", "-Salpha", "--format=%H"], repo, env).splitlines() if line
        ]
        log_beta = [
            line for line in run_git(["log", "-Sbeta", "--format=%H"], repo, env).splitlines() if line
        ]
        log_gamma = [
            line for line in run_git(["log", "-Sgamma", "--format=%H"], repo, env).splitlines() if line
        ]
        log_delta = [
            line for line in run_git(["log", "-Sdelta", "--format=%H"], repo, env).splitlines() if line
        ]

        after = snapshot_state(repo, env)

        is_topic_ancestor = (
            subprocess.run(
                ["git", "merge-base", "--is-ancestor", "topic", "main"],
                cwd=repo,
                env=env,
            ).returncode
            == 0
        )

        expect("git log -S'alpha' matches only commit A", [sha_a], log_alpha)
        expect("git log -S'beta' matches only commit B (not C)", [sha_b], log_beta)
        expect("git log -S'gamma' ignores staged-only change in index", [], log_gamma)
        expect("git log -S'delta' ignores unstaged working-tree edit", [], log_delta)
        expect("HEAD ref and commit remain at refs/heads/main (C)", ["refs/heads/main", sha_c], [after["head_ref"], after["head_sha"]])
        expect("branch refs main=C and topic=B remain unchanged", [sha_c, sha_b, True], [after["main_sha"], after["topic_sha"], before["main_sha"] == after["main_sha"] and before["topic_sha"] == after["topic_sha"]])
        expect("commit ancestry and count (3) remain unchanged", [3, True], [after["commit_count_all"], is_topic_ancestor])
        expect("index write-tree differs from HEAD^{tree} and stays unchanged", [True, True, ["todo.txt"]], [after["index_tree"] != after["head_tree"], before["index_tree"] == after["index_tree"], after["staged_files"]])
        expect("working tree status and file contents remain unchanged", [[" M notes.txt", "M  todo.txt"], before["tree_files"]], [after["status_porcelain"], after["tree_files"]])

        git_ver = run_git(["--version"], repo, env)
        py_ver = f"Python {platform.python_version()}"
        all_passed = all(c["passed"] for c in checks)

        evidence = {
            "task": TASK,
            "command": "git log -S'<term>' --format=%H",
            "tool_versions": {
                "git": git_ver,
                "python": py_ver,
            },
            "inputs": {
                "author": "Course Student <student@example.invalid>",
                "commits": {
                    "A": sha_a,
                    "B": sha_b,
                    "C": sha_c,
                },
                "branches": {
                    "main": sha_c,
                    "topic": sha_b,
                },
                "staged_edit": {"todo.txt": "one\ngamma\n"},
                "unstaged_edit": {"notes.txt": "alpha\nbeta\ndelta\n"},
            },
            "expected_vs_actual": {
                "checks": checks,
            },
            "before_state": before,
            "after_state": after,
            "passed": all_passed,
        }
        (HERE / "evidence.json").write_text(json.dumps(evidence, indent=2) + "\n", encoding="utf-8")

    failures = [c for c in checks if not c["passed"]]
    print(f"Summary: {len(checks) - len(failures)}/{len(checks)} assertions passed")
    return 0 if not failures else 1


if __name__ == "__main__":
    sys.exit(main())
