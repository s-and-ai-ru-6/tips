#!/usr/bin/env python3
"""Check that creating a local tag does not move branches or publish it."""

import os
import subprocess
import sys
import tempfile
from pathlib import Path


class CheckFailure(Exception):
    pass


def display_path(value, root):
    text = str(value)
    text = text.replace(os.path.realpath(str(root)), "<TMP>")
    return text.replace(str(root), "<TMP>")


def run_git(args, cwd, env, root):
    command = ["git"] + [str(arg) for arg in args]
    result = subprocess.run(
        command,
        cwd=str(cwd),
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        universal_newlines=True,
    )
    shown = " ".join(display_path(arg, root) for arg in command)
    shown_cwd = display_path(cwd, root)
    print("$ (cd {} && {})".format(shown_cwd, shown))
    output = display_path(result.stdout.rstrip(), root)
    print(output if output else "<no output>")
    print("exit code: {}".format(result.returncode))
    if result.returncode != 0:
        raise CheckFailure("Git command failed: {}".format(shown))
    return result.stdout.strip()


def require(condition, message):
    if not condition:
        raise CheckFailure("ASSERTION FAILED: " + message)


def parse_refs(output, include_type):
    refs = {}
    for line in output.splitlines():
        fields = line.split()
        if include_type:
            refname, object_id, object_type = fields
            refs[refname] = (object_id, object_type)
        else:
            object_id, refname = fields
            refs[refname] = object_id
    return refs


def snapshot(label, repo, env, root):
    print("=== {} ===".format(label))
    local_output = run_git(
        ["for-each-ref", "--format=%(refname) %(objectname) %(objecttype)"],
        repo,
        env,
        root,
    )
    head = run_git(["rev-parse", "HEAD"], repo, env, root)
    symbolic_head = run_git(["symbolic-ref", "HEAD"], repo, env, root)
    remote_output = run_git(["ls-remote", "--refs", "origin"], repo, env, root)
    return {
        "local": parse_refs(local_output, True),
        "head": head,
        "symbolic_head": symbolic_head,
        "remote": parse_refs(remote_output, False),
    }


def main():
    inherited = {
        key: value for key, value in os.environ.items() if not key.startswith("GIT_")
    }
    with tempfile.TemporaryDirectory(prefix="R11-T034-") as temp_dir:
        root = Path(temp_dir)
        repo = root / "repo"
        bare = root / "remote.git"
        home = root / "home"
        repo.mkdir()
        home.mkdir()
        env = inherited.copy()
        env.update(
            {
                "HOME": str(home),
                "GIT_CONFIG_GLOBAL": str(home / ".gitconfig"),
                "GIT_CONFIG_NOSYSTEM": "1",
            }
        )

        run_git(["init", "-b", "main"], repo, env, root)
        run_git(["config", "user.name", "Course Student"], repo, env, root)
        run_git(
            ["config", "user.email", "student@example.invalid"], repo, env, root
        )

        (repo / "notes.txt").write_text("alpha\n", encoding="utf-8")
        run_git(["add", "notes.txt"], repo, env, root)
        run_git(["commit", "-m", "A"], repo, env, root)
        commit_a = run_git(["rev-parse", "HEAD"], repo, env, root)

        (repo / "notes.txt").write_text("alpha\nbeta\n", encoding="utf-8")
        run_git(["add", "notes.txt"], repo, env, root)
        run_git(["commit", "-m", "B"], repo, env, root)
        commit_b = run_git(["rev-parse", "HEAD"], repo, env, root)
        run_git(["branch", "topic"], repo, env, root)

        (repo / "todo.txt").write_text("one\n", encoding="utf-8")
        run_git(["add", "todo.txt"], repo, env, root)
        run_git(["commit", "-m", "C"], repo, env, root)
        commit_c = run_git(["rev-parse", "HEAD"], repo, env, root)
        run_git(["switch", "topic"], repo, env, root)

        run_git(["init", "--bare", "-b", "main", str(bare)], root, env, root)
        remote_url = bare.as_uri()
        run_git(["remote", "add", "origin", remote_url], repo, env, root)
        run_git(
            [
                "push",
                "origin",
                "main:refs/heads/main",
                "topic:refs/heads/topic",
            ],
            repo,
            env,
            root,
        )

        print("Captured commit IDs:")
        print("A: {}".format(commit_a))
        print("B: {}".format(commit_b))
        print("C: {}".format(commit_c))
        before = snapshot("before git tag v1.0", repo, env, root)
        require("refs/tags/v1.0" not in before["local"], "v1.0 existed before")

        run_git(["tag", "v1.0"], repo, env, root)
        after = snapshot("after git tag v1.0", repo, env, root)

        expected_tag_target = commit_b
        expected_after = before["local"].copy()
        expected_after["refs/tags/v1.0"] = (expected_tag_target, "commit")
        require(
            after["local"] == expected_after,
            "the only local ref change must be refs/tags/v1.0 at commit B",
        )
        require(
            after["local"]["refs/tags/v1.0"] == (commit_b, "commit"),
            "v1.0 must point directly to commit B and have object type commit",
        )
        require(after["head"] == commit_b, "HEAD must remain at commit B")
        require(
            after["symbolic_head"] == "refs/heads/topic",
            "HEAD must still refer to refs/heads/topic",
        )
        require(
            after["local"]["refs/heads/main"] == (commit_c, "commit"),
            "main must remain at commit C",
        )
        require(
            after["local"]["refs/heads/topic"] == (commit_b, "commit"),
            "topic must remain at commit B",
        )
        require(
            after["remote"] == before["remote"],
            "remote refs must be identical before and after git tag",
        )
        require(
            "refs/tags/v1.0" not in after["remote"],
            "refs/tags/v1.0 must be absent from the remote",
        )
        print("PASS: all local-tag state assertions passed")
        return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except CheckFailure as error:
        print(str(error), flush=True)
        sys.exit(1)
