#!/usr/bin/env python3

import os
import platform
import subprocess
import sys
import tempfile
from pathlib import Path


EVIDENCE_DIR = Path(__file__).resolve().parent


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


def commit(repo, message, author_name=None, author_email=None):
    env = os.environ.copy()
    if author_name is not None:
        env["GIT_AUTHOR_NAME"] = author_name
    if author_email is not None:
        env["GIT_AUTHOR_EMAIL"] = author_email
    git(repo, "commit", "-m", message, env=env)


def write_evidence(lines):
    (EVIDENCE_DIR / "inputs.txt").write_text(
        "Repository: temporary local repository\n"
        "Branch: main\n"
        "Author: Course Student <student@example.invalid>\n"
        "Commits: A=alpha in notes.txt, B=append beta, C=todo.txt\n"
        "Additional branch: topic from B\n"
        "Files: release notes.txt and sample data/\n"
        "Operation: git commit --amend --author='Course Student <student@example.invalid>'\n",
        encoding="utf-8",
    )
    (EVIDENCE_DIR / "expected-vs-actual.txt").write_text(
        "\n".join(lines) + "\n",
        encoding="utf-8",
    )
    git_version = run(["git", "--version"]).stdout.strip()
    python_version = sys.version.replace("\n", " ")
    (EVIDENCE_DIR / "tool-versions.txt").write_text(
        f"git: {git_version}\n"
        f"python: Python {platform.python_version()} ({python_version})\n",
        encoding="utf-8",
    )


def main():
    evidence = []

    with tempfile.TemporaryDirectory(prefix="R11-T045-") as temp_dir:
        repo = Path(temp_dir) / "repo"
        repo.mkdir()
        git(repo, "init", "-b", "main")
        git(repo, "config", "user.name", "Course Student")
        git(repo, "config", "user.email", "student@example.invalid")

        (repo / "notes.txt").write_text("alpha\n", encoding="utf-8")
        git(repo, "add", "--", "notes.txt")
        commit(repo, "A")
        commit_a = git(repo, "rev-parse", "HEAD").stdout.strip()

        with (repo / "notes.txt").open("a", encoding="utf-8") as notes:
            notes.write("beta\n")
        git(repo, "add", "--", "notes.txt")
        commit(repo, "B")
        commit_b = git(repo, "rev-parse", "HEAD").stdout.strip()

        git(repo, "branch", "topic", commit_b)

        (repo / "todo.txt").write_text("one\n", encoding="utf-8")
        git(repo, "add", "--", "todo.txt")
        commit(repo, "C")
        commit_c = git(repo, "rev-parse", "HEAD").stdout.strip()

        main_commits = git(
            repo, "rev-list", "--reverse", "main"
        ).stdout.splitlines()
        evidence.append(
            f"Expected main commit count: 3; actual: {len(main_commits)}"
        )
        assert len(main_commits) == 3
        evidence.append(
            f"Expected main tip: {commit_c}; actual HEAD: "
            f"{git(repo, 'rev-parse', 'HEAD').stdout.strip()}"
        )
        assert main_commits[-1] == commit_c
        evidence.append(
            f"Expected B object: {commit_b}; actual topic start: {commit_b}"
        )
        assert git(repo, "merge-base", "main", "topic").stdout.strip() == commit_b

        git(repo, "switch", "topic")
        (repo / "release notes.txt").write_text(
            "release candidate\n", encoding="utf-8"
        )
        (repo / "sample data").mkdir()
        (repo / "sample data" / "items.txt").write_text(
            "sample\n", encoding="utf-8"
        )

        git(repo, "add", "--", "release notes.txt", "sample data")
        commit(
            repo,
            "Add spaced paths",
            author_name="Temporary Author",
            author_email="temporary@example.invalid",
        )
        before_amend = git(repo, "rev-parse", "HEAD").stdout.strip()

        git(
            repo,
            "commit",
            "--amend",
            "--author=Course Student <student@example.invalid>",
            "--no-edit",
        )
        amended = git(repo, "rev-parse", "HEAD").stdout.strip()
        author = git(repo, "show", "-s", "--format=%an <%ae>", amended).stdout.strip()

        evidence.append(
            "Expected author after amend: Course Student <student@example.invalid>; "
            f"actual: {author}"
        )
        assert author == "Course Student <student@example.invalid>"
        evidence.append(
            f"Expected amended commit to differ from before-amend object {before_amend}; "
            f"actual amended object: {amended}"
        )
        assert amended != before_amend
        evidence.append(
            f"Expected topic parent: {commit_b}; actual: "
            f"{git(repo, 'rev-parse', 'HEAD^').stdout.strip()}"
        )
        assert git(repo, "rev-parse", "HEAD^").stdout.strip() == commit_b

        status = git(repo, "status", "--porcelain").stdout
        evidence.append(
            f"Expected clean spaced-path commit; actual status: {status.strip() or 'clean'}"
        )
        assert status == ""
        evidence.append(
            "Expected spaced paths to remain distinct; "
            f"actual release notes.txt={ (repo / 'release notes.txt').read_text().strip()!r }, "
            "sample data/items.txt="
            f"{ (repo / 'sample data' / 'items.txt').read_text().strip()!r }"
        )
        assert (repo / "release notes.txt").read_text(encoding="utf-8") == "release candidate\n"
        assert (repo / "sample data" / "items.txt").read_text(encoding="utf-8") == "sample\n"
        evidence.append(
            f"Dynamic commit IDs: A={commit_a}, B={commit_b}, C={commit_c}"
        )

    write_evidence(evidence)
    print("R11-T045 check passed")


if __name__ == "__main__":
    try:
        main()
    except (AssertionError, subprocess.SubprocessError) as error:
        write_evidence([f"FAIL: {error}"])
        print(f"R11-T045 check failed: {error}", file=sys.stderr)
        raise SystemExit(1)
