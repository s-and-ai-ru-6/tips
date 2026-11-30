#!/usr/bin/env python3
"""Verify path quoting and `--` disambiguation for `git log --perl-regexp` (R11-T055).

Builds the standard A/B/C temporary repository (main, topic at B, author
Course Student <student@example.invalid>), adds commits by `Excluded Bot` and
`Course Student` touching `"release notes.txt"` and `"sample data/report.txt"`,
and exercises:
  1. Preserving spaces in `"release notes.txt"` and `"sample data"` with `--`.
  2. Failure when spaces are left unquoted (shell splits into `release` and `notes.txt`).
  3. Revision-vs-filename ambiguity when file `topic` collides with branch `topic`
     without `--`, and resolution with `--`.
  4. Deleted path `"release notes.txt"` failing without `--` and succeeding with `--`.
  5. Read-only preservation of refs, index, and working tree across all log commands.

Run: python3 work/R11-T055/check.py
Exits non-zero if any assertion fails. Saves evidence to work/R11-T055/evidence.json.
"""
import json
import os
import platform
import subprocess
import sys
import tempfile
from pathlib import Path

TASK = "R11-T055"
HERE = Path(__file__).resolve().parent
FIXED_DATE = "2026-01-01T00:00:00+0000"
EXCLUDE_BOT_ARG = "--author=^((?!Excluded Bot).*)$"


def make_isolated_env(home: Path, author_name: str, author_email: str) -> dict[str, str]:
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env.update(
        HOME=str(home),
        GIT_CONFIG_NOSYSTEM="1",
        GIT_CONFIG_GLOBAL=str(home / "gitconfig"),
        XDG_CONFIG_HOME=str(home / ".config"),
        GIT_AUTHOR_NAME=author_name,
        GIT_AUTHOR_EMAIL=author_email,
        GIT_COMMITTER_NAME=author_name,
        GIT_COMMITTER_EMAIL=author_email,
        GIT_AUTHOR_DATE=FIXED_DATE,
        GIT_COMMITTER_DATE=FIXED_DATE,
        LC_ALL="C",
    )
    return env


def run_git(args: list[str], cwd: Path, env: dict[str, str], check: bool = True) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["git", *args],
        cwd=cwd,
        env=env,
        check=check,
        capture_output=True,
        text=True,
    )


