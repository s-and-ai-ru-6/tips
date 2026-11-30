
import json
import platform
import subprocess
import tempfile
from pathlib import Path


WORK = Path("work/R11-T059")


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


def main():
    WORK.mkdir(parents=True, exist_ok=True)

    expected = {
        "branch": "main",
        "author": "Course Student",
        "email": "student@example.invalid",
        "command": "git push origin HEAD"
    }

    with tempfile.TemporaryDirectory() as temp:
        root = Path(temp)
        repo = root / "repo"
        remote = root / "remote.git"
        repo.mkdir()

        # Initialize temporary repository and local author config
        git(repo, "init", "-b", "main")
        git(repo, "config", "--local", "user.name", "Course Student")
        git(repo, "config", "--local", "user.email", "student@example.invalid")

        # Commit A: create notes.txt
        (repo / "notes.txt").write_text("alpha\n")
        git(repo, "add", "notes.txt")
        git(repo, "commit", "-m", "A")

        # Commit B: append beta
        with (repo / "notes.txt").open("a") as file:
            file.write("beta\n")
        git(repo, "add", "notes.txt")
        git(repo, "commit", "-m", "B")

        # Create topic branch at commit B
        commit_b = git(repo, "rev-parse", "HEAD").stdout.strip()
        git(repo, "branch", "topic", commit_b)

        # Commit C: create todo.txt
        (repo / "todo.txt").write_text("one\n")
        git(repo, "add", "todo.txt")
        git(repo, "commit", "-m", "C")

        commit_c = git(repo, "rev-parse", "HEAD").stdout.strip()

        # Create a local bare remote and add it as origin
        git(remote.parent, "init", "--bare", str(remote))
        git(repo, "remote", "add", "origin", remote.as_uri())

        # Check prerequisites before pushing
        branch = git(repo, "branch", "--show-current").stdout.strip()
        assert branch == "main", "Current branch should be main"

        head = git(repo, "rev-parse", "HEAD").stdout.strip()
        assert head == commit_c, "HEAD should point to commit C"

        author_name = git(repo, "config", "--local", "user.name").stdout.strip()
        author_email = git(repo, "config", "--local", "user.email").stdout.strip()
        assert author_name == "Course Student", "Incorrect local author name"
        assert author_email == "student@example.invalid", "Incorrect local author email"

        origin = git(repo, "remote", "get-url", "origin").stdout.strip()
        assert origin == remote.as_uri(), "origin remote is missing or incorrect"

        staged = git(repo, "diff", "--cached", "--quiet", check=False)
        assert staged.returncode == 0, "There are staged changes"

        status = git(repo, "status", "--porcelain").stdout
        assert status == "", "Working tree should be clean before pushing"

        # Push the current branch using the assigned command
        git(repo, "push", "origin", "HEAD")

        # Verify remote main points to commit C
        remote_head = git(
            remote, "rev-parse", "refs/heads/main"
        ).stdout.strip()
        assert remote_head == commit_c, "Remote main should point to commit C"

        # Verify topic was not pushed
        topic_remote = git(
            remote, "show-ref", "--verify", "refs/heads/topic", check=False
        )
        assert topic_remote.returncode != 0, "Topic branch should not have been pushed"

        actual = {
            "branch": branch,
            "head": head,
            "commit_b": commit_b,
            "commit_c": commit_c,
            "author": author_name,
            "email": author_email,
            "origin": origin,
            "staged_changes": False,
            "working_tree_clean": True,
            "remote_main": remote_head,
            "topic_pushed": False,
            "result": "PASS"
        }

    # Save evidence after the temporary repository has been cleaned up
    (WORK / "inputs.txt").write_text(
        "Temporary Git repository\n"
        "Initial branch: main\n"
        "Author: Course Student\n"
        "Email: student@example.invalid\n"
        "Commit A: notes.txt contains alpha\n"
        "Commit B: notes.txt appends beta\n"
        "Topic branch: created at commit B\n"
        "Commit C: todo.txt contains one\n"
        "Remote: second local bare repository using file:// URL\n"
        "Command tested: git push origin HEAD\n"
    )

    (WORK / "results.json").write_text(
        json.dumps(
            {"expected": expected, "actual": actual},
            indent=4
        )
    )

    git_version = run(["git", "--version"], ".").stdout.strip()
    (WORK / "tool-versions.txt").write_text(
        "Python: " + platform.python_version() + "\n"
        + git_version + "\n"
    )

    print("All Task 4 checks passed!")
    print("Branch, commits, local config, remote and push verified.")
    print("Evidence saved in work/R11-T059/")


if __name__ == "__main__":
    main()
