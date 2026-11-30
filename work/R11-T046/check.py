#!/usr/bin/env python3

import os
import platform
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
EVIDENCE = Path(__file__).resolve().parent


def run(command, cwd=None, env=None, check=True):
    result = subprocess.run(
        command,
        cwd=cwd,
        env=env,
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    if check and result.returncode != 0:
        raise AssertionError(
            f"Command failed ({result.returncode}): {command}\n"
            f"stdout:\n{result.stdout}\n"
            f"stderr:\n{result.stderr}"
        )
    return result


def git(repo, *arguments, env=None, check=True):
    return run(["git", *arguments], cwd=repo, env=env, check=check)


def write_evidence(lines):
    (EVIDENCE / "inputs.txt").write_text(
        "Repository: temporary local repository\n"
        "Branch: main\n"
        "Author: Course Student <student@example.invalid>\n"
        "Commits: A creates notes.txt with alpha; B appends beta; C adds todo.txt with one\n"
        "Additional branch: topic at B\n"
        "Comparison: gawk output format versus portable awk output format\n",
        encoding="utf-8",
    )
    (EVIDENCE / "expected-vs-actual.txt").write_text(
        "\n".join(lines) + "\n",
        encoding="utf-8",
    )
    (EVIDENCE / "tool-versions.txt").write_text(
        f"git: {run(['git', '--version']).stdout.strip()}\n"
        f"python: Python {platform.python_version()} ({sys.version.strip()})\n"
        f"awk: {shutil.which('awk') or 'not found'}\n"
        f"gawk: {shutil.which('gawk') or 'not found'}\n",
        encoding="utf-8",
    )


def main():
    evidence = []

    with tempfile.TemporaryDirectory(prefix="R11-T046-") as temp_dir:
        repo = Path(temp_dir) / "repo"
        repo.mkdir()
        git(repo, "init", "-b", "main")
        git(repo, "config", "user.name", "Course Student")
        git(repo, "config", "user.email", "student@example.invalid")

        (repo / "notes.txt").write_text("alpha\n", encoding="utf-8")
        git(repo, "add", "--", "notes.txt")
        git(repo, "commit", "-m", "A")
        commit_a = git(repo, "rev-parse", "HEAD").stdout.strip()

        with (repo / "notes.txt").open("a", encoding="utf-8") as notes:
            notes.write("beta\n")
        git(repo, "add", "--", "notes.txt")
        git(repo, "commit", "-m", "B")
        commit_b = git(repo, "rev-parse", "HEAD").stdout.strip()

        git(repo, "branch", "topic", commit_b)

        (repo / "todo.txt").write_text("one\n", encoding="utf-8")
        git(repo, "add", "--", "todo.txt")
        git(repo, "commit", "-m", "C")
        commit_c = git(repo, "rev-parse", "HEAD").stdout.strip()

        commits = git(repo, "rev-list", "--reverse", "main").stdout.splitlines()
        evidence.append(
            f"Expected main commit count: 3; actual: {len(commits)}"
        )
        assert len(commits) == 3
        evidence.append(
            f"Expected topic tip: {commit_b}; actual: "
            f"{git(repo, 'rev-parse', 'topic').stdout.strip()}"
        )
        assert git(repo, "rev-parse", "topic").stdout.strip() == commit_b
        evidence.append(
            f"Expected merge base for topic/main: {commit_b}; actual: "
            f"{git(repo, 'merge-base', 'main', 'topic').stdout.strip()}"
        )
        assert git(repo, "merge-base", "main", "topic").stdout.strip() == commit_b

        git(repo, "switch", "topic")
        topic_tree = git(repo, "ls-tree", "-r", "--name-only", "HEAD").stdout.splitlines()
        evidence.append(
            "Expected topic files: ['notes.txt']; "
            f"actual: {topic_tree}"
        )
        assert topic_tree == ["notes.txt"]
        assert (repo / "notes.txt").read_text(encoding="utf-8") == "alpha\nbeta\n"

        git(repo, "switch", "main")
        main_tree = git(repo, "ls-tree", "-r", "--name-only", "HEAD").stdout.splitlines()
        evidence.append(
            "Expected main files: ['notes.txt', 'todo.txt']; "
            f"actual: {main_tree}"
        )
        assert main_tree == ["notes.txt", "todo.txt"]

        awk_script = (
            r"{ add += $1; subs += $2; loc += $1 - $2 } "
            r'END { printf "added lines: %s, removed lines: %s, total lines: %s\n", add, subs, loc }'
        )
        awk_result = run(
            ["bash", "-lc",
             f"git log --author='Course Student' --pretty=tformat: --numstat | awk '{awk_script}' -"],
            cwd=repo,
        )
        expected = "added lines: 3, removed lines: 0, total lines: 3"
        evidence.append(
            f"Expected portable awk total: {expected}; actual: {awk_result.stdout.strip()}"
        )
        assert awk_result.stdout.strip() == expected

        gawk_path = shutil.which("gawk")
        if gawk_path:
            gawk_script = (
                r"{ add += $1; subs += $2; loc += $1 - $2 } "
                r'END { printf "added lines: %s removed lines: %s total lines: %s\n", add, subs, loc }'
            )
            gawk_result = run(
                ["bash", "-lc",
                 f"git log --author='Course Student' --pretty=tformat: --numstat | gawk '{gawk_script}' -"],
                cwd=repo,
            )
            evidence.append(
                "Expected gawk/awk totals to be equivalent with documented separator "
                f"difference; gawk actual: {gawk_result.stdout.strip()}"
            )
            assert gawk_result.stdout.strip() == "added lines: 3 removed lines: 0 total lines: 3"
        else:
            evidence.append(
                "gawk is not installed in the test environment; portability is asserted "
                "through the awk workflow and the guide states the gawk precondition."
            )

        evidence.append(
            f"Dynamic commit IDs: A={commit_a}, B={commit_b}, C={commit_c}"
        )

    import json

    tips = json.loads((ROOT / "tips.json").read_text(encoding="utf-8"))
    tip = next(
        item for item in tips
        if item["title"] == "Show how many lines does an author contribute"
    )
    assert "comparison" in tip
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    assert "**Comparison:**" in readme
    assert "| GNU awk |" in readme
    assert "| Portable awk |" in readme

    write_evidence(evidence)
    print("R11-T046 check passed")


if __name__ == "__main__":
    try:
        main()
    except (AssertionError, subprocess.SubprocessError) as error:
        write_evidence([f"FAIL: {error}"])
        print(f"R11-T046 check failed: {error}", file=sys.stderr)
        raise SystemExit(1)