def snapshot_state(repo: Path, env: dict[str, str]) -> dict:
    return {
        "head_ref": run_git(["symbolic-ref", "--quiet", "HEAD"], repo, env).stdout.strip(),
        "head_sha": run_git(["rev-parse", "HEAD"], repo, env).stdout.strip(),
        "main_sha": run_git(["rev-parse", "refs/heads/main"], repo, env).stdout.strip(),
        "topic_sha": run_git(["rev-parse", "refs/heads/topic"], repo, env).stdout.strip(),
        "index_tree": run_git(["write-tree"], repo, env).stdout.strip(),
        "status_porcelain": run_git(["status", "--porcelain"], repo, env).stdout.splitlines(),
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
        student_env = make_isolated_env(home, "Course Student", "student@example.invalid")
        bot_env = make_isolated_env(home, "Excluded Bot", "bot@example.invalid")

        repo = tmp_path / "repo"
        repo.mkdir()
        run_git(["init", "-b", "main"], repo, student_env)

        def commit(rel_path: str, content: str, msg: str, env: dict[str, str], append: bool = False) -> str:
            target = repo / rel_path
            target.parent.mkdir(parents=True, exist_ok=True)
            if append and target.exists():
                target.write_text(target.read_text(encoding="utf-8") + content, encoding="utf-8")
            else:
                target.write_text(content, encoding="utf-8")
            run_git(["add", rel_path], repo, env)
            run_git(["commit", "-m", msg], repo, env)
            return run_git(["rev-parse", "HEAD"], repo, env).stdout.strip()

        sha_a = commit("notes.txt", "alpha\n", "A: create notes.txt", student_env)
        sha_b = commit("notes.txt", "beta\n", "B: append beta to notes.txt", student_env, append=True)
        run_git(["branch", "topic", sha_b], repo, student_env)
        sha_c = commit("todo.txt", "one\n", "C: add todo.txt", student_env)

        # Commit D by Excluded Bot creating "release notes.txt" and "sample data/report.txt"
        (repo / "release notes.txt").write_text("v1\n", encoding="utf-8")
        (repo / "sample data").mkdir()
        (repo / "sample data" / "report.txt").write_text("r1\n", encoding="utf-8")
        run_git(["add", "release notes.txt", "sample data/report.txt"], repo, bot_env)
        run_git(["commit", "-m", "D: bot initializes release notes and sample data"], repo, bot_env)
        sha_d = run_git(["rev-parse", "HEAD"], repo, bot_env).stdout.strip()

        # Commits E and F by Course Student updating each path
        sha_e = commit("release notes.txt", "v2\n", "E: student updates release notes", student_env, append=True)
        sha_f = commit("sample data/report.txt", "r2\n", "F: student updates sample data", student_env, append=True)

        before_logs = snapshot_state(repo, student_env)

        # 1. Quoted paths with `--` exclude Excluded Bot and restrict to both spaced paths
        quoted_proc = run_git(
            ["log", "--perl-regexp", EXCLUDE_BOT_ARG, "--format=%H", "--", "release notes.txt", "sample data"],
            repo,
            student_env,
        )
        quoted_hashes = [line for line in quoted_proc.stdout.splitlines() if line]

        # 2. Unquoted shell-split path without `--` fails on `release`
        unquoted_proc = subprocess.run(
            "git log --perl-regexp --author='^((?!Excluded Bot).*)$' --format=%H release notes.txt",
            cwd=repo,
            env=student_env,
            shell=True,
            capture_output=True,
            text=True,
            check=False,
        )

        # 3. Unquoted after `--` yields empty output (matches neither `release` nor `notes.txt` for release notes)
        unquoted_after_dash = subprocess.run(
            "git log --perl-regexp --author='^((?!Excluded Bot).*)$' --format=%H -- release notes.txt",
            cwd=repo,
            env=student_env,
            shell=True,
            capture_output=True,
            text=True,
            check=False,
        )
        unquoted_dash_hashes = [line for line in unquoted_after_dash.stdout.splitlines() if line]

        after_logs = snapshot_state(repo, student_env)

        # 4. File named `topic` collides with branch `topic` unless `--` is used
        sha_g = commit("topic", "topic-file\n", "G: add file named topic", student_env)
        ambig_no_dash = run_git(
            ["log", "--perl-regexp", EXCLUDE_BOT_ARG, "--format=%H", "topic"],
            repo,
            student_env,
            check=False,
        )
        ambig_with_dash = run_git(
            ["log", "--perl-regexp", EXCLUDE_BOT_ARG, "--format=%H", "--", "topic"],
            repo,
            student_env,
        )
        ambig_with_dash_hashes = [line for line in ambig_with_dash.stdout.splitlines() if line]

        # 5. Deleted spaced path `"release notes.txt"` requires `--`
        run_git(["rm", "release notes.txt"], repo, student_env)
        run_git(["commit", "-m", "H: remove release notes.txt"], repo, student_env)
        sha_h = run_git(["rev-parse", "HEAD"], repo, student_env).stdout.strip()

        deleted_no_dash = run_git(
            ["log", "--perl-regexp", EXCLUDE_BOT_ARG, "--format=%H", "release notes.txt"],
            repo,
            student_env,
            check=False,
        )
        deleted_with_dash = run_git(
            ["log", "--perl-regexp", EXCLUDE_BOT_ARG, "--format=%H", "--", "release notes.txt"],
            repo,
            student_env,
        )
        deleted_with_dash_hashes = [line for line in deleted_with_dash.stdout.splitlines() if line]

        expect(
            "quoted paths with `--` preserve spaces and exclude Excluded Bot (returns F, E only)",
            [sha_f, sha_e],
            quoted_hashes,
        )
        expect(
            "unquoted space-containing path without `--` fails with ambiguous argument on 'release'",
            [True, True],
            [unquoted_proc.returncode != 0, "ambiguous argument 'release'" in unquoted_proc.stderr],
        )
        expect(
            "unquoted `release notes.txt` after `--` matches `notes.txt` instead of `release notes.txt`",
            [sha_b, sha_a],
            unquoted_dash_hashes,
        )
        expect(
            "file `topic` vs branch `topic` triggers ambiguity error without `--` and resolves with `--`",
            [True, True, [sha_g]],
            [
                ambig_no_dash.returncode != 0,
                "both revision and filename" in ambig_no_dash.stderr,
                ambig_with_dash_hashes,
            ],
        )
        expect(
            "deleted `release notes.txt` fails without `--` and succeeds with `--` (returns H, E)",
            [True, True, [sha_h, sha_e]],
            [
                deleted_no_dash.returncode != 0,
                "unknown revision or path not in the working tree" in deleted_no_dash.stderr,
                deleted_with_dash_hashes,
            ],
        )
        expect(
            "git log leaves HEAD, branch refs, index tree, and worktree unchanged",
            before_logs,
            after_logs,
        )

        git_ver = run_git(["--version"], repo, student_env).stdout.strip()
        py_ver = f"Python {platform.python_version()}"
        all_passed = all(c["passed"] for c in checks)

        evidence = {
            "task": TASK,
            "command": "git log --perl-regexp --author='^((?!Excluded Bot).*)$' -- \"release notes.txt\" \"sample data\"",
            "tool_versions": {
                "git": git_ver,
                "python": py_ver,
            },
            "inputs": {
                "authors": [
                    "Course Student <student@example.invalid>",
                    "Excluded Bot <bot@example.invalid>",
                ],
                "paths": ["release notes.txt", "sample data", "topic"],
                "commits": {
                    "A": sha_a,
                    "B": sha_b,
                    "C": sha_c,
                    "D_excluded_bot": sha_d,
                    "E": sha_e,
                    "F": sha_f,
                    "G": sha_g,
                    "H": sha_h,
                },
            },
            "error_messages": {
                "unquoted_no_dash": unquoted_proc.stderr.strip(),
                "topic_ambiguity_no_dash": ambig_no_dash.stderr.strip(),
                "deleted_spaced_path_no_dash": deleted_no_dash.stderr.strip(),
            },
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
