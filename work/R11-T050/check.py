#!/usr/bin/env python3
"""Verify prediction-and-verification exercise for `git cherry -v` (R11-T050).

Builds the standard A/B/C temporary repository (main at C, topic at B, author
Course Student <student@example.invalid>), checks `git cherry -v main` at B
(empty), adds commits D and E on topic, cherry-picks E onto main as E' (same
patch-id, distinct commit SHA), switches back to topic, runs `git cherry -v main`,
and asserts:
  1. At B (behind main), `git cherry -v main` prints nothing.
  2. Before cherry-pick, `git cherry -v main` prefixes both D and E with `+`.
  3. After cherry-picking E to main as E', `git cherry -v main` prefixes D with
     `+` and E with `-` (matching E's patch-id), excluding A, B, and C.
  4. `git cherry -v main` is read-only: HEAD, refs/heads/topic, refs/heads/main,
     the index write-tree, and working-tree files remain identical before and after.

Run: python3 work/R11-T050/check.py
Exits non-zero if any assertion fails. Saves evidence to work/R11-T050/evidence.json.
"""
import json
import os
import platform
import subprocess
import sys
import tempfile
from pathlib import Path

TASK = "R11-T050"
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


def patch_id(commit_sha: str, cwd: Path, env: dict[str, str]) -> str:
    diff_proc = subprocess.run(
        ["git", "show", commit_sha],
        cwd=cwd,
        env=env,
        check=True,
        capture_output=True,
        text=True,
    )
    pid_proc = subprocess.run(
        ["git", "patch-id", "--stable"],
        cwd=cwd,
        env=env,
        input=diff_proc.stdout,
        check=True,
        capture_output=True,
        text=True,
    )
    return pid_proc.stdout.strip().split()[0]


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
        "index_tree": run_git(["write-tree"], repo, env),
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
        env = make_isolated_env(home)

        repo = tmp_path / "repo"
        repo.mkdir()
        run_git(["init", "-b", "main"], repo, env)

        def commit(rel_path: str, content: str, msg: str, append: bool = False) -> str:
            target = repo / rel_path
            if append and target.exists():
                target.write_text(target.read_text(encoding="utf-8") + content, encoding="utf-8")
            else:
                target.write_text(content, encoding="utf-8")
            run_git(["add", rel_path], repo, env)
            run_git(["commit", "-m", msg], repo, env)
            return run_git(["rev-parse", "HEAD"], repo, env)

        sha_a = commit("notes.txt", "alpha\n", "A: create notes.txt")
        sha_b = commit("notes.txt", "beta\n", "B: append beta to notes.txt", append=True)
        run_git(["branch", "topic", sha_b], repo, env)
        sha_c = commit("todo.txt", "one\n", "C: add todo.txt")

        # Checkout topic at B: no commits unique to topic yet
        run_git(["checkout", "topic"], repo, env)
        cherry_at_b = [line for line in run_git(["cherry", "-v", "main"], repo, env).splitlines() if line]

        # Add D and E on topic
        sha_d = commit("draft.txt", "draft\n", "D: add draft.txt")
        sha_e = commit("patch.txt", "patch\n", "E: add patch.txt")
        cherry_before_cp = [line for line in run_git(["cherry", "-v", "main"], repo, env).splitlines() if line]

        # Cherry-pick E onto main as E' and return to topic
        run_git(["checkout", "main"], repo, env)
        run_git(["cherry-pick", sha_e], repo, env)
        sha_e_prime = run_git(["rev-parse", "HEAD"], repo, env)
        run_git(["checkout", "topic"], repo, env)

        before_cherry = snapshot_state(repo, env)
        cherry_after_cp = [line for line in run_git(["cherry", "-v", "main"], repo, env).splitlines() if line]
        after_cherry = snapshot_state(repo, env)

        pid_e = patch_id(sha_e, repo, env)
        pid_e_prime = patch_id(sha_e_prime, repo, env)

        expect("at B (behind main), `git cherry -v main` prints nothing", [], cherry_at_b)
        expect(
            "before cherry-pick, `git cherry -v main` shows + D and + E",
            [f"+ {sha_d} D: add draft.txt", f"+ {sha_e} E: add patch.txt"],
            cherry_before_cp,
        )
        expect(
            "after cherry-picking E to main as E' (new SHA, same patch-id), `git cherry -v main` shows + D and - E",
            [True, pid_e, [f"+ {sha_d} D: add draft.txt", f"- {sha_e} E: add patch.txt"]],
            [sha_e_prime != sha_e, pid_e_prime, cherry_after_cp],
        )
        expect(
            "git cherry -v main leaves HEAD, topic, main, index write-tree, and working tree unchanged",
            [
                before_cherry,
                "refs/heads/topic",
                sha_e,
                sha_e_prime,
                before_cherry["head_tree"],
                [],
                {"draft.txt": "draft\n", "notes.txt": "alpha\nbeta\n", "patch.txt": "patch\n"},
            ],
            [
                after_cherry,
                after_cherry["head_ref"],
                after_cherry["topic_sha"],
                after_cherry["main_sha"],
                after_cherry["index_tree"],
                after_cherry["status_porcelain"],
                after_cherry["tree_files"],
            ],
        )

        git_ver = run_git(["--version"], repo, env)
        py_ver = f"Python {platform.python_version()}"
        all_passed = all(c["passed"] for c in checks)

        evidence = {
            "task": TASK,
            "command": "git cherry -v main",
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
                    "D_on_topic": sha_d,
                    "E_on_topic": sha_e,
                    "E_prime_on_main": sha_e_prime,
                },
                "patch_ids": {
                    "E": pid_e,
                    "E_prime": pid_e_prime,
                },
            },
            "outputs": {
                "at_B": cherry_at_b,
                "before_cherry_pick": cherry_before_cp,
                "after_cherry_pick": cherry_after_cp,
            },
            "before_state": before_cherry,
            "after_state": after_cherry,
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
