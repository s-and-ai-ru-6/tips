
import os
import json
import tempfile
import subprocess
import platform
from pathlib import Path

WORK = Path("work/R11-T058")
WORK.mkdir(parents=True, exist_ok=True)

def run(command, cwd, check=True):
    return subprocess.run(
        command,
        cwd=cwd,
        capture_output=True,
        text=True,
        check=check
    )

def git(repo, *args, check=True):
    return run(["git", *args], repo, check=check)

actual = {}
expected = {
    "main_branch": "Commit C",
    "topic_branch": "Commit B",
    "main_grep_beta": "notes.txt, line 2",
    "main_grep_one": "todo.txt, line 1",
    "topic_grep_one": "No match"
}

with tempfile.TemporaryDirectory() as temp:
    repo = Path(temp) / "repo"
    repo.mkdir()

    git(repo, "init", "-b", "main")
    git(repo, "config", "user.name", "Course Student")
    git(repo, "config", "user.email", "student@example.invalid")

    # Commit A: create notes.txt
    (repo / "notes.txt").write_text("alpha\n")
    git(repo, "add", "notes.txt")
    git(repo, "commit", "-m", "A")

    commit_a = git(repo, "rev-parse", "HEAD").stdout.strip()

    # Commit B: append beta
    with (repo / "notes.txt").open("a") as file:
        file.write("beta\n")

    git(repo, "add", "notes.txt")
    git(repo, "commit", "-m", "B")

    commit_b = git(repo, "rev-parse", "HEAD").stdout.strip()

    # Create topic at commit B
    git(repo, "branch", "topic", commit_b)

    # Commit C: add todo.txt
    (repo / "todo.txt").write_text("one\n")
    git(repo, "add", "todo.txt")
    git(repo, "commit", "-m", "C")

    commit_c = git(repo, "rev-parse", "HEAD").stdout.strip()

    # Verify Git state
    main_head = git(repo, "rev-parse", "main").stdout.strip()
    topic_head = git(repo, "rev-parse", "topic").stdout.strip()

    assert main_head == commit_c, "main must point to commit C"
    assert topic_head == commit_b, "topic must point to commit B"
    assert commit_a != commit_b != commit_c, "Commits must be distinct"

    actual["commit_ids"] = {
        "A": commit_a,
        "B": commit_b,
        "C": commit_c
    }

    actual["main_head"] = main_head
    actual["topic_head"] = topic_head

    # Test git grep on main
    git(repo, "switch", "main")

    beta = git(
        repo, "grep", "--heading", "--line-number", "beta",
        check=False
    )

    assert beta.returncode == 0, "git grep should find beta"
    assert "notes.txt" in beta.stdout
    assert "2:beta" in beta.stdout

    actual["main_grep_beta"] = beta.stdout.strip()

    one_main = git(
        repo, "grep", "--heading", "--line-number", "one",
        check=False
    )

    assert one_main.returncode == 0, "git grep should find one on main"
    assert "todo.txt" in one_main.stdout
    assert "1:one" in one_main.stdout

    actual["main_grep_one"] = one_main.stdout.strip()

    # Test git grep on topic
    git(repo, "switch", "topic")

    one_topic = git(
        repo, "grep", "--heading", "--line-number", "one",
        check=False
    )

    assert one_topic.returncode == 1, "topic should have no match for one"
    assert one_topic.stdout == ""

    actual["topic_grep_one"] = "No match"

    actual["result"] = "PASS"

# Save evidence
(WORK / "inputs.txt").write_text(
    "Commit A: notes.txt contains alpha\\n\n"
    "Commit B: notes.txt appends beta\\n\n"
    "Commit C: todo.txt contains one\\n\n"
    "Branch topic is created at commit B.\n"
    "Git grep command: git grep --heading --line-number PATTERN\n"
)

actual["expected"] = expected

(WORK / "results.json").write_text(
    json.dumps(actual, indent=4)
)

(WORK / "tool-versions.txt").write_text(
    "Python: " + platform.python_version() + "\n" +
    run(["git", "--version"], ".").stdout
)

print("All Task 3 checks passed!")
print("Evidence saved in work/R11-T058/")
