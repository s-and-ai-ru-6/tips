#!/usr/bin/env python3
"""Check the prerequisites listed for "Show all tracked files" (git ls-files -t).

Each prerequisite in the guide has a matching setup step and assertion:
  - must run inside a work tree (fails outside one);
  - reads the index, not the last commit (staged files show, untracked do
    not, `git rm --cached` hides a file that is still on disk, no commit
    needed at all);
  - the current branch matters only through the index it checks out;
  - output is relative to, and limited to, the current directory;
  - no configuration is needed, and the user's global config is untouched;
  - what the H, S and ? tags mean.

Run from the repository root:  python3 work/R11-T029/check.py
Exit status is 0 only when every check passes. Results are written to
work/R11-T029/evidence.json.
"""
import hashlib
import json
import os
import platform
import subprocess
import sys
import tempfile
from pathlib import Path

TASK = "R11-T029"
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

    def __init__(self, home, ceiling):
        env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        env.update(
            HOME=str(home),
            GIT_CONFIG_NOSYSTEM="1",
            GIT_CONFIG_GLOBAL=str(home / "gitconfig"),
            XDG_CONFIG_HOME=str(home / ".config"),
            GIT_CEILING_DIRECTORIES=str(ceiling),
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


def file_fingerprint(path):
    """Hash of a file, or None if it does not exist."""
    path = Path(path)
    return hashlib.sha256(path.read_bytes()).hexdigest() if path.is_file() else None


def minimal_setup_snippet():
    """The ```sh block from this tip's details in tips.json."""
    tips = json.loads((HERE.parent.parent / "tips.json").read_text())
    entry = next(t for t in tips if t["title"] == "Show all tracked files")
    lines = entry["details"]
    start = lines.index("```sh") + 1
    end = lines.index("```", start)
    return "\n".join(lines[start:end]) + "\n"


def main():
    checker = Checker()
    real_home = Path(os.path.expanduser("~"))
    xdg = Path(os.environ.get("XDG_CONFIG_HOME") or real_home / ".config")
    user_configs = [real_home / ".gitconfig", xdg / "git" / "config"]
    user_configs_before = [file_fingerprint(p) for p in user_configs]

    with tempfile.TemporaryDirectory(prefix="r11-t029-") as tmp:
        root = Path(tmp)
        home = root / "home"
        home.mkdir()
        git = Git(home, ceiling=root)

        # Prerequisite 1: inside a work tree.
        plain = root / "not-a-repo"
        plain.mkdir()
        outside = git(plain, "ls-files", "-t", check=False)
        checker.expect(
            "outside a repository it fails with 'not a git repository'",
            (128, True),
            (outside.returncode, "not a git repository" in outside.stderr),
        )

        # Prerequisite 2: no commit needed, staging is enough.
        empty = root / "empty"
        git(root, "init", "-q", "-b", "main", "empty")
        checker.expect("fresh repository with nothing staged lists nothing", [], git.lines(empty, "ls-files", "-t"))
        (empty / "a.txt").write_bytes(b"a\n")
        git(empty, "add", "a.txt")
        no_head = git(empty, "rev-parse", "--verify", "-q", "HEAD", check=False).returncode != 0
        checker.expect(
            "a staged file is listed while HEAD has no commit yet",
            (["H a.txt"], True),
            (git.lines(empty, "ls-files", "-t"), no_head),
        )

        repo = build_fixture(git, root, "repo")
        checker.expect(
            "on main (commit C) both tracked files are listed",
            ["H notes.txt", "H todo.txt"],
            git.lines(repo, "ls-files", "-t"),
        )

        # Prerequisite 3: it reads the index, not the last commit.
        (repo / "new.txt").write_bytes(b"new\n")
        checker.expect(
            "an untracked file is not listed",
            ["H notes.txt", "H todo.txt"],
            git.lines(repo, "ls-files", "-t"),
        )
        checker.expect(
            "with -o the untracked file appears tagged '?'",
            ["? new.txt"],
            git.lines(repo, "ls-files", "-t", "-o"),
        )
        git(repo, "add", "new.txt")
        checker.expect(
            "after git add (no commit) the file is listed",
            ["H new.txt", "H notes.txt", "H todo.txt"],
            git.lines(repo, "ls-files", "-t"),
        )
        git(repo, "rm", "-q", "--cached", "todo.txt")
        checker.expect(
            "git rm --cached hides todo.txt although it is still on disk",
            (["H new.txt", "H notes.txt"], True),
            (git.lines(repo, "ls-files", "-t"), (repo / "todo.txt").exists()),
        )
        git(repo, "reset", "-q", "--hard")
        (repo / "new.txt").unlink(missing_ok=True)

        # Prerequisite 4: the branch matters only through the index it checks out.
        git(repo, "switch", "-q", "topic")
        checker.expect(
            "on topic (commit B) only notes.txt is listed",
            ["H notes.txt"],
            git.lines(repo, "ls-files", "-t"),
        )
        git(repo, "switch", "-q", "main")

        # Prerequisite 5: paths are relative to, and limited to, the current directory.
        (repo / "docs").mkdir()
        (repo / "docs" / "guide.txt").write_bytes(b"guide\n")
        git(repo, "add", "docs/guide.txt")
        checker.expect(
            "run from docs/ it lists only docs/ entries, relative to docs/",
            ["H guide.txt"],
            git.lines(repo / "docs", "ls-files", "-t"),
        )

        # Tag meanings: S marks a skip-worktree entry.
        git(repo, "update-index", "--skip-worktree", "todo.txt")
        checker.expect(
            "a skip-worktree file is tagged S",
            ["H docs/guide.txt", "H notes.txt", "S todo.txt"],
            git.lines(repo, "ls-files", "-t"),
        )

        # The guide's "Minimal setup" snippet, read from tips.json and run as written.
        snippet = minimal_setup_snippet()
        demo_dir = root / "snippet"
        demo_dir.mkdir()
        ran = subprocess.run(
            ["sh", "-e", "-c", snippet], cwd=demo_dir, env=git.env, capture_output=True, text=True
        )
        checker.expect(
            "the minimal setup snippet prints 'H notes.txt'",
            (0, "H notes.txt"),
            (ran.returncode, ran.stdout.strip().splitlines()[-1] if ran.stdout.strip() else ""),
        )

        # Tag meanings: M marks each stage of an unmerged (conflicted) entry.
        conflict = build_fixture(git, root, "repo-conflict")
        git(conflict, "switch", "-q", "topic")
        (conflict / "notes.txt").write_bytes(b"alpha\nbeta\ntopic\n")
        git(conflict, "commit", "-q", "-am", "topic edit")
        git(conflict, "switch", "-q", "main")
        (conflict / "notes.txt").write_bytes(b"alpha\nbeta\nmain\n")
        git(conflict, "commit", "-q", "-am", "main edit")
        merge = git(conflict, "merge", "-q", "topic", check=False)
        checker.expect(
            "during a merge conflict notes.txt is listed as M once per stage",
            (True, ["M notes.txt", "M notes.txt", "M notes.txt", "H todo.txt"]),
            (merge.returncode != 0, git.lines(conflict, "ls-files", "-t")),
        )

        # Prerequisite 6: no configuration needed; nothing written to global config.
        checker.expect(
            "the isolated global config was never created",
            False,
            (home / "gitconfig").exists(),
        )

        git_version = git.out(root, "--version")
        commands = [c.replace(str(root), "<tmp>") for c in git.log]

    checker.expect(
        "the user's real global Git config files are unchanged",
        user_configs_before,
        [file_fingerprint(p) for p in user_configs],
    )

    evidence = {
        "task": TASK,
        "guide": "Show all tracked files",
        "command": "python3 work/R11-T029/check.py",
        "tool_versions": {
            "git": git_version,
            "python": platform.python_version(),
            "os": platform.system(),
        },
        "fixture": "main: A(notes.txt=alpha) - B(append beta) - C(todo.txt=one); topic at B; "
        "plus an empty repository and a plain directory that is not a repository",
        "commands": commands,
        "checks": [
            # the real ~/.gitconfig hash is personal; record only whether it matched
            {**r, "expected": "unchanged", "actual": "unchanged" if r["passed"] else "changed"}
            if r["check"].startswith("the user's real") else r
            for r in checker.results
        ],
        "passed": not checker.failures,
    }
    (HERE / "evidence.json").write_text(json.dumps(evidence, indent=2) + "\n")

    print(f"\n{len(checker.results) - len(checker.failures)}/{len(checker.results)} checks passed")
    return 1 if checker.failures else 0


if __name__ == "__main__":
    sys.exit(main())
