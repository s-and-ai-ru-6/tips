#!/usr/bin/env python3
"""Guide test for "List unpushed git commits".

Builds a throwaway repository with a local bare remote:

    main:  A - B - C (pushed) - D (not pushed), upstream origin/main
    topic: A - B - E (never pushed, no upstream)

and asserts what each command from the guide reports before and after
`git push`:

    git log --branches --not --remotes   -> D and E, then only E
    git log @{u}..                       -> D, then nothing
    git cherry -v                        -> "+ D", then nothing

Run:  python3 tests/guides/list_unpushed_commits.py
Exits non-zero if any assertion fails or any git step errors.
"""
import os
import subprocess
import sys
import tempfile
from pathlib import Path

FIXED_DATE = "2026-01-01T00:00:00+0000"

# The guide's main command, with a format that gives one hash per line.
UNPUSHED_ARGS = ["log", "--branches", "--not", "--remotes", "--format=%H"]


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

    def lines(self, cwd, *args):
        return self(cwd, *args).stdout.splitlines()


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
    return repo


def run_scenario():
    """Returns (checker, commands, git_version, temp_dir_path).

    A failing git command raises subprocess.CalledProcessError.
    """
    checker = Checker()

    with tempfile.TemporaryDirectory(prefix="guide-unpushed-") as tmp:
        root = Path(tmp)
        home = root / "home"
        home.mkdir()
        git = Git(home)

        repo = build_fixture(git, root, "repo")
        remote = root / "origin.git"
        git(root, "init", "-q", "--bare", "-b", "main", str(remote))
        git(repo, "remote", "add", "origin", remote.as_uri())
        git(repo, "push", "-q", "-u", "origin", "main")

        (repo / "plan.txt").write_bytes(b"plan\n")
        git(repo, "add", "plan.txt")
        git(repo, "commit", "-q", "-m", "D: add plan.txt")
        commit_d = git.out(repo, "rev-parse", "HEAD")

        git(repo, "switch", "-q", "topic")
        (repo / "feature.txt").write_bytes(b"feature\n")
        git(repo, "add", "feature.txt")
        git(repo, "commit", "-q", "-m", "E: add feature.txt")
        commit_e = git.out(repo, "rev-parse", "HEAD")
        git(repo, "switch", "-q", "main")

        # Before pushing D.
        checker.expect(
            "log --branches --not --remotes lists D (main) and E (topic)",
            sorted([commit_d, commit_e]),
            sorted(git.lines(repo, *UNPUSHED_ARGS)),
        )
        checker.expect(
            "log @{u}.. on main lists only D",
            [commit_d],
            git.lines(repo, "log", "--format=%H", "@{u}.."),
        )
        checker.expect(
            "cherry -v on main marks D as not upstream",
            [f"+ {commit_d} D: add plan.txt"],
            git.lines(repo, "cherry", "-v"),
        )
        git(repo, "switch", "-q", "topic")
        no_upstream = git(repo, "log", "@{u}..", check=False)
        checker.expect(
            "log @{u}.. fails on a branch with no upstream",
            True,
            no_upstream.returncode != 0 and "no upstream configured" in no_upstream.stderr,
        )
        git(repo, "switch", "-q", "main")

        # Push main, then ask again.
        git(repo, "push", "-q")
        checker.expect(
            "after push, log --branches --not --remotes lists only E",
            [commit_e],
            git.lines(repo, *UNPUSHED_ARGS),
        )
        checker.expect(
            "after push, log @{u}.. on main is empty",
            [],
            git.lines(repo, "log", "--format=%H", "@{u}.."),
        )
        checker.expect("after push, cherry -v on main is empty", [], git.lines(repo, "cherry", "-v"))

        git_version = git.out(root, "--version")
        commands = [c.replace(str(root), "<tmp>") for c in git.log]
        temp_dir = tmp

    return checker, commands, git_version, temp_dir


def main():
    checker, _, _, _ = run_scenario()
    print(f"\n{len(checker.results) - len(checker.failures)}/{len(checker.results)} checks passed")
    return 1 if checker.failures else 0


if __name__ == "__main__":
    sys.exit(main())
