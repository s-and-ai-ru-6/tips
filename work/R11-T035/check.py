#!/usr/bin/env python3
"""Check keep-index stash behavior for paths, quoting, and index state."""

import os
import subprocess
import sys
import tempfile
from pathlib import Path


class CheckFailure(Exception):
    pass


def redact(value, root):
    text = str(value)
    text = text.replace(os.path.realpath(str(root)), "<TMP>")
    return text.replace(str(root), "<TMP>")


def run(command, cwd, env, root, expected_code=0):
    result = subprocess.run(
        command if isinstance(command, str) else [str(part) for part in command],
        cwd=str(cwd),
        env=env,
        shell=isinstance(command, str),
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        universal_newlines=True,
    )
    display_command = command if isinstance(command, str) else " ".join(command)
    print("$ (cd {} && {})".format(redact(cwd, root), redact(display_command, root)))
    print("exit code: {}".format(result.returncode))
    print("stdout:")
    print(redact(result.stdout, root), end="" if result.stdout.endswith("\n") else "\n")
    if not result.stdout:
        print("<empty>")
    print("stderr:")
    print(redact(result.stderr, root), end="" if result.stderr.endswith("\n") else "\n")
    if not result.stderr:
        print("<empty>")
    if result.returncode != expected_code:
        raise CheckFailure(
            "expected exit {}, got {} for {}".format(
                expected_code, result.returncode, display_command
            )
        )
    return result


def require(condition, message):
    if not condition:
        raise CheckFailure("ASSERTION FAILED: " + message)


def git(args, repo, env, root, expected_code=0):
    return run(["git"] + list(args), repo, env, root, expected_code)


def setup_repo(root, name):
    repo = root / name
    home = root / (name + "-home")
    repo.mkdir()
    home.mkdir()
    env = {key: value for key, value in os.environ.items() if not key.startswith("GIT_")}
    env.update(
        {
            "HOME": str(home),
            "GIT_CONFIG_GLOBAL": str(home / ".gitconfig"),
            "GIT_CONFIG_NOSYSTEM": "1",
        }
    )

    git(["init", "-b", "main"], repo, env, root)
    git(["config", "user.name", "Course Student"], repo, env, root)
    git(["config", "user.email", "student@example.invalid"], repo, env, root)

    (repo / "notes.txt").write_text("alpha\n", encoding="utf-8")
    git(["add", "notes.txt"], repo, env, root)
    git(["commit", "-m", "A"], repo, env, root)

    (repo / "notes.txt").write_text("alpha\nbeta\n", encoding="utf-8")
    git(["add", "notes.txt"], repo, env, root)
    git(["commit", "-m", "B"], repo, env, root)
    commit_b = git(["rev-parse", "HEAD"], repo, env, root).stdout.strip()
    git(["branch", "topic"], repo, env, root)

    (repo / "todo.txt").write_text("one\n", encoding="utf-8")
    git(["add", "todo.txt"], repo, env, root)
    git(["commit", "-m", "C"], repo, env, root)

    (repo / "release notes.txt").write_text("release base\n", encoding="utf-8")
    (repo / "sample data").mkdir()
    (repo / "sample data" / "read me.txt").write_text("sample base\n", encoding="utf-8")
    (repo / "sample data" / "second.txt").write_text("second base\n", encoding="utf-8")
    (repo / "unrelated.txt").write_text("unrelated base\n", encoding="utf-8")
    (repo / "-draft.txt").write_text("dash base\n", encoding="utf-8")
    (repo / "topic").write_text("file named topic base\n", encoding="utf-8")
    git(
        [
            "add",
            "--",
            "release notes.txt",
            "sample data",
            "unrelated.txt",
            "-draft.txt",
            "topic",
        ],
        repo,
        env,
        root,
    )
    git(["commit", "-m", "D (tracked path test fixtures)"], repo, env, root)
    commit_d = git(["rev-parse", "HEAD"], repo, env, root).stdout.strip()
    topic_commit = git(["rev-parse", "refs/heads/topic"], repo, env, root).stdout.strip()
    require(topic_commit == commit_b, "topic must remain at commit B after setup commit D")
    require(
        git(["rev-parse", "refs/heads/main"], repo, env, root).stdout.strip() == commit_d,
        "main must be at setup commit D",
    )
    print("Fixture refs: main=D {}, topic=B {}".format(commit_d, commit_b))
    return repo, env


def inspect(repo, env, root, include_stash_patch=True):
    git(["status", "--short"], repo, env, root)
    stash_list = git(["stash", "list"], repo, env, root).stdout
    if include_stash_patch and stash_list.strip():
        git(["stash", "show", "-p", "stash@{0}"], repo, env, root)
    git(["diff"], repo, env, root)
    git(["diff", "--cached"], repo, env, root)
    return stash_list


