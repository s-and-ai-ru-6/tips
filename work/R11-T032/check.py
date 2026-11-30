#!/usr/bin/env python3
"""Check the before/after state claims for "Forcefully remove untracked directory".

Builds a throwaway repository (main = A-B-C, topic = B), adds a staged edit,
untracked files, an untracked directory and an ignored file, then runs
`git clean -f -d` and asserts what changed and what did not.

Run from the repository root:  python3 work/R11-T032/check.py
Exit status is 0 only when every check passes. Results are written to
work/R11-T032/evidence.json.
"""
import json
import os
import platform
import subprocess
import sys
import tempfile
from pathlib import Path

TASK = "R11-T032"
HERE = Path(__file__).resolve().parent
FIXED_DATE = "2026-01-01T00:00:00+0000"


class Checker:
    def __init__(self):
        self.results = []

    def expect(self, name, expected, actual):
        passed = expected == actual
        self.results.append(
            {"check": name, "expected": expected, "actual": actual, "passed": passed}
        )
        print(("PASS  " if passed else "FAIL  ") + name)
        if not passed:
            print(f"      expected: {expected!r}\n      actual:   {actual!r}")

    @property
    def failures(self):
        return [r for r in self.results if not r["passed"]]


class Git:
    """Runs git with an isolated config so the user's own settings are never read or changed.

    Needs Git 2.32 or newer (GIT_CONFIG_GLOBAL) and Python 3.8 or newer.
    """

    def __init__(self, home):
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
        self.env = env
        self.log = []

    def __call__(self, cwd, *args, check=True):
        self.log.append("git " + " ".join(args))
        proc = subprocess.run(
            ["git", *args], cwd=cwd, env=self.env, capture_output=True, text=True
        )
        if check and proc.returncode != 0:
            sys.stderr.write(proc.stderr)
            raise subprocess.CalledProcessError(proc.returncode, proc.args, proc.stdout, proc.stderr)
        return proc

    def out(self, cwd, *args):
        return self(cwd, *args).stdout.strip()


def build_fixture(git, root, name):
    """main: A (notes.txt=alpha) - B (append beta) - C (todo.txt=one); topic at B."""
    repo = root / name
    git(root, "init", "-q", "-b", "main", name)
    (repo / "notes.txt").write_bytes(b"alpha\n")
    git(repo, "add", "notes.txt")
    git(repo, "commit", "-q", "-m", "A: create notes.txt")
    (repo / "notes.txt").write_bytes(b"alpha\nbeta\n")
    git(repo, "commit", "-q", "-am", "B: append beta")
    (repo / "todo.txt").write_bytes(b"one\n")
    git(repo, "add", "todo.txt")
    git(repo, "commit", "-q", "-m", "C: add todo.txt")
    git(repo, "branch", "topic", "HEAD~1")

    # Working state the guide talks about.
    (repo / "notes.txt").write_bytes(b"alpha\nbeta\ngamma\n")
    git(repo, "add", "notes.txt")                      # staged edit
    (repo / "scratch.txt").write_bytes(b"temp\n")      # untracked file
    (repo / "build").mkdir()
    (repo / "build" / "out.txt").write_bytes(b"bin\n") # untracked directory
    with open(repo / ".git" / "info" / "exclude", "a") as fh:
        fh.write("*.log\n")
    (repo / "debug.log").write_bytes(b"log\n")         # ignored file
    return repo


def snapshot(git, repo):
    return {
        "HEAD": git.out(repo, "symbolic-ref", "HEAD"),
        "main": git.out(repo, "rev-parse", "main"),
        "main~1": git.out(repo, "rev-parse", "main~1"),
        "topic": git.out(repo, "rev-parse", "topic"),
        "commit_count": git.out(repo, "rev-list", "--count", "main"),
        "index_tree": git.out(repo, "write-tree"),
        "staged": git.out(repo, "diff", "--cached", "--name-only").splitlines(),
    }


def files_on_disk(repo):
    return sorted(
        str(p.relative_to(repo)) for p in repo.rglob("*") if p.is_file() and ".git" not in p.parts
    )


