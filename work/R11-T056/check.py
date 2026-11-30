#!/usr/bin/env python3
"""R11-T056: compare git stash clear with git stash drop."""

import json
import platform
import subprocess
import sys
import tempfile
from pathlib import Path

OUTPUT = Path(__file__).resolve().parent / "results.json"


def git(repo, *args):
    result = subprocess.run(
        ["git", *args],
        cwd=repo,
        text=True,
        capture_output=True,
        check=True,
    )
    return result.stdout.strip()


def make_fixture(repo):
    repo.mkdir(parents=True, exist_ok=True)
    git(repo, "init", "-b", "main")
    git(repo, "config", "user.name", "Course Student")
    git(repo, "config", "user.email", "student@example.invalid")

    (repo / "notes.txt").write_text("alpha\n", encoding="utf-8")
    git(repo, "add", "notes.txt")
    git(repo, "commit", "-m", "A: create notes.txt")
    commit_a = git(repo, "rev-parse", "HEAD")

    with (repo / "notes.txt").open("a", encoding="utf-8") as file:
        file.write("beta\n")
    git(repo, "add", "notes.txt")
    git(repo, "commit", "-m", "B: append beta")
    commit_b = git(repo, "rev-parse", "HEAD")

    (repo / "todo.txt").write_text("one\n", encoding="utf-8")
    git(repo, "add", "todo.txt")
    git(repo, "commit", "-m", "C: add todo.txt")
    commit_c = git(repo, "rev-parse", "HEAD")

    git(repo, "branch", "topic", commit_b)
    topic_commit = git(repo, "rev-parse", "topic")

    # Create two saved stashes, newest first in the stash list.
    with (repo / "notes.txt").open("a", encoding="utf-8") as file:
        file.write("first saved change\n")
    git(repo, "stash", "push", "-m", "first saved change")

    with (repo / "todo.txt").open("a", encoding="utf-8") as file:
        file.write("second saved change\n")
    git(repo, "stash", "push", "-m", "second saved change")

    stash_list = git(repo, "stash", "list", "--format=%H %gs").splitlines()
    if len(stash_list) != 2:
        raise AssertionError(f"Fixture should contain two stashes, got: {stash_list}")

    # Add staged and unstaged edits so we can prove the stash command does not
    # change the current index or working-tree edits.
    with (repo / "notes.txt").open("a", encoding="utf-8") as file:
        file.write("staged working change\n")
    git(repo, "add", "notes.txt")

    with (repo / "todo.txt").open("a", encoding="utf-8") as file:
        file.write("unstaged working change\n")

    before = {
        "head": git(repo, "rev-parse", "HEAD"),
        "branch": git(repo, "branch", "--show-current"),
        "status": git(repo, "status", "--porcelain"),
        "staged_diff": git(repo, "diff", "--cached", "--binary"),
        "unstaged_diff": git(repo, "diff", "--binary"),
    }

    return {
        "commits": {"A": commit_a, "B": commit_b, "C": commit_c},
        "topic_commit": topic_commit,
        "starting_stashes": stash_list,
        "before": before,
    }