def scenario_file_path(root):
    repo, env = setup_repo(root, "release-notes-path")
    path = repo / "release notes.txt"
    path.write_text("release base\nstaged edit\n", encoding="utf-8")
    git(["add", "--", "release notes.txt"], repo, env, root)
    path.write_text("release base\nstaged edit\nunstaged edit\n", encoding="utf-8")
    (repo / "unrelated.txt").write_text("unrelated base\nunrelated edit\n", encoding="utf-8")
    (repo / "untracked new.txt").write_text("untracked content\n", encoding="utf-8")

    print("=== quoted file path with -- ===")
    print("Before stash: status, stash list, unstaged diff, and staged diff")
    git(["status", "--short"], repo, env, root)
    git(["stash", "list"], repo, env, root)
    git(["diff"], repo, env, root)
    git(["diff", "--cached"], repo, env, root)
    result = run(
        'git stash push --keep-index -- "release notes.txt"', repo, env, root
    )
    require("Saved working directory" in result.stdout, "quoted path must create a stash")

    stash_list = inspect(repo, env, root)
    require("stash@{0}:" in stash_list, "stash list must contain the created stash")
    patch = git(["stash", "show", "-p", "stash@{0}"], repo, env, root).stdout
    require("diff --git a/release notes.txt b/release notes.txt" in patch, "stash must include target path")
    require("+staged edit" in patch and "+unstaged edit" in patch, "stash object must contain both target edits")
    require("unrelated.txt" not in patch, "stash must exclude unrelated tracked files")
    require("untracked new.txt" not in patch, "stash must exclude untracked files by default")

    status = git(["status", "--short"], repo, env, root).stdout
    require('M  "release notes.txt"' in status, "staged target change must remain staged")
    require(" M unrelated.txt" in status, "unrelated tracked edit must remain in worktree")
    require('?? "untracked new.txt"' in status, "untracked file must remain untracked")
    unstaged = git(["diff"], repo, env, root).stdout
    staged = git(["diff", "--cached"], repo, env, root).stdout
    require("unrelated.txt" in unstaged and "release notes.txt" not in unstaged,
            "unstaged diff must contain only the unrelated edit")
    require("release notes.txt" in staged and "+staged edit" in staged,
            "index diff must retain the staged target edit")


def scenario_directory(root):
    repo, env = setup_repo(root, "sample-data-directory")
    first = repo / "sample data" / "read me.txt"
    first.write_text("sample base\nstaged edit\n", encoding="utf-8")
    git(["add", "--", "sample data/read me.txt"], repo, env, root)
    first.write_text("sample base\nstaged edit\nunstaged edit\n", encoding="utf-8")
    (repo / "sample data" / "second.txt").write_text(
        "second base\nsecond unstaged edit\n", encoding="utf-8"
    )
    (repo / "unrelated.txt").write_text("unrelated base\nunrelated edit\n", encoding="utf-8")
    (repo / "untracked new.txt").write_text("untracked content\n", encoding="utf-8")

    print("=== quoted directory path with -- ===")
    git(["status", "--short"], repo, env, root)
    git(["diff"], repo, env, root)
    git(["diff", "--cached"], repo, env, root)
    result = run('git stash push --keep-index -- "sample data"', repo, env, root)
    require("Saved working directory" in result.stdout, "directory path must create a stash")
    stash_list = inspect(repo, env, root)
    require("stash@{0}:" in stash_list, "directory stash must be listed")
    patch = git(["stash", "show", "-p", "stash@{0}"], repo, env, root).stdout
    require("sample data/read me.txt" in patch and "sample data/second.txt" in patch,
            "directory path must include all changed tracked files below it")
    require("unrelated.txt" not in patch and "untracked new.txt" not in patch,
            "directory stash must exclude unrelated and untracked files")
    status = git(["status", "--short"], repo, env, root).stdout
    require('M  "sample data/read me.txt"' in status, "staged directory change must remain staged")
    require(" M unrelated.txt" in status and '?? "untracked new.txt"' in status,
            "unrelated tracked and untracked files must remain")
    staged = git(["diff", "--cached"], repo, env, root).stdout
    unstaged = git(["diff"], repo, env, root).stdout
    require("+staged edit" in staged, "staged directory content must remain in the index")
    require("unrelated.txt" in unstaged, "unrelated unstaged content must remain unstaged")


def scenario_dash_path(root):
    repo, env = setup_repo(root, "dash-path")
    (repo / "-draft.txt").write_text("dash base\nchanged\n", encoding="utf-8")
    print("=== leading dash without -- (expected option parse failure) ===")
    failed = run("git stash push --keep-index -draft.txt", repo, env, root, expected_code=129)
    require("unknown switch `d'" in failed.stderr, "dash path without -- must be parsed as an option")
    require(not git(["stash", "list"], repo, env, root).stdout.strip(),
            "failed dash invocation must not create a stash")
    require("M -draft.txt" in git(["status", "--short"], repo, env, root).stdout,
            "failed dash invocation must leave the file modified")

    print("=== leading dash with -- ===")
    result = run("git stash push --keep-index -- -draft.txt", repo, env, root)
    require("Saved working directory" in result.stdout, "-- must allow the leading-dash path")
    stash_list = inspect(repo, env, root)
    require("stash@{0}:" in stash_list, "dash path stash must be listed")
    patch = git(["stash", "show", "-p", "stash@{0}"], repo, env, root).stdout
    require("diff --git a/-draft.txt b/-draft.txt" in patch, "stash must contain the dash path")
    require(not git(["status", "--short"], repo, env, root).stdout.strip(),
            "successful dash-path stash must clean the targeted worktree change")


