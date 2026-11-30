
import json
import platform
import subprocess
import tempfile
from pathlib import Path


WORK = Path("work/R11-T060")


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
        "remote_tag_after_delete": "absent",
        "local_tag_after_delete": "present",
        "main_branch_unchanged": True,
        "topic_branch_unchanged": True,
        "index_unchanged": True,
        "worktree_unchanged": True
    }

    with tempfile.TemporaryDirectory() as temp:
        root = Path(temp)
        repo = root / "repo"
        remote = root / "remote.git"
        repo.mkdir()

        # Initialize repository and configure author locally
        git(repo, "init", "-b", "main")
        git(repo, "config", "--local", "user.name", "Course Student")
        git(repo, "config", "--local", "user.email",
            "student@example.invalid")

        # Commit A
        (repo / "notes.txt").write_text("alpha\n")
        git(repo, "add", "notes.txt")
        git(repo, "commit", "-m", "A")

        # Commit B
        with (repo / "notes.txt").open("a") as file:
            file.write("beta\n")
        git(repo, "add", "notes.txt")
        git(repo, "commit", "-m", "B")

        commit_b = git(repo, "rev-parse", "HEAD").stdout.strip()
        git(repo, "branch", "topic", commit_b)

        # Commit C
        (repo / "todo.txt").write_text("one\n")
        git(repo, "add", "todo.txt")
        git(repo, "commit", "-m", "C")

        commit_c = git(repo, "rev-parse", "HEAD").stdout.strip()

        # Create a local bare remote
        git(root, "init", "--bare", str(remote))
        git(repo, "remote", "add", "origin", remote.as_uri())

        # Push main and topic branches to remote
        git(repo, "push", "origin", "main")
        git(repo, "push", "origin", "topic")

        # Create a tag and push it to remote
        git(repo, "tag", "release-test", commit_c)
        git(repo, "push", "origin", "refs/tags/release-test")

        # Record Git state before deleting the remote tag
        main_before = git(repo, "rev-parse", "refs/heads/main").stdout.strip()
        topic_before = git(repo, "rev-parse", "refs/heads/topic").stdout.strip()
        local_tag_before = git(repo, "rev-parse", "refs/tags/release-test").stdout.strip()
        index_before = git(repo, "write-tree").stdout.strip()
        status_before = git(repo, "status", "--porcelain").stdout

        remote_tag_before = git(
            remote, "rev-parse", "refs/tags/release-test"
        ).stdout.strip()

        assert remote_tag_before == commit_c
        assert local_tag_before == commit_c

        # Assigned operation: delete remote tag
        git(repo, "push", "origin", ":refs/tags/release-test")

        # Verify remote tag was deleted
        remote_tag_after = git(
            remote, "show-ref", "--verify",
            "refs/tags/release-test", check=False
        )
        assert remote_tag_after.returncode != 0, \
            "Remote tag should have been deleted"

        # Verify local tag remains
        local_tag_after = git(
            repo, "rev-parse", "refs/tags/release-test"
        ).stdout.strip()
        assert local_tag_after == local_tag_before, \
            "Local tag should remain unchanged"

        # Verify branch refs remain unchanged
        main_after = git(repo, "rev-parse", "refs/heads/main").stdout.strip()
        topic_after = git(repo, "rev-parse", "refs/heads/topic").stdout.strip()

        assert main_after == main_before == commit_c
        assert topic_after == topic_before == commit_b

        # Verify index and working tree remain unchanged
        index_after = git(repo, "write-tree").stdout.strip()
        status_after = git(repo, "status", "--porcelain").stdout

        assert index_after == index_before, "Index changed unexpectedly"
        assert status_after == status_before, \
            "Working tree changed unexpectedly"

        actual = {
            "remote_tag_before": remote_tag_before,
            "remote_tag_after": "absent",
            "local_tag_before": local_tag_before,
            "local_tag_after": local_tag_after,
            "main_before": main_before,
            "main_after": main_after,
            "topic_before": topic_before,
            "topic_after": topic_after,
            "index_before": index_before,
            "index_after": index_after,
            "worktree_before": status_before,
            "worktree_after": status_after,
            "result": "PASS"
        }

    # Save evidence
    (WORK / "inputs.txt").write_text(
        "Temporary Git repository\n"
        "Branch: main\n"
        "Author: Course Student\n"
        "Email: student@example.invalid\n"
        "Commit A: notes.txt contains alpha\n"
        "Commit B: notes.txt appends beta\n"
        "Topic branch: created at commit B\n"
        "Commit C: todo.txt contains one\n"
        "Remote: local bare repository using file:// URL\n"
        "Tag: release-test\n"
        "Command: git push origin :refs/tags/release-test\n"
    )

    (WORK / "results.json").write_text(
        json.dumps({"expected": expected, "actual": actual}, indent=4)
    )

    git_version = run(["git", "--version"], ".").stdout.strip()
    (WORK / "tool-versions.txt").write_text(
        "Python: " + platform.python_version() + "\n"
        + git_version + "\n"
    )

    print("All Task 5 checks passed!")
    print("Remote tag deleted; local tag, branches, index and worktree unchanged.")
    print("Evidence saved in work/R11-T060/")


if __name__ == "__main__":
    main()
