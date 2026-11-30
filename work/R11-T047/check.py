#!/usr/bin/env python3

import os
import pathlib
import subprocess
import sys
import tempfile


ROOT = pathlib.Path(__file__).resolve().parents[2]
EVIDENCE = pathlib.Path(__file__).resolve().parent


def run(command, *, cwd=None, env=None, text=True):
    result = subprocess.run(
        command,
        cwd=cwd,
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=text,
    )
    return result


def git(repo, *args, env=None):
    return run(["git", *args], cwd=repo, env=env)


def require(condition, message):
    if not condition:
        print(f"FAIL: {message}", file=sys.stderr)
        raise AssertionError(message)


def main():
    evidence_lines = []
    with tempfile.TemporaryDirectory(prefix="R11-T047-") as temp:
        temp_path = pathlib.Path(temp)
        repo = temp_path / "repo"
        home = temp_path / "home"
        home.mkdir()
        env = os.environ.copy()
        env["HOME"] = str(home)
        env["GIT_CONFIG_NOSYSTEM"] = "1"

        init = run(["git", "init", "-b", "main", str(repo)], env=env)
        require(init.returncode == 0, "git init failed")
        git(repo, "config", "user.name", "Course Student", env=env)
        git(repo, "config", "user.email", "student@example.invalid", env=env)

        (repo / "notes.txt").write_text("alpha\n", encoding="utf-8")
        git(repo, "add", "notes.txt", env=env)
        commit_a = git(repo, "commit", "-m", "A", env=env)
        require(commit_a.returncode == 0, "commit A failed")
        commit_a_id = git(repo, "rev-parse", "HEAD", env=env).stdout.strip()

        with (repo / "notes.txt").open("a", encoding="utf-8") as notes:
            notes.write("beta\n")
        git(repo, "add", "notes.txt", env=env)
        commit_b = git(repo, "commit", "-m", "B", env=env)
        require(commit_b.returncode == 0, "commit B failed")
        commit_b_id = git(repo, "rev-parse", "HEAD", env=env).stdout.strip()

        branch_topic = git(repo, "branch", "topic", "HEAD", env=env)
        require(branch_topic.returncode == 0, "topic branch creation failed")

        (repo / "todo.txt").write_text("one\n", encoding="utf-8")
        git(repo, "add", "todo.txt", env=env)
        commit_c = git(repo, "commit", "-m", "C", env=env)
        require(commit_c.returncode == 0, "commit C failed")
        commit_c_id = git(repo, "rev-parse", "HEAD", env=env).stdout.strip()

        alias = "!f() { git reset --hard $(git rev-parse --abbrev-ref HEAD)@{${1-1}}; }; f"
        config_alias = git(repo, "config", "--global", "alias.undo", alias, env=env)
        require(config_alias.returncode == 0, "alias configuration failed")

        inputs = (
            "Setup: main, Course Student <student@example.invalid>, commits A/B/C\n"
            "A: notes.txt contains alpha\\n\n"
            "B: notes.txt appends beta\\n\n"
            "C: todo.txt contains one\\n\n"
            "Branch topic created at B\n"
            "Bad command: git undo 2 while checked out on topic\n"
            "Correction: git undo 1 while checked out on main\n"
        )
        evidence_lines.append(inputs)

        switch_topic = git(repo, "switch", "topic", env=env)
        require(switch_topic.returncode == 0, "switch to topic failed")
        bad = git(repo, "undo", "2", env=env)
        require(bad.returncode != 0, "bad case unexpectedly succeeded")
        require(
            "entries" in bad.stderr.lower() or "revision" in bad.stderr.lower(),
            "bad case did not fail on an unavailable reflog entry",
        )

        topic_head = git(repo, "rev-parse", "HEAD", env=env).stdout.strip()
        require(topic_head == commit_b_id, "bad case changed topic HEAD")
        require(
            (repo / "notes.txt").read_text(encoding="utf-8") == "alpha\nbeta\n",
            "bad case changed notes.txt",
        )
        require(not (repo / "todo.txt").exists(), "bad case unexpectedly has todo.txt")

        switch_main = git(repo, "switch", "main", env=env)
        require(switch_main.returncode == 0, "switch to main failed")
        repaired = git(repo, "undo", "1", env=env)
        require(repaired.returncode == 0, "repaired case failed")

        main_head = git(repo, "rev-parse", "HEAD", env=env).stdout.strip()
        require(main_head == commit_b_id, "repaired case did not reset main to commit B")
        require(main_head != commit_c_id, "repaired case did not undo commit C")
        require(
            (repo / "notes.txt").read_text(encoding="utf-8") == "alpha\nbeta\n",
            "repaired case did not preserve B state",
        )
        require(not (repo / "todo.txt").exists(), "repaired case retained todo.txt")

        import json
        with (ROOT / "tips.json").open(encoding="utf-8") as source:
            tips = json.load(source)
        undo_tip = next(item for item in tips if item["title"] == "Alias: git undo")
        require(
            undo_tip["tip"] == "git config --global alias.undo '!f() { git reset --hard $(git rev-parse --abbrev-ref HEAD)@{${1-1}}; }; f'",
            "tips.json alias changed unexpectedly",
        )
        readme = (ROOT / "README.md").read_text(encoding="utf-8")
        require("### Alias: git undo" in readme, "README alias section missing")
        require("**Trigger:**" in readme and "**Correction:**" in readme, "README troubleshooting missing")
        require(alias in readme, "README does not contain the alias command")

        expected_actual = (
            "Dynamic commit IDs:\n"
            f"A={commit_a_id}\nB={commit_b_id}\nC={commit_c_id}\n\n"
            "Bad case:\n"
            f"Expected: nonzero exit and topic HEAD remains B\n"
            f"Actual: exit {bad.returncode}; topic HEAD {topic_head}; stderr category contains "
            f"{'entries' if 'entries' in bad.stderr.lower() else 'a reflog/revision error'}\n\n"
            "Repaired case:\n"
            "Expected: zero exit; main HEAD equals B; todo.txt absent\n"
            f"Actual: exit {repaired.returncode}; main HEAD {main_head}; "
            f"todo.txt {'absent' if not (repo / 'todo.txt').exists() else 'present'}\n"
        )
        evidence_lines.append(expected_actual)

    git_version = run(["git", "--version"], env=os.environ.copy()).stdout.strip()
    python_version = (
        f"Python {sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}"
    )
    (EVIDENCE / "tool_versions.txt").write_text(
        f"{git_version}\n{python_version}\n", encoding="utf-8"
    )
    (EVIDENCE / "inputs.txt").write_text(evidence_lines[0], encoding="utf-8")
    (EVIDENCE / "expected_actual.txt").write_text(evidence_lines[1], encoding="utf-8")
    print("PASS: bad case fails; repaired case resets main to B")


if __name__ == "__main__":
    main()
