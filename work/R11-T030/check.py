#!/usr/bin/env python3
"""Check the worked exercise for "Prunes references to remove branches that
have been deleted in the remote." (git fetch -p / git remote prune origin).

Scenario: main and topic are pushed to a local bare remote; a second clone
deletes topic on the remote. The check confirms each answer in the guide's
exercise against real Git state: plain `git fetch` keeps the stale
origin/topic; `git fetch -p` removes exactly refs/remotes/origin/topic and
nothing else; the local topic branch, its commits, HEAD, the index and the
working tree are unchanged; `git remote prune origin` gives the same result.

Run from the repository root:  python3 work/R11-T030/check.py
Exit status is 0 only when every check passes. Results are written to
work/R11-T030/evidence.json.
"""
import json
import os
import platform
import subprocess
import sys
import tempfile
from pathlib import Path

TASK = "R11-T030"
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


def refs(git, repo):
    return set(git.lines(repo, "for-each-ref", "--format=%(refname)"))


def state(git, repo):
    """Everything besides remote-tracking refs that the exercise says stays the same."""
    return {
        "HEAD": git.out(repo, "symbolic-ref", "HEAD"),
        "main": git.out(repo, "rev-parse", "main"),
        "topic": git.out(repo, "rev-parse", "topic"),
        "index_tree": git.out(repo, "write-tree"),
        "status": git.lines(repo, "status", "--porcelain"),
    }


def main():
    checker = Checker()
    with tempfile.TemporaryDirectory(prefix="r11-t030-") as tmp:
        root = Path(tmp)
        home = root / "home"
        home.mkdir()
        git = Git(home)

        repo = build_fixture(git, root, "repo")
        commit_b = git.out(repo, "rev-parse", "topic")
        remote = root / "origin.git"
        git(root, "init", "-q", "--bare", "-b", "main", str(remote))
        git(repo, "remote", "add", "origin", remote.as_uri())
        git(repo, "push", "-q", "-u", "origin", "main", "topic")

        # A second clone (for the `git remote prune` comparison) taken before the deletion.
        git(root, "clone", "-q", remote.as_uri(), "repo2")
        repo2 = root / "repo2"

        # A third clone with fetch.prune set, for the caveat in answer 1.
        git(root, "clone", "-q", remote.as_uri(), "repo3")
        repo3 = root / "repo3"
        git(repo3, "config", "fetch.prune", "true")
        git(root, "clone", "-q", remote.as_uri(), "repo4")
        repo4 = root / "repo4"
        git(repo4, "config", "remote.origin.prune", "true")

        # A teammate deletes topic on the remote.
        git(root, "clone", "-q", remote.as_uri(), "teammate")
        git(root / "teammate", "push", "-q", "origin", "--delete", "topic")

        # Plain fetch: the stale remote-tracking ref stays.
        git(repo, "fetch", "-q")
        checker.expect(
            "plain git fetch keeps the stale origin/topic",
            True,
            "refs/remotes/origin/topic" in refs(git, repo),
        )

        # The exercise: predict, run git fetch -p, explain.
        refs_before, state_before = refs(git, repo), state(git, repo)
        fetch = git(repo, "fetch", "-p")
        refs_after, state_after = refs(git, repo), state(git, repo)

        checker.expect(
            "git fetch -p reports origin/topic as deleted",
            True,
            "[deleted]" in fetch.stderr and "origin/topic" in fetch.stderr,
        )
        checker.expect(
            "the only ref removed is refs/remotes/origin/topic",
            ["refs/remotes/origin/topic"],
            sorted(refs_before - refs_after),
        )
        checker.expect("no ref was added", [], sorted(refs_after - refs_before))
        checker.expect("local topic still points at commit B", commit_b, state_after["topic"])
        checker.expect(
            "HEAD, main, index and working tree unchanged",
            state_before,
            state_after,
        )
        checker.expect(
            "commit B is still reachable from local topic and main",
            (0, 0),
            (
                git(repo, "merge-base", "--is-ancestor", commit_b, "topic", check=False).returncode,
                git(repo, "merge-base", "--is-ancestor", commit_b, "main", check=False).returncode,
            ),
        )
        topic_vv = [l for l in git.lines(repo, "branch", "-vv") if l[2:].startswith("topic ")]
        checker.expect(
            "git branch -vv marks topic's upstream as gone",
            True,
            len(topic_vv) == 1 and "[origin/topic: gone]" in topic_vv[0],
        )

        # Caveat: with fetch.prune=true a plain fetch prunes too.
        git(repo3, "fetch", "-q")
        checker.expect(
            "with fetch.prune=true a plain git fetch already removes origin/topic",
            False,
            "refs/remotes/origin/topic" in refs(git, repo3),
        )
        git(repo4, "fetch", "-q")
        checker.expect(
            "with remote.origin.prune=true a plain git fetch removes it too",
            False,
            "refs/remotes/origin/topic" in refs(git, repo4),
        )

        # Alternative from the guide: git remote prune origin, in the other clone.
        checker.expect(
            "second clone still has the stale origin/topic",
            True,
            "refs/remotes/origin/topic" in refs(git, repo2),
        )
        dry = git.out(repo2, "remote", "prune", "--dry-run", "origin")
        checker.expect(
            "remote prune --dry-run names origin/topic without removing it",
            (True, True),
            ("[would prune] origin/topic" in dry, "refs/remotes/origin/topic" in refs(git, repo2)),
        )
        refs2_before = refs(git, repo2)
        git(repo2, "remote", "prune", "origin")
        checker.expect(
            "git remote prune origin removes the same single ref",
            ["refs/remotes/origin/topic"],
            sorted(refs2_before - refs(git, repo2)),
        )

        git_version = git.out(root, "--version")
        commands = [c.replace(str(root), "<tmp>") for c in git.log]

    evidence = {
        "task": TASK,
        "guide": "Prunes references to remove branches that have been deleted in the remote.",
        "command": "python3 work/R11-T030/check.py",
        "tool_versions": {
            "git": git_version,
            "python": platform.python_version(),
            "os": platform.system(),
        },
        "fixture": "main: A(notes.txt=alpha) - B(append beta) - C(todo.txt=one); topic at B; "
        "main and topic pushed to a bare file:// origin; a second clone deletes topic on origin",
        "commands": commands,
        "checks": checker.results,
        "passed": not checker.failures,
    }
    (HERE / "evidence.json").write_text(json.dumps(evidence, indent=2) + "\n")

    print(f"\n{len(checker.results) - len(checker.failures)}/{len(checker.results)} checks passed")
    return 1 if checker.failures else 0


if __name__ == "__main__":
    sys.exit(main())