def run_scenario(base_dir, scenario):
    repo = base_dir / scenario
    fixture = make_fixture(repo)
    checks = []

    def record(name, expected, actual):
        checks.append({
            "check": name,
            "passed": expected == actual,
            "expected": expected,
            "actual": actual,
        })

    record("main branch points to commit C", fixture["commits"]["C"], fixture["before"]["head"])
    record("topic branch points to commit B", fixture["commits"]["B"], fixture["topic_commit"])
    record("fixture starts with two stash entries", 2, len(fixture["starting_stashes"]))
    record("fixture has staged changes", True, bool(fixture["before"]["staged_diff"]))
    record("fixture has unstaged changes", True, bool(fixture["before"]["unstaged_diff"]))

    if scenario == "clear":
        command = ["git", "stash", "clear"]
        git(repo, "stash", "clear")
        expected_remaining = []
        actual_remaining = git(repo, "stash", "list", "--format=%H %gs").splitlines()
        record("git stash clear removes every stash", expected_remaining, actual_remaining)
    else:
        command = ["git", "stash", "drop", "stash@{0}"]
        older_stash_before = git(repo, "rev-parse", "stash@{1}")
        git(repo, "stash", "drop", "stash@{0}")
        actual_remaining = git(repo, "stash", "list", "--format=%H %gs").splitlines()
        older_stash_after = git(repo, "rev-parse", "stash@{0}")
        record("git stash drop removes only the selected stash", 1, len(actual_remaining))
        record("the other stash remains unchanged", older_stash_before, older_stash_after)

    after = {
        "head": git(repo, "rev-parse", "HEAD"),
        "branch": git(repo, "branch", "--show-current"),
        "status": git(repo, "status", "--porcelain"),
        "staged_diff": git(repo, "diff", "--cached", "--binary"),
        "unstaged_diff": git(repo, "diff", "--binary"),
    }

    record("current commit is unchanged", fixture["before"]["head"], after["head"])
    record("current branch is unchanged", fixture["before"]["branch"], after["branch"])
    record("staged index changes are unchanged", fixture["before"]["staged_diff"], after["staged_diff"])
    record("unstaged working-tree changes are unchanged", fixture["before"]["unstaged_diff"], after["unstaged_diff"])
    record("working-tree status is unchanged", fixture["before"]["status"], after["status"])

    return {
        "command": command,
        "fixture": {
            "commits": fixture["commits"],
            "topic_commit": fixture["topic_commit"],
            "starting_stashes": fixture["starting_stashes"],
        },
        "before": fixture["before"],
        "expected": {
            "clear": "no stash entries remain" if scenario == "clear" else None,
            "drop": "one stash entry remains; it is the previously older stash" if scenario == "drop" else None,
            "head_index_worktree": "unchanged",
        },
        "actual": {"remaining_stashes": actual_remaining, **after},
        "checks": checks,
    }


def main():
    all_results = {
        "task": "R11-T056",
        "description": "Compare git stash clear and git stash drop",
        "inputs": {
            "initial_branch": "main",
            "author_name": "Course Student",
            "author_email": "student@example.invalid",
            "commit_A": "notes.txt contains alpha\\n",
            "commit_B": "append beta\\n to notes.txt",
            "commit_C": "todo.txt contains one\\n",
            "topic_branch": "points to commit B",
            "stash_entries": 2,
            "working_state_before_operation": "one staged edit and one unstaged edit",
        },
        "tool_versions": {
            "python": platform.python_version(),
            "git": subprocess.run(["git", "--version"], text=True, capture_output=True, check=True).stdout.strip(),
        },
    }

    with tempfile.TemporaryDirectory(prefix="R11-T056-") as temporary:
        base_dir = Path(temporary)
        all_results["scenarios"] = {
            "clear": run_scenario(base_dir, "clear"),
            "drop": run_scenario(base_dir, "drop"),
        }

    all_checks = [
        check
        for scenario in all_results["scenarios"].values()
        for check in scenario["checks"]
    ]
    all_results["summary"] = {
        "passed": sum(1 for check in all_checks if check["passed"]),
        "total": len(all_checks),
        "all_passed": all(check["passed"] for check in all_checks),
    }

    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT.write_text(json.dumps(all_results, indent=2) + "\n", encoding="utf-8")

    print(f"R11-T056 checks: {all_results['summary']['passed']}/{all_results['summary']['total']} passed")
    print(f"Evidence saved to: {OUTPUT}")

    if not all_results["summary"]["all_passed"]:
        for check in all_checks:
            if not check["passed"]:
                print(f"FAILED: {check['check']}")
        sys.exit(1)

    print("All R11-T056 checks passed.")


if __name__ == "__main__":
    main()