def scenario_split_space(root):
    repo, env = setup_repo(root, "unquoted-space-split")
    (repo / "release notes.txt").write_text("release base\nchanged\n", encoding="utf-8")
    print("=== bare unquoted spaced path (expected two path arguments) ===")
    failed = run("git stash push --keep-index -- release notes.txt", repo, env, root,
                 expected_code=1)
    require("pathspec ':(prefix:0)release' did not match" in failed.stderr,
            "bare unquoted space path must split and fail for missing path release")
    require(not git(["stash", "list"], repo, env, root).stdout.strip(),
            "split path invocation must not create a stash")
    require('M "release notes.txt"' in git(["status", "--short"], repo, env, root).stdout,
            "split path invocation must leave target unchanged")
    git(["stash", "show", "-p", "stash@{0}"], repo, env, root, expected_code=1)
    git(["diff"], repo, env, root)
    git(["diff", "--cached"], repo, env, root)


def scenario_quoted_without_separator(root):
    repo, env = setup_repo(root, "quoted-space-without-separator")
    (repo / "release notes.txt").write_text("release base\nchanged\n", encoding="utf-8")
    print("=== quoted spaced path without -- ===")
    result = run('git stash push --keep-index "release notes.txt"', repo, env, root)
    require("Saved working directory" in result.stdout,
            "shell quotes must pass a spaced path as one argument without --")
    stash_list = inspect(repo, env, root)
    require("stash@{0}:" in stash_list, "quoted spaced path must create a stash")
    patch = git(["stash", "show", "-p", "stash@{0}"], repo, env, root).stdout
    require("diff --git a/release notes.txt b/release notes.txt" in patch,
            "quoted spaced path without -- must select the complete filename")


def scenario_keep_index(root):
    repo, env = setup_repo(root, "keep-index-semantics")
    target = repo / "release notes.txt"
    target.write_text("release base\nstaged edit\n", encoding="utf-8")
    git(["add", "--", "release notes.txt"], repo, env, root)
    target.write_text("release base\nstaged edit\nunstaged edit\n", encoding="utf-8")
    (repo / "unrelated.txt").write_text("unrelated base\nunrelated unstaged\n", encoding="utf-8")

    print("=== exact primary command with staged and unstaged edits ===")
    git(["status", "--short"], repo, env, root)
    git(["diff"], repo, env, root)
    git(["diff", "--cached"], repo, env, root)
    result = git(["stash", "push", "--keep-index"], repo, env, root)
    require("Saved working directory" in result.stdout, "primary command must save unstaged tracked edits")
    stash_list = inspect(repo, env, root)
    require("stash@{0}:" in stash_list, "primary command stash must be listed")
    patch = git(["stash", "show", "-p", "stash@{0}"], repo, env, root).stdout
    require("release notes.txt" in patch and "+staged edit" in patch and "+unstaged edit" in patch,
            "stash object must include staged and unstaged tracked content")
    require("unrelated.txt" in patch, "primary command must stash unrelated tracked changes too")
    status = git(["status", "--short"], repo, env, root).stdout
    require('M  "release notes.txt"' in status and "unrelated.txt" not in status,
            "--keep-index must preserve staged target changes and stash unstaged tracked edits")
    staged = git(["diff", "--cached"], repo, env, root).stdout
    require("+staged edit" in staged, "staged content must remain in the index")
    require(not git(["diff"], repo, env, root).stdout.strip(),
            "unstaged tracked content must be absent after the primary command")


def scenario_ref_named_path(root):
    repo, env = setup_repo(root, "ref-named-path")
    (repo / "topic").write_text("file named topic base\nchanged\n", encoding="utf-8")
    print("=== path named topic, also a branch, with -- ===")
    result = run("git stash push --keep-index -- topic", repo, env, root)
    require("Saved working directory" in result.stdout, "file/ref collision path must stash")
    stash_list = inspect(repo, env, root)
    require("stash@{0}:" in stash_list, "topic file stash must be listed")
    patch = git(["stash", "show", "-p", "stash@{0}"], repo, env, root).stdout
    require("diff --git a/topic b/topic" in patch, "pathspec must select file named topic")
    require(git(["rev-parse", "refs/heads/topic"], repo, env, root).returncode == 0,
            "topic branch must remain present")


def main():
    with tempfile.TemporaryDirectory(prefix="R11-T035-") as temp_dir:
        root = Path(temp_dir)
        # The harnesses create their own repositories and isolated HOME directories.
        scenario_file_path(root)
        scenario_directory(root)
        scenario_dash_path(root)
        scenario_split_space(root)
        scenario_quoted_without_separator(root)
        scenario_keep_index(root)
        scenario_ref_named_path(root)
    print("PASS: all stash path, quoting, index, and untracked-state assertions passed")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except CheckFailure as error:
        print(str(error), flush=True)
        sys.exit(1)
