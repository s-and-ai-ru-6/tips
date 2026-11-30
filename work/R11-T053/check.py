#!/usr/bin/env python3
"""Verify recovery from a reversible sparse-checkout mistake for R11-T053.

Builds the standard A/B/C temporary repository (main, topic at B, author
Course Student <student@example.invalid>) plus commit D adding directories
`docs/guide.txt` and `app/main.txt`, clones it via a local file:// bare remote
configured for blob filtering, demonstrates hiding `app/` via
`git sparse-checkout set docs`, recovers via `git sparse-checkout disable` (and
also verifies `git sparse-checkout add app`), and verifies what cannot be
recovered (deleted untracked files and missing promisor remote blobs).

Run: python3 work/R11-T053/check.py
Exits non-zero if any assertion fails. Saves evidence to work/R11-T053/evidence.json.
"""
import json
import os
import platform
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

TASK = "R11-T053"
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


def run_git(args: list[str], cwd: Path, env: dict[str, str], check: bool = True) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["git", *args],
        cwd=cwd,
        env=env,
        check=check,
        capture_output=True,
        text=True,
    )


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

        src = tmp_path / "source"
        src.mkdir()
        run_git(["init", "-b", "main"], src, env)

        def commit_change(rel_path: str, content: str, msg: str, append: bool = False) -> str:
            target = src / rel_path
            target.parent.mkdir(parents=True, exist_ok=True)
            if append and target.exists():
                target.write_text(target.read_text(encoding="utf-8") + content, encoding="utf-8")
            else:
                target.write_text(content, encoding="utf-8")
            run_git(["add", rel_path], src, env)
            run_git(["commit", "-m", msg], src, env)
            return run_git(["rev-parse", "HEAD"], src, env).stdout.strip()

        sha_a = commit_change("notes.txt", "alpha\n", "A: create notes.txt")
        sha_b = commit_change("notes.txt", "beta\n", "B: append beta to notes.txt", append=True)
        run_git(["branch", "topic", sha_b], src, env)
        sha_c = commit_change("todo.txt", "one\n", "C: add todo.txt")

        (src / "docs").mkdir()
        (src / "app").mkdir()
        (src / "docs" / "guide.txt").write_text("guide\n", encoding="utf-8")
        (src / "app" / "main.txt").write_text("code\n", encoding="utf-8")
        run_git(["add", "docs", "app"], src, env)
        run_git(["commit", "-m", "D: add docs and app directories"], src, env)
        sha_d = run_git(["rev-parse", "HEAD"], src, env).stdout.strip()
        expected_tree = run_git(["rev-parse", "HEAD^{tree}"], src, env).stdout.strip()

        bare = tmp_path / "remote.git"
        run_git(["clone", "--bare", str(src), str(bare)], tmp_path, env)
        run_git(["config", "uploadpack.allowFilter", "true"], bare, env)
        run_git(["config", "uploadpack.allowAnySHA1InWant", "true"], bare, env)
        remote_url = bare.as_uri()

        # Primary client: sparse clone + set both directories, then make mistake
        client = tmp_path / "client"
        run_git(["clone", "--filter=blob:none", "--sparse", remote_url, str(client)], tmp_path, env)
        initial_ls = run_git(["ls-files", "-t"], client, env).stdout.splitlines()

        run_git(["sparse-checkout", "set", "docs", "app"], client, env)
        both_present = (client / "docs" / "guide.txt").exists() and (client / "app" / "main.txt").exists()

        # Untracked file created and deleted externally cannot be recovered by sparse-checkout
        untracked = client / "scratch.tmp"
        untracked.write_text("temp\n", encoding="utf-8")
        untracked.unlink()

        # Reversible mistake: replace sparse list with only "docs", hiding "app/"
        run_git(["sparse-checkout", "set", "docs"], client, env)
        after_mistake_ls = run_git(["ls-files", "-t"], client, env).stdout.splitlines()
        app_hidden_after_mistake = not (client / "app" / "main.txt").exists()
        docs_present_after_mistake = (client / "docs" / "guide.txt").exists()
        head_app_blob = run_git(["show", "HEAD:app/main.txt"], client, env).stdout
        head_tree_during_mistake = run_git(["rev-parse", "HEAD^{tree}"], client, env).stdout.strip()

        # Recovery step 1: `git sparse-checkout add app` restores app/ inside sparse mode
        run_git(["sparse-checkout", "add", "app"], client, env)
        restored_by_add = (client / "app" / "main.txt").exists() and (client / "app" / "main.txt").read_text(encoding="utf-8") == "code\n"

        # Repeat mistake and recover via `git sparse-checkout disable`
        run_git(["sparse-checkout", "set", "docs"], client, env)
        run_git(["sparse-checkout", "disable"], client, env)
        sparse_enabled = run_git(["config", "--bool", "core.sparseCheckout"], client, env).stdout.strip()
        sparse_list_after = run_git(["sparse-checkout", "list"], client, env, check=False)
        recovered_ls = run_git(["ls-files", "-t"], client, env).stdout.splitlines()
        recovered_tree = run_git(["rev-parse", "HEAD^{tree}"], client, env).stdout.strip()
        recovered_index_tree = run_git(["write-tree"], client, env).stdout.strip()
        recovered_files = {
            "notes.txt": (client / "notes.txt").read_text(encoding="utf-8"),
            "todo.txt": (client / "todo.txt").read_text(encoding="utf-8"),
            "docs/guide.txt": (client / "docs" / "guide.txt").read_text(encoding="utf-8"),
            "app/main.txt": (client / "app" / "main.txt").read_text(encoding="utf-8"),
        }
        untracked_still_missing = not untracked.exists()

        # Secondary partial clone: verify what happens when promisor remote disappears
        offline_client = tmp_path / "offline_client"
        run_git(["clone", "--filter=blob:none", "--sparse", remote_url, str(offline_client)], tmp_path, env)
        shutil.rmtree(bare)
        offline_disable = run_git(["sparse-checkout", "disable"], offline_client, env, check=False)

        expect(
            "initial --sparse clone skips subdirectories (S) and keeps root files (H)",
            ["S app/main.txt", "S docs/guide.txt", "H notes.txt", "H todo.txt"],
            initial_ls,
        )
        expect("sparse-checkout set docs app materializes both directories", True, both_present)
        expect(
            "mistake (sparse-checkout set docs) hides app/ from worktree while keeping docs/ and HEAD object",
            [True, True, "code\n", expected_tree, ["S app/main.txt", "H docs/guide.txt", "H notes.txt", "H todo.txt"]],
            [app_hidden_after_mistake, docs_present_after_mistake, head_app_blob, head_tree_during_mistake, after_mistake_ls],
        )
        expect("git sparse-checkout add app restores app/main.txt", True, restored_by_add)
        expect(
            "git sparse-checkout disable turns off core.sparseCheckout, marks all files H, and matches saved HEAD^{tree} and contents",
            [
                "false",
                True,
                expected_tree,
                expected_tree,
                ["H app/main.txt", "H docs/guide.txt", "H notes.txt", "H todo.txt"],
                {
                    "notes.txt": "alpha\nbeta\n",
                    "todo.txt": "one\n",
                    "docs/guide.txt": "guide\n",
                    "app/main.txt": "code\n",
                },
            ],
            [
                sparse_enabled,
                sparse_list_after.returncode != 0 and "not sparse" in sparse_list_after.stderr,
                recovered_tree,
                recovered_index_tree,
                recovered_ls,
                recovered_files,
            ],
        )
        expect(
            "deleted untracked file cannot be recovered by sparse-checkout disable",
            True,
            untracked_still_missing,
        )
        expect(
            "sparse-checkout disable fails when missing promisor remote blobs cannot be fetched",
            [True, True],
            [offline_disable.returncode != 0, "promisor remote" in offline_disable.stderr],
        )

        git_ver = run_git(["--version"], client, env).stdout.strip()
        py_ver = f"Python {platform.python_version()}"
        all_passed = all(c["passed"] for c in checks)

        evidence = {
            "task": TASK,
            "command": "git clone --filter=blob:none --sparse <url> && cd <repo> && git sparse-checkout set <dir1> <dir2>",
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
                    "D": sha_d,
                },
                "topic_at_B": sha_b,
                "remote_url": "file://<tmp>/remote.git",
                "expected_tree": expected_tree,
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
