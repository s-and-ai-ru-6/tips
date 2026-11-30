#!/usr/bin/env python3
"""Exercise the Add custom editors guide in isolated temporary repositories."""

import os
import shlex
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
    args = [str(part) for part in command]
    result = subprocess.run(
        args,
        cwd=str(cwd),
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        universal_newlines=True,
    )
    display = " ".join(shlex.quote(part) for part in args)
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


def isolated_environment(root):
    home = root / "home"
    home.mkdir()
    editor = root / "r11-t038-test-editor"
    marker = root / "editor-invoked.txt"
    editor.write_text(
        "#!/usr/bin/env python3\n"
        "import os\n"
        "import sys\n"
        "from pathlib import Path\n"
        "Path(os.environ['R11_T038_EDITOR_MARKER']).write_text("
        "'invoked\\n', encoding='utf-8')\n"
        "Path(sys.argv[-1]).write_text("
        "'R11-T038 editor-generated message\\n', encoding='utf-8')\n",
        encoding="utf-8",
    )
    editor.chmod(0o755)

    env = {
        key: value
        for key, value in os.environ.items()
        if not key.startswith("GIT_")
    }
    env.pop("VISUAL", None)
    env.pop("EDITOR", None)
    env.update(
        {
            "HOME": str(home),
            "GIT_CONFIG_GLOBAL": str(home / ".gitconfig"),
            "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_TERMINAL_PROMPT": "0",
            "EDITOR": editor.name,
            "R11_T038_EDITOR_MARKER": str(marker),
            "PATH": str(root) + os.pathsep + env.get("PATH", os.defpath),
        }
    )
    return env, marker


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
    git(["switch", "main"], repo, env, root)
    (repo / "todo.txt").write_text("one\n", encoding="utf-8")
    commit_c = commit(repo, env, root, "C", ["todo.txt"])
    git(["switch", "--detach", commit_b], repo, env, root)

    require(
        git(["rev-parse", "refs/heads/main"], repo, env, root).stdout.strip()
        == commit_c,
        "main must point to C before the editor test",
    )
    require(
        git(["rev-parse", "refs/heads/topic"], repo, env, root).stdout.strip()
        == commit_b,
        "topic must point to B before the editor test",
    )
    require(
        git(["rev-parse", "HEAD"], repo, env, root).stdout.strip() == commit_b,
        "detached HEAD must be at B before the editor test",
    )
    head_ref = git(
        ["symbolic-ref", "--quiet", "HEAD"],
        repo,
        env,
        root,
        expected_code=None,
    )
    require(
        head_ref.returncode != 0 and not head_ref.stdout.strip(),
        "HEAD must be detached before the editor test",
    )
    parents_a = git(
        ["rev-list", "--parents", "-n", "1", commit_a], repo, env, root
    ).stdout.strip().split()
    parents_b = git(
        ["rev-list", "--parents", "-n", "1", commit_b], repo, env, root
    ).stdout.strip().split()
    parents_c = git(
        ["rev-list", "--parents", "-n", "1", commit_c], repo, env, root
    ).stdout.strip().split()
    require(len(parents_a) == 1, "A must be the root commit")
    require(parents_b[1:] == [commit_a], "B must have A as its parent")
    require(parents_c[1:] == [commit_b], "C must have B as its parent")
    print("Fixture object IDs: A={} B={} C={}".format(commit_a, commit_b, commit_c))
    return repo, commit_b, commit_c


def assert_editor_config(repo, env, root):
    result = git(
        ["config", "--global", "--get", "core.editor"],
        repo,
        env,
        root,
        expected_code=None,
    )
    require(
        result.returncode == 0 and result.stdout.strip() == "$EDITOR",
        "decisive guide command missing: global core.editor must be literal $EDITOR",
    )
    print("Global core.editor verified as literal: $EDITOR")


