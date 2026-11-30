#!/usr/bin/env python3
"""Recovery exercise for "Find out branches containing commit-hash".

Scenario: commit D exists only on branch `topic`. `git branch -a --contains D`
shows that no other branch (local or remote-tracking) holds it, yet `topic`
gets force-deleted. The check recovers D from the HEAD reflog, confirms the
recovered tree matches the saved one, and asserts what this recovery does
NOT bring back (the branch's upstream setting and its own reflog, and the
commit itself once the reflog has expired and gc has pruned it).

Run from the repository root:  python3 work/R11-T033/check.py
Exit status is 0 only when every check passes. Results are written to
work/R11-T033/evidence.json.
"""
import json
import os
import platform
import re
import subprocess
import sys
import tempfile
from pathlib import Path

TASK = "R11-T033"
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


def build_scenario(git, root, name):
    """Fixture plus a bare remote holding main, and commit D that only topic has."""
    repo = build_fixture(git, root, name)
    remote = root / (name + "-origin.git")
    git(root, "init", "-q", "--bare", "-b", "main", str(remote))
    git(repo, "remote", "add", "origin", remote.as_uri())
    git(repo, "push", "-q", "-u", "origin", "main")

    git(repo, "switch", "-q", "topic")
    (repo / "feature.txt").write_bytes(b"feature\n")
    git(repo, "add", "feature.txt")
    git(repo, "commit", "-q", "-m", "D: add feature.txt")
    git(repo, "branch", "-q", "--set-upstream-to=origin/main")
    git(repo, "switch", "-q", "main")
    return repo


def branches(output):
    """Turn `git branch` output into plain names ("* main" -> "main")."""
    names = []
    for line in output.splitlines():
        line = line.strip()
        if line.startswith("* "):
            line = line[2:]
        if line:
            names.append(line)
    return names


