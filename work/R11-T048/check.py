#!/usr/bin/env python3
"""Verify the README's change-a-branch-base command in an isolated repository."""

import json
import platform
import re
import shlex
import subprocess
import sys
import tempfile
from pathlib import Path


CHECK_DIR = Path(__file__).resolve().parent
REPO_ROOT = CHECK_DIR.parents[1]

INPUTS = {
    "initial_branch": "main",
    "author_name": "Course Student",
    "author_email": "student@example.invalid",
    "commits": [
        {"name": "A", "file": "notes.txt", "content": "alpha\n"},
        {"name": "B", "file": "notes.txt", "append": "beta\n"},
        {"name": "C", "file": "todo.txt", "content": "one\n"},
    ],
    "commit_branches": {"A": "main", "B": "topic", "C": "main"},
    "topic_branch": "topic",
    "guide": "README.md, section: Change a branch base",
}

EXPECTED = {
    "current_branch": "topic",
    "main_points_to": "C",
    "topic_parent": "C",
    "topic_commit": "rewritten B",
    "topic_is_rewritten": True,
    "notes.txt": "alpha\nbeta\n",
    "todo.txt": "one\n",
}


def write_json(path, value):
    path.write_text(json.dumps(value, indent=2, sort_keys=True) + "\n")


def run_git(repo, *args):
    return subprocess.run(
        ["git", *args],
        cwd=repo,
        check=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )


def guide_command():
    readme = (REPO_ROOT / "README.md").read_text()
    assert "[Change a branch base](#change-a-branch-base)" in readme, (
        "README table of contents is missing the Change a branch base link"
    )
    match = re.search(
        r"(?ms)^### Change a branch base\s*\n```sh\n(.*?)\n```",
        readme,
    )
    assert match, "README guide section or shell code fence is missing"

    command = shlex.split(match.group(1).strip())
    assert command == ["git", "rebase", "--onto", "<new_base>", "<old_base>"], (
        f"Unexpected guide command: {command!r}"
    )
    return command


def main():
    write_json(CHECK_DIR / "inputs.json", INPUTS)
    write_json(CHECK_DIR / "expected.json", EXPECTED)
    git_version = subprocess.run(
        ["git", "--version"],
        check=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    ).stdout.strip()
    (CHECK_DIR / "tool-versions.txt").write_text(
        f"Python: {sys.version.split()[0]}\n"
        f"Platform: {platform.platform()}\n"
        f"Git: {git_version}\n"
    )

    command = guide_command()
    with tempfile.TemporaryDirectory(prefix="r11-t048-") as directory:
        temporary_repo = Path(directory)
        repo = temporary_repo
        run_git(repo, "init", "--quiet", "--initial-branch=main")
        run_git(repo, "config", "user.name", INPUTS["author_name"])
        run_git(repo, "config", "user.email", INPUTS["author_email"])

        (repo / "notes.txt").write_text("alpha\n")
        run_git(repo, "add", "notes.txt")
        run_git(repo, "commit", "--quiet", "-m", "A")
        commit_a = run_git(repo, "rev-parse", "HEAD").stdout.strip()
        run_git(repo, "branch", "topic")
        run_git(repo, "switch", "--quiet", "topic")

        with (repo / "notes.txt").open("a") as notes:
            notes.write("beta\n")
        run_git(repo, "commit", "--quiet", "-am", "B")
        commit_b = run_git(repo, "rev-parse", "HEAD").stdout.strip()
        run_git(repo, "switch", "--quiet", "main")

        (repo / "todo.txt").write_text("one\n")
        run_git(repo, "add", "todo.txt")
        run_git(repo, "commit", "--quiet", "-m", "C")
        commit_c = run_git(repo, "rev-parse", "HEAD").stdout.strip()
        run_git(repo, "switch", "--quiet", "topic")

        executable_command = [
            {"<new_base>": commit_c, "<old_base>": commit_a}.get(token, token)
            for token in command
        ]
        operation_output = subprocess.run(
            executable_command,
            cwd=repo,
            check=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
        ).stdout

        actual = {
            "current_branch": run_git(repo, "branch", "--show-current").stdout.strip(),
            "main_commit": run_git(repo, "rev-parse", "main").stdout.strip(),
            "topic_commit": run_git(repo, "rev-parse", "topic").stdout.strip(),
            "topic_parent": run_git(repo, "rev-parse", "topic^").stdout.strip(),
            "topic_is_rewritten": run_git(repo, "rev-parse", "topic").stdout.strip()
            != commit_b,
            "commit_ids": {"A": commit_a, "B": commit_b, "C": commit_c},
            "notes.txt": (repo / "notes.txt").read_text(),
            "todo.txt": (repo / "todo.txt").read_text(),
            "operation_output": operation_output.strip(),
        }
        write_json(CHECK_DIR / "actual.json", actual)
        write_json(
            CHECK_DIR / "results.json",
            {
                "expected": {
                    **EXPECTED,
                    "main_commit": commit_c,
                    "topic_parent": commit_c,
                },
                "actual": actual,
            },
        )

        assert actual["current_branch"] == EXPECTED["current_branch"]
        assert actual["main_commit"] == commit_c
        assert actual["topic_parent"] == commit_c
        assert actual["topic_is_rewritten"] is EXPECTED["topic_is_rewritten"]
        assert actual["notes.txt"] == EXPECTED["notes.txt"]
        assert actual["todo.txt"] == EXPECTED["todo.txt"]

    assert not temporary_repo.exists(), "Temporary repository was not cleaned up"
    print("PASS: README command replayed B onto C; repository state matched expectations.")


if __name__ == "__main__":
    main()