def run_editor_commit(repo, env, root, marker, commit_b, commit_c):
    (repo / "editor-test.txt").write_text("editor integration test\n", encoding="utf-8")
    git(["add", "--", "editor-test.txt"], repo, env, root)
    git(["commit"], repo, env, root)

    require(marker.is_file(), "deterministic editor invocation marker must exist")
    require(
        marker.read_text(encoding="utf-8") == "invoked\n",
        "deterministic editor must write its invocation marker",
    )
    head = git(["rev-parse", "HEAD"], repo, env, root).stdout.strip()
    head_ref = git(
        ["symbolic-ref", "--quiet", "HEAD"],
        repo,
        env,
        root,
        expected_code=None,
    )
    topic = git(["rev-parse", "refs/heads/topic"], repo, env, root).stdout.strip()
    main = git(["rev-parse", "refs/heads/main"], repo, env, root).stdout.strip()
    parent_line = git(
        ["rev-list", "--parents", "-n", "1", "HEAD"], repo, env, root
    ).stdout.strip().split()
    subject = git(["show", "-s", "--format=%s", "HEAD"], repo, env, root).stdout.strip()
    status = git(["status", "--porcelain"], repo, env, root).stdout

    require(
        head_ref.returncode != 0 and not head_ref.stdout.strip(),
        "HEAD must remain detached after the editor-created commit",
    )
    require(head == parent_line[0], "HEAD must point to the editor-created commit")
    require(head != commit_b, "editor-created commit must advance detached HEAD from B")
    require(topic == commit_b, "topic must remain at B")
    require(parent_line[1:] == [commit_b], "editor-created commit parent must be B")
    require(main == commit_c, "main must remain at C")
    require(
        subject == "R11-T038 editor-generated message",
        "commit message must come from the deterministic editor",
    )
    require(not status.strip(), "worktree and index must be clean after the commit")
    print(
        "Editor marker, generated message, detached HEAD, parent, branch refs, "
        "and clean state verified."
    )


def run_success_scenario(root):
    env, marker = isolated_environment(root)
    repo, commit_b, commit_c = setup_fixture(root, env)
    before = git(
        ["config", "--global", "--get", "core.editor"],
        repo,
        env,
        root,
        expected_code=None,
    )
    require(before.returncode != 0, "global core.editor must start unset")
    require(not before.stdout.strip(), "global core.editor must start without a value")

    # This argv is exactly what the shell command passes after single-quote handling.
    git(["config", "--global", "core.editor", "$EDITOR"], repo, env, root)
    assert_editor_config(repo, env, root)
    run_editor_commit(repo, env, root, marker, commit_b, commit_c)


def run_omission_child():
    try:
        with tempfile.TemporaryDirectory(prefix="R11-T038-omit-") as temporary:
            root = Path(temporary)
            env, marker = isolated_environment(root)
            repo, commit_b, commit_c = setup_fixture(root, env)

            # Deliberately omit the guide's global core.editor command.
            run_editor_commit(repo, env, root, marker, commit_b, commit_c)
            # EDITOR fallback can make the commit succeed; this assertion must still fail.
            assert_editor_config(repo, env, root)
        print("ERROR: omission scenario unexpectedly passed.")
        return 2
    except CheckFailure as error:
        print("{}".format(error))
        return 1
    except (OSError, subprocess.SubprocessError) as error:
        print("UNEXPECTED CHILD FAILURE: {}".format(error))
        return 2


def run_omission_mutation_test():
    command = [sys.executable, "work/R11-T038/check.py", "--omit-guide-command"]
    child_env = {
        key: value for key, value in os.environ.items() if not key.startswith("GIT_")
    }
    child_env["GIT_CONFIG_NOSYSTEM"] = "1"
    result = subprocess.run(
        command,
        cwd=str(Path(__file__).resolve().parents[2]),
        env=child_env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        universal_newlines=True,
    )
    print("$ {}".format(" ".join(shlex.quote(part) for part in command)))
    print("exit code: {}".format(result.returncode))
    print("stdout:")
    print(result.stdout, end="" if result.stdout.endswith("\n") else "\n")
    if not result.stdout:
        print("<empty>")
    print("stderr:")
    print(result.stderr, end="" if result.stderr.endswith("\n") else "\n")
    if not result.stderr:
        print("<empty>")
    combined = result.stdout + result.stderr
    require(result.returncode != 0, "omitting the guide command must fail the child checker")
    require(
        "ASSERTION FAILED: decisive guide command missing" in combined,
        "omission child must fail specifically at the literal core.editor assertion",
    )
    require(
        "Editor marker, generated message, detached HEAD, parent, branch refs, "
        "and clean state verified."
        in combined,
        "omission child must reach and pass the editor fallback checks before failing config assertion",
    )
    print("PASS: omission mutation failed specifically at the decisive config assertion.")


def main():
    if sys.argv[1:] == ["--omit-guide-command"]:
        return run_omission_child()
    if sys.argv[1:]:
        print("Usage: python3 work/R11-T038/check.py [--omit-guide-command]")
        return 2
    try:
        with tempfile.TemporaryDirectory(prefix="R11-T038-") as temporary:
            run_success_scenario(Path(temporary))
        run_omission_mutation_test()
        print("PASS: guide editor configuration and omission mutation verified.")
        return 0
    except CheckFailure as error:
        print("FAIL: {}".format(error))
        return 1
    except (OSError, subprocess.SubprocessError) as error:
        print("FAIL: {}".format(error))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