def main():
    checker = Checker()
    with tempfile.TemporaryDirectory(prefix="r11-t033-") as tmp:
        root = Path(tmp)
        home = root / "home"
        home.mkdir()
        git = Git(home)

        repo = build_scenario(git, root, "repo")
        commit_c = git.out(repo, "rev-parse", "main")
        commit_d = git.out(repo, "rev-parse", "topic")
        saved_tree = git.out(repo, "rev-parse", "topic^{tree}")

        # 1. The guide's command, used as a safety check before deleting.
        checker.expect(
            "branch --contains D lists only topic",
            ["topic"],
            branches(git.out(repo, "branch", "--contains", commit_d)),
        )
        checker.expect(
            "branch -a --contains D: no remote-tracking branch has D either",
            ["topic"],
            branches(git.out(repo, "branch", "-a", "--contains", commit_d)),
        )
        checker.expect(
            "tag --contains D: no tag holds D",
            [],
            git.lines(repo, "tag", "--contains", commit_d),
        )
        checker.expect(
            "branch -a --contains C: main and origin/main both hold C",
            ["main", "remotes/origin/main"],
            branches(git.out(repo, "branch", "-a", "--contains", commit_c)),
        )
        checker.expect(
            "topic has an upstream before the mistake",
            "refs/heads/main",
            git.out(repo, "config", "--get", "branch.topic.merge"),
        )
        reflog_before = git.out(repo, "reflog", "show", "--format=%H", "refs/heads/topic").splitlines()
        checker.expect("topic's own reflog has 2 entries (created, commit D)", 2, len(reflog_before))

        # 2. The mistake: force-delete the only branch that holds D.
        deleted = git.out(repo, "branch", "-D", "topic")
        match = re.fullmatch(r"Deleted branch topic \(was ([0-9a-f]{7,})\)\.", deleted)
        checker.expect(
            "branch -D prints the abbreviated hash of D",
            True,
            bool(match) and commit_d.startswith(match.group(1)),
        )
        checker.expect(
            "after deletion no branch contains D",
            [],
            branches(git.out(repo, "branch", "-a", "--contains", commit_d)),
        )

        # 3. Recovery: find D in the HEAD reflog (topic was checked out when D was made).
        found = None
        for line in git.out(repo, "log", "-g", "--format=%H %s", "HEAD").splitlines():
            sha, subject = line.split(" ", 1)
            if subject == "D: add feature.txt":
                found = sha
                break
        checker.expect("HEAD reflog still records commit D", commit_d, found)
        checker.expect(
            "in this scenario D is HEAD@{1} (switching back to main came after it)",
            commit_d,
            git.out(repo, "rev-parse", "HEAD@{1}"),
        )
        git(repo, "branch", "topic", found)

        checker.expect("recovered topic points at D", commit_d, git.out(repo, "rev-parse", "topic"))
        checker.expect(
            "recovered tree matches the saved tree hash",
            saved_tree,
            git.out(repo, "rev-parse", "topic^{tree}"),
        )
        checker.expect(
            "feature.txt content is back",
            "feature\n",
            git(repo, "show", "topic:feature.txt").stdout,
        )
        git(repo, "switch", "-q", "topic")
        checker.expect(
            "after switching to the recovered topic, the working tree is D's files and clean",
            ("alpha\nbeta\n", "feature\n", False, []),
            (
                (repo / "notes.txt").read_text(),
                (repo / "feature.txt").read_text(),
                (repo / "todo.txt").exists(),
                git.lines(repo, "status", "--porcelain"),
            ),
        )
        git(repo, "switch", "-q", "main")
        checker.expect(
            "branch --contains D lists topic again",
            ["topic"],
            branches(git.out(repo, "branch", "--contains", commit_d)),
        )

        # 4. What this recovery does not restore.
        checker.expect(
            "upstream setting is gone (branch.topic.merge unset)",
            1,
            git(repo, "config", "--get", "branch.topic.merge", check=False).returncode,
        )
        reflog_after = git.out(repo, "reflog", "show", "--format=%H", "refs/heads/topic").splitlines()
        checker.expect("topic's old reflog is gone (only the re-creation entry)", 1, len(reflog_after))

        # 5. Once reflogs expire and gc prunes, the commit cannot be recovered at all.
        repo2 = build_scenario(git, root, "repo-pruned")
        lost = git.out(repo2, "rev-parse", "topic")
        git(repo2, "branch", "-D", "topic")
        git(repo2, "reflog", "expire", "--expire=now", "--expire-unreachable=now", "--all")
        git(repo2, "gc", "-q", "--prune=now")
        checker.expect(
            "after reflog expiry + gc the commit object no longer exists",
            True,
            git(repo2, "cat-file", "-e", lost + "^{commit}", check=False).returncode != 0,
        )

        # 6. A tag is not a branch: it keeps D alive even when branch -a --contains is empty.
        repo3 = build_scenario(git, root, "repo-tagged")
        tagged = git.out(repo3, "rev-parse", "topic")
        git(repo3, "tag", "keep", tagged)
        git(repo3, "branch", "-D", "topic")
        checker.expect(
            "with a tag on D, branch -a --contains D is empty but tag --contains lists it",
            ([], ["keep"]),
            (
                branches(git.out(repo3, "branch", "-a", "--contains", tagged)),
                git.lines(repo3, "tag", "--contains", tagged),
            ),
        )
        checker.expect(
            "and D is still reachable from all refs",
            True,
            tagged in git.lines(repo3, "rev-list", "--all"),
        )

        git_version = git.out(root, "--version")
        commands = [c.replace(str(root), "<tmp>") for c in git.log]

    evidence = {
        "task": TASK,
        "guide": "Find out branches containing commit-hash",
        "command": "python3 work/R11-T033/check.py",
        "tool_versions": {
            "git": git_version,
            "python": platform.python_version(),
            "os": platform.system(),
        },
        "fixture": "main: A(notes.txt=alpha) - B(append beta) - C(todo.txt=one); topic at B; "
        "bare origin (file://) holding main; D(feature.txt=feature) committed on topic only; "
        "topic upstream set to origin/main",
        "commands": commands,
        "checks": checker.results,
        "passed": not checker.failures,
    }
    (HERE / "evidence.json").write_text(json.dumps(evidence, indent=2) + "\n")

    print(f"\n{len(checker.results) - len(checker.failures)}/{len(checker.results)} checks passed")
    return 1 if checker.failures else 0


if __name__ == "__main__":
    sys.exit(main())
