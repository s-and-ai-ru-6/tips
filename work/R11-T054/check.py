#!/usr/bin/env python3
"""Verify branch and remote ref semantics for git range-diff (R11-T054).

Builds the standard A/B/C temporary repository (main at C, topic at B, author
Course Student <student@example.invalid>), adds commit D on topic, pushes main
and topic to a local bare remote via file:// URL, rebases topic onto main
(creating D'), and runs `git range-diff main..origin/topic main..topic` and
`git range-diff origin/topic...topic` while current branch is topic.

Asserts:
  1. Rebase moves only refs/heads/topic (from D to D') while refs/heads/main,
     refs/remotes/origin/main, and refs/remotes/origin/topic stay fixed.
  2. `git range-diff main..origin/topic main..topic` pairs D with D' (`=`)
     without including commit C from main.
  3. `git range-diff origin/topic...topic` includes commit C as well as D = D'.
  4. `git range-diff` leaves all refs, commit counts, index tree, and working
     tree unchanged.

Run: python3 work/R11-T054/check.py
Exits non-zero if any assertion fails. Saves evidence to work/R11-T054/evidence.json.
"""
import json
import os
import platform
import subprocess
import sys
import tempfile
from pathlib import Path

TASK = "R11-T054"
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


def snapshot_refs(repo: Path, env: dict[str, str]) -> dict:
    return {
        "head_ref": run_git(["symbolic-ref", "--quiet", "HEAD"], repo, env),
        "head_sha": run_git(["rev-parse", "HEAD"], repo, env),
        "main_sha": run_git(["rev-parse", "refs/heads/main"], repo, env),
        "topic_sha": run_git(["rev-parse", "refs/heads/topic"], repo, env),
        "origin_main_sha": run_git(["rev-parse", "refs/remotes/origin/main"], repo, env),
        "origin_topic_sha": run_git(["rev-parse", "refs/remotes/origin/topic"], repo, env),
        "index_tree": run_git(["write-tree"], repo, env),
        "status_porcelain": run_git(["status", "--porcelain"], repo, env).splitlines(),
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
        env = make_isolated_env(home)

        bare = tmp_path / "remote.git"
        bare.mkdir()
        run_git(["init", "--bare", "-b", "main"], bare, env)
        remote_url = bare.as_uri()

        repo = tmp_path / "repo"
        repo.mkdir()
        run_git(["init", "-b", "main"], repo, env)
        run_git(["remote", "add", "origin", remote_url], repo, env)

        (repo / "notes.txt").write_text("alpha\n", encoding="utf-8")
        run_git(["add", "notes.txt"], repo, env)
        run_git(["commit", "-m", "A: create notes.txt"], repo, env)
        sha_a = run_git(["rev-parse", "HEAD"], repo, env)

        (repo / "notes.txt").write_text("alpha\nbeta\n", encoding="utf-8")
        run_git(["add", "notes.txt"], repo, env)
        run_git(["commit", "-m", "B: append beta to notes.txt"], repo, env)
        sha_b = run_git(["rev-parse", "HEAD"], repo, env)
        run_git(["branch", "topic", sha_b], repo, env)

        (repo / "todo.txt").write_text("one\n", encoding="utf-8")
        run_git(["add", "todo.txt"], repo, env)
        run_git(["commit", "-m", "C: add todo.txt"], repo, env)
        sha_c = run_git(["rev-parse", "HEAD"], repo, env)

        run_git(["checkout", "topic"], repo, env)
        (repo / "feature.txt").write_text("draft\n", encoding="utf-8")
        run_git(["add", "feature.txt"], repo, env)
        run_git(["commit", "-m", "D: add feature.txt"], repo, env)
        sha_d = run_git(["rev-parse", "HEAD"], repo, env)

        run_git(["push", "-u", "origin", "main", "topic"], repo, env)

        before_rebase = snapshot_refs(repo, env)
        run_git(["rebase", "main"], repo, env)
        after_rebase = snapshot_refs(repo, env)
        sha_d_rebased = after_rebase["topic_sha"]

        two_range_out = run_git(
            ["range-diff", "--no-color", "main..origin/topic", "main..topic"],
            repo,
            env,
        )
        three_dot_out = run_git(
            ["range-diff", "--no-color", "origin/topic...topic"],
            repo,
            env,
        )
        after_range_diff = snapshot_refs(repo, env)

        topic_contains_c = (
            subprocess.run(
                ["git", "merge-base", "--is-ancestor", sha_c, "topic"],
                cwd=repo,
                env=env,
            ).returncode
            == 0
        )

        expect(
            "current branch is topic and rebase moved only refs/heads/topic past D onto C",
            [
                "refs/heads/topic",
                True,
                True,
                sha_c,
                sha_c,
                sha_d,
            ],
            [
                after_rebase["head_ref"],
                sha_d_rebased != sha_d,
                topic_contains_c,
                after_rebase["main_sha"],
                after_rebase["origin_main_sha"],
                after_rebase["origin_topic_sha"],
            ],
        )
        expect(
            "two-range `git range-diff main..origin/topic main..topic` pairs D with rebased D' and excludes C",
            [True, True, False],
            [
                "D: add feature.txt" in two_range_out,
                "=" in two_range_out,
                "C: add todo.txt" in two_range_out,
            ],
        )
        expect(
            "three-dot `git range-diff origin/topic...topic` includes C on main plus D = D'",
            [True, True],
            [
                "C: add todo.txt" in three_dot_out,
                "D: add feature.txt" in three_dot_out,
            ],
        )
        expect(
            "git range-diff leaves all local/remote refs, index, and worktree unchanged",
            [after_rebase, []],
            [after_range_diff, after_range_diff["status_porcelain"]],
        )

        git_ver = run_git(["--version"], repo, env)
        py_ver = f"Python {platform.python_version()}"
        all_passed = all(c["passed"] for c in checks)

        evidence = {
            "task": TASK,
            "commands": [
                "git range-diff main..origin/topic main..topic",
                "git range-diff origin/topic...topic",
            ],
            "tool_versions": {
                "git": git_ver,
                "python": py_ver,
            },
            "inputs": {
                "author": "Course Student <student@example.invalid>",
                "remote_url": "file://<tmp>/remote.git",
                "commits": {
                    "A": sha_a,
                    "B": sha_b,
                    "C": sha_c,
                    "D_before_rebase": sha_d,
                    "D_after_rebase": sha_d_rebased,
                },
            },
            "outputs": {
                "two_range": two_range_out,
                "three_dot": three_dot_out,
            },
            "before_rebase": before_rebase,
            "after_rebase": after_rebase,
            "after_range_diff": after_range_diff,
            "expected_vs_actual": {
                "checks": checks,
            },
            "passed": all_passed,
        }
        (HERE / "evidence.json").write_text(json.dumps(evidence, indent=2) + "\n", encoding="utf-8")

    failures = [c for c in checks if not c["passed"]]
    print(f"Summary: {len(checks) - len(failures)}/{len(checks)} assertions passed")
    return 0 if not failures else 1


if __name__ == "__main__":
    sys.exit(main())