def main():
    checker = Checker()
    with tempfile.TemporaryDirectory(prefix="r11-t032-") as tmp:
        root = Path(tmp)
        home = root / "home"
        home.mkdir()
        git = Git(home)

        # --- main scenario ---------------------------------------------------
        repo = build_fixture(git, root, "repo")
        before = snapshot(git, repo)
        checker.expect(
            "fixture: main has 3 commits and topic is at B (main~1)",
            ("3", before["main~1"]),
            (before["commit_count"], before["topic"]),
        )
        status_before = git.out(repo, "status", "--porcelain").splitlines()
        checker.expect(
            "status before shows the staged edit and two untracked entries",
            ["M  notes.txt", "?? build/", "?? scratch.txt"],
            status_before,
        )

        refused = git(repo, "clean", "-d", check=False)
        checker.expect(
            "clean without -f is refused (clean.requireForce)",
            True,
            refused.returncode != 0 and "requireForce" in refused.stderr,
        )
        checker.expect("refused clean deleted nothing", True, (repo / "scratch.txt").exists())

        preview = git.out(repo, "clean", "-n", "-d").splitlines()
        checker.expect(
            "dry run (-n -d) lists exactly the untracked paths",
            ["Would remove build/", "Would remove scratch.txt"],
            preview,
        )

        removed = git.out(repo, "clean", "-f", "-d").splitlines()
        checker.expect(
            "clean -f -d removes what the dry run listed",
            [line.replace("Would remove", "Removing") for line in preview],
            removed,
        )

        after = snapshot(git, repo)
        checker.expect("HEAD still points at refs/heads/main", before["HEAD"], after["HEAD"])
        checker.expect("main still points at commit C", before["main"], after["main"])
        checker.expect("topic still points at commit B", before["topic"], after["topic"])
        checker.expect("no commits created or removed (still 3)", "3", after["commit_count"])
        checker.expect("index tree unchanged", before["index_tree"], after["index_tree"])
        checker.expect("staged edit still staged", ["notes.txt"], after["staged"])
        checker.expect(
            "only tracked and ignored files remain on disk",
            ["debug.log", "notes.txt", "todo.txt"],
            files_on_disk(repo),
        )
        checker.expect(
            "working-tree notes.txt keeps its staged content",
            "alpha\nbeta\ngamma\n",
            (repo / "notes.txt").read_text(),
        )
        checker.expect(
            "status after shows only the staged edit",
            ["M  notes.txt"],
            git.out(repo, "status", "--porcelain").splitlines(),
        )

        # --- comparison: same fixture without -d ------------------------------
        repo2 = build_fixture(git, root, "repo-no-d")
        git(repo2, "clean", "-f")
        checker.expect(
            "without -d the untracked directory survives",
            ["build/out.txt", "debug.log", "notes.txt", "todo.txt"],
            files_on_disk(repo2),
        )

        # --- comparison: adding -x also removes ignored files -----------------
        repo3 = build_fixture(git, root, "repo-with-x")
        git(repo3, "clean", "-f", "-d", "-x")
        checker.expect(
            "with -x the ignored file is removed as well",
            ["notes.txt", "todo.txt"],
            files_on_disk(repo3),
        )

        # --- an untracked nested repository needs -f twice ----------------------
        repo4 = build_fixture(git, root, "repo-nested")
        git(repo4, "init", "-q", "-b", "main", "vendor")
        (repo4 / "vendor" / "lib.txt").write_bytes(b"lib\n")
        git(repo4, "clean", "-f", "-d")
        checker.expect(
            "clean -f -d keeps an untracked nested repository",
            True,
            (repo4 / "vendor" / "lib.txt").exists(),
        )
        git(repo4, "clean", "-f", "-f", "-d")
        checker.expect(
            "clean -f -f -d removes it",
            False,
            (repo4 / "vendor").exists(),
        )

        git_version = git.out(root, "--version")
        commands = [c.replace(str(root), "<tmp>") for c in git.log]

    evidence = {
        "task": TASK,
        "guide": "Forcefully remove untracked directory",
        "command": "python3 work/R11-T032/check.py",
        "tool_versions": {
            "git": git_version,
            "python": platform.python_version(),
            "os": platform.system(),
        },
        "fixture": "main: A(notes.txt=alpha) - B(append beta) - C(todo.txt=one); topic at B; "
        "staged edit to notes.txt; untracked scratch.txt and build/out.txt; ignored debug.log",
        "commands": commands,
        "checks": checker.results,
        "passed": not checker.failures,
    }
    (HERE / "evidence.json").write_text(json.dumps(evidence, indent=2) + "\n")

    print(f"\n{len(checker.results) - len(checker.failures)}/{len(checker.results)} checks passed")
    return 1 if checker.failures else 0


if __name__ == "__main__":
    sys.exit(main())
