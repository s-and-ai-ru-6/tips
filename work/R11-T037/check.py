#!/usr/bin/env python3
"""Demonstrate and repair a missing-parent global Git config failure."""

import os
import subprocess
import tempfile
from pathlib import Path


class CheckFailure(Exception):
    pass


def redact(value, root):
    text = str(value)
    text = text.replace(os.path.realpath(str(root)), "<TMP>")
    return text.replace(str(root), "<TMP>")


def run(command, cwd, env, root, expected_code=0):
    args = [str(part) for part in command]
    result = subprocess.run(
        args,
        cwd=str(cwd),
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        universal_newlines=True,
    )
    display = redact(" ".join(args), root)
    print("$ (cd {} && {})".format(redact(cwd, root), display))
    print("exit code: {}".format(result.returncode))
    print("stdout:")
    print(redact(result.stdout, root), end="" if result.stdout.endswith("\n") else "\n")
    if not result.stdout:
        print("<empty>")
    print("stderr:")
    print(redact(result.stderr, root), end="" if result.stderr.endswith("\n") else "\n")
    if not result.stderr:
        print("<empty>")
    if expected_code is not None and result.returncode != expected_code:
        raise CheckFailure(
            "expected exit {}, got {} for {}".format(
                expected_code, result.returncode, display
            )
        )
    return result


def git(args, repo, env, root, expected_code=0):
    return run(["git"] + list(args), repo, env, root, expected_code)


def require(condition, message):
    if not condition:
        raise CheckFailure("ASSERTION FAILED: " + message)


def make_env(root):
    home = root / "isolated-home"
    home.mkdir()
    config_path = home / "missing-parent" / ".gitconfig"
    env = {
        key: value
        for key, value in os.environ.items()
        if not key.startswith("GIT_")
    }
    env.update(
        {
            "HOME": str(home),
            "GIT_CONFIG_GLOBAL": str(config_path),
            "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_TERMINAL_PROMPT": "0",
        }
    )
    return env, config_path


def commit(repo, env, root, message, paths):
    git(["add", "--"] + list(paths), repo, env, root)
    git(["commit", "-m", message], repo, env, root)
    return git(["rev-parse", "HEAD"], repo, env, root).stdout.strip()


def setup_fixture(root, env):
    repo = root / "repo"
    repo.mkdir()
    git(["init", "-b", "main"], repo, env, root)
    git(["config", "--local", "user.name", "Course Student"], repo, env, root)
    git(
        ["config", "--local", "user.email", "student@example.invalid"],
        repo,
        env,
        root,
    )

    (repo / "notes.txt").write_text("alpha\n", encoding="utf-8")
    commit_a = commit(repo, env, root, "A", ["notes.txt"])
    (repo / "notes.txt").write_text("alpha\nbeta\n", encoding="utf-8")
    commit_b = commit(repo, env, root, "B", ["notes.txt"])
    git(["branch", "topic"], repo, env, root)
    (repo / "todo.txt").write_text("one\n", encoding="utf-8")
    commit_c = commit(repo, env, root, "C", ["todo.txt"])
    git(["switch", "topic"], repo, env, root)

    require(
        git(["rev-parse", "refs/heads/main"], repo, env, root).stdout.strip()
        == commit_c,
        "main must point to commit C",
    )
    require(
        git(["rev-parse", "refs/heads/topic"], repo, env, root).stdout.strip()
        == commit_b,
        "topic must point to commit B",
    )
    print("Fixture object IDs: A={} B={} C={}".format(commit_a, commit_b, commit_c))
    return repo


def check_local_precedence(repo, env, root):
    local = git(
        ["config", "--local", "--get", "core.ignorecase"],
        repo,
        env,
        root,
        expected_code=None,
    )
    require(local.returncode in (0, 1), "local config query must succeed or report unset")
    local_value = local.stdout.strip()
    if local.returncode == 1:
        require(not local_value, "unset local config must have empty output")
    effective = git(
        ["config", "--get", "core.ignorecase"], repo, env, root
    ).stdout.strip()
    print("Repository-local core.ignorecase: {}".format(local_value or "<unset>"))
    print("Effective repository core.ignorecase: {}".format(effective))
    require(
        effective == (local_value if local_value else "false"),
        "effective config must use the local value when set, otherwise global false",
    )
    print("Local-over-global precedence verified.")


def main():
    try:
        with tempfile.TemporaryDirectory(prefix="R11-T037-") as temporary:
            root = Path(temporary)
            env, config_path = make_env(root)
            repo = setup_fixture(root, env)

            require(not config_path.parent.exists(), "config parent must start absent")
            require(not config_path.exists(), "global config file must start absent")
            print("Missing global-config parent verified before test.")

            failed = git(
                ["config", "--global", "core.ignorecase", "false"],
                repo,
                env,
                root,
                expected_code=None,
            )
            require(failed.returncode != 0, "assigned command must fail before correction")
            diagnostic = failed.stderr.lower()
            configured_paths = {
                str(config_path).lower(),
                os.path.realpath(str(config_path)).lower(),
            }
            require(
                any(path in diagnostic for path in configured_paths),
                "failure diagnostic must identify the configured global config file",
            )
            lock_failure = "lock" in diagnostic
            creation_failure = (
                "creat" in diagnostic
                and any(
                    indicator in diagnostic
                    for indicator in (
                        "could not",
                        "cannot",
                        "can't",
                        "unable",
                        "failed",
                        "error",
                    )
                )
            )
            require(
                lock_failure or creation_failure,
                "failure diagnostic must indicate config-file locking or creation failure",
            )
            require(not config_path.exists(), "failed attempt must not create global config")
            missing_key = git(
                ["config", "--global", "--get", "core.ignorecase"],
                repo,
                env,
                root,
                expected_code=None,
            )
            require(missing_key.returncode != 0, "missing global key query must fail")
            require(not missing_key.stdout.strip(), "failed attempt must not write global key")
            print(
                "Failure category verified: global config file create/lock; "
                "the missing configured parent and nonzero result are the basis, "
                "not exact diagnostic wording or exit number."
            )

            config_path.parent.mkdir(parents=True)
            require(config_path.parent.is_dir(), "corrected config parent must exist")
            git(
                ["config", "--global", "core.ignorecase", "false"],
                repo,
                env,
                root,
            )
            global_value = git(
                ["config", "--global", "--get", "core.ignorecase"],
                repo,
                env,
                root,
            ).stdout.strip()
            require(global_value == "false", "global value must be false after correction")
            print("Global core.ignorecase verified: false")

            check_local_precedence(repo, env, root)
            print("PASS: missing-parent failure, correction, and config precedence verified.")
        return 0
    except (CheckFailure, OSError, subprocess.SubprocessError) as error:
        print("FAIL: {}".format(error))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
