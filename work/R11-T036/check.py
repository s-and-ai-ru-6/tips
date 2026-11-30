#!/usr/bin/env python3
"""Verify force-with-lease behavior with stale and fetched tracking refs."""

import os
import subprocess
import sys
import tempfile
from pathlib import Path


class CheckFailure(Exception):
    pass


def redact(value, root):
    text = str(value)
    real_root = os.path.realpath(str(root))
    text = text.replace(real_root, "<TMP>")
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
    if result.returncode != expected_code:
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


def make_env(root, name):
    home = root / (name + "-home")
    home.mkdir()
    env = {key: value for key, value in os.environ.items() if not key.startswith("GIT_")}
    env.update(
        {
            "HOME": str(home),
            "GIT_CONFIG_GLOBAL": str(home / ".gitconfig"),
            "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_TERMINAL_PROMPT": "0",
        }
    )
    return env


def configure_author(repo, env, root):
    git(["config", "user.name", "Course Student"], repo, env, root)
    git(["config", "user.email", "student@example.invalid"], repo, env, root)


def commit(repo, env, root, message, paths):
    git(["add", "--"] + list(paths), repo, env, root)
    git(["commit", "-m", message], repo, env, root)
    return git(["rev-parse", "HEAD"], repo, env, root).stdout.strip()


def setup_fixture(root, name):
    env = make_env(root, name)
    bare = root / (name + "-bare")
    seed = root / (name + "-seed")
    worker = root / (name + "-worker")
    contributor = root / (name + "-contributor")
    bare.mkdir()
    seed.mkdir()

    git(["init", "--bare", "--initial-branch=main", bare], root, env, root)
    git(["init", "-b", "main"], seed, env, root)
    configure_author(seed, env, root)

    (seed / "notes.txt").write_text("alpha\n", encoding="utf-8")
    commit_a = commit(seed, env, root, "A", ["notes.txt"])
    (seed / "notes.txt").write_text("alpha\nbeta\n", encoding="utf-8")
    commit_b = commit(seed, env, root, "B", ["notes.txt"])
    git(["branch", "topic"], seed, env, root)
    (seed / "todo.txt").write_text("one\n", encoding="utf-8")
    git(["add", "--", "todo.txt"], seed, env, root)
    git(["commit", "-m", "C"], seed, env, root)
    commit_c = git(["rev-parse", "HEAD"], seed, env, root).stdout.strip()

    remote_url = bare.resolve().as_uri()
    git(["remote", "add", "origin", remote_url], seed, env, root)
    git(["push", "origin", "main", "topic"], seed, env, root)
    git(["clone", "--branch", "topic", remote_url, worker], root, env, root)
    git(["clone", "--branch", "topic", remote_url, contributor], root, env, root)
    configure_author(worker, env, root)
    configure_author(contributor, env, root)

    (worker / "notes.txt").write_text(
        "alpha\nbeta\nlocal rewrite\n", encoding="utf-8"
    )
    commit_e = commit(worker, env, root, "local rewritten topic E", ["notes.txt"])
    (contributor / "notes.txt").write_text(
        "alpha\nbeta\ncontributor update\n", encoding="utf-8"
    )
    commit_g = commit(contributor, env, root, "contributor update G", ["notes.txt"])
    git(["push", "origin", "topic"], contributor, env, root)

    require(
        git(["rev-parse", "refs/heads/topic"], seed, env, root).stdout.strip()
        == commit_b,
        "topic must be created at B",
    )
    require(
        git(["rev-parse", "refs/heads/main"], seed, env, root).stdout.strip()
        == commit_c,
        "main must remain at C",
    )
    require(
        git(["rev-parse", "refs/heads/main"], bare, env, root).stdout.strip()
        == commit_c,
        "remote main must remain at C",
    )
    require(
        git(["rev-parse", "refs/remotes/origin/topic"], worker, env, root).stdout.strip()
        == commit_b,
        "worker tracking ref must be stale at B after contributor pushes G",
    )
    require(
        git(["rev-parse", "HEAD"], worker, env, root).stdout.strip() == commit_e,
        "worker topic must point at rewritten commit E",
    )
    require(
        git(["rev-parse", "refs/heads/topic"], bare, env, root).stdout.strip()
        == commit_g,
        "remote topic must point at contributor commit G before the tested push",
    )
    print(
        "Fixture object IDs: A={} B={} C={} E={} G={}".format(
            commit_a, commit_b, commit_c, commit_e, commit_g
        )
    )
    return bare, worker, env, commit_b, commit_c, commit_e, commit_g


def snapshot(label, bare, worker, env, root, commit_g, g_is_ancestor):
    print("=== {} ===".format(label))
    print("All local refs:")
    git(
        ["for-each-ref", "--format=%(refname) %(objectname)"],
        worker,
        env,
        root,
    )
    head = git(["rev-parse", "HEAD"], worker, env, root).stdout.strip()
    symbolic_head = git(["symbolic-ref", "HEAD"], worker, env, root).stdout.strip()
    local_topic = git(
        ["rev-parse", "refs/heads/topic"], worker, env, root
    ).stdout.strip()
    tracking_topic = git(
        ["rev-parse", "refs/remotes/origin/topic"], worker, env, root
    ).stdout.strip()
    status = git(["status", "--short", "--branch"], worker, env, root).stdout.strip()
    porcelain = git(["status", "--porcelain"], worker, env, root).stdout.strip()
    git(["diff", "--exit-code"], worker, env, root)
    git(["diff", "--cached", "--exit-code"], worker, env, root)

    print("All remote refs:")
    git(
        ["for-each-ref", "--format=%(refname) %(objectname)"],
        bare,
        env,
        root,
    )
    remote_topic = git(
        ["rev-parse", "refs/heads/topic"], bare, env, root
    ).stdout.strip()
    remote_main = git(
        ["rev-parse", "refs/heads/main"], bare, env, root
    ).stdout.strip()
    git(
        ["merge-base", "--is-ancestor", commit_g, "refs/heads/topic"],
        bare,
        env,
        root,
        expected_code=0 if g_is_ancestor else 1,
    )
    print(
        "Snapshot refs: HEAD={} symbolic_HEAD={} local_topic={} "
        "origin_topic={} remote_topic={} remote_main={}".format(
            head,
            symbolic_head,
            local_topic,
            tracking_topic,
            remote_topic,
            remote_main,
        )
    )
    print("Snapshot status: {}".format(status))
    print("Index/worktree clean: {}".format(not porcelain))
    require(head == local_topic, "HEAD must equal local topic")
    require(symbolic_head == "refs/heads/topic", "HEAD must refer to topic")
    require(not porcelain, "index and worktree must be clean")
    return {
        "head": head,
        "local_topic": local_topic,
        "tracking_topic": tracking_topic,
        "remote_topic": remote_topic,
        "remote_main": remote_main,
        "status": status,
    }


def scenario_stale_lease(root):
    print("\n######## stale tracking ref: lease must reject ########")
    bare, worker, env, commit_b, commit_c, commit_e, commit_g = setup_fixture(
        root, "stale-lease"
    )
    before = snapshot("before push", bare, worker, env, root, commit_g, True)
    require(before["local_topic"] == commit_e, "local topic must be E before push")
    require(before["tracking_topic"] == commit_b, "tracking ref must be stale at B")
    require(before["remote_topic"] == commit_g, "remote topic must be G before push")
    require(before["remote_main"] == commit_c, "remote main must remain C")

    git(["push", "--force-with-lease", "origin", "topic"], worker, env, root, 1)
    after = snapshot("after rejected push", bare, worker, env, root, commit_g, True)
    require(after["local_topic"] == commit_e, "rejected push must leave local topic at E")
    require(after["tracking_topic"] == commit_b, "rejected push must leave tracking at B")
    require(after["remote_topic"] == commit_g, "lease must preserve remote commit G")
    require(after["remote_main"] == commit_c, "remote main must remain C")


def scenario_implicit_lease_after_fetch(root):
    print("\n######## implicit lease after fetch: demonstrate overwrite ########")
    bare, worker, env, commit_b, commit_c, commit_e, commit_g = setup_fixture(
        root, "lease-after-fetch"
    )
    before_fetch = snapshot("before fetch", bare, worker, env, root, commit_g, True)
    require(before_fetch["tracking_topic"] == commit_b, "tracking ref must start at B")
    require(before_fetch["remote_topic"] == commit_g, "remote topic must be G")

    git(["fetch", "origin", "topic"], worker, env, root)
    before_push = snapshot("after fetch, before push", bare, worker, env, root, commit_g, True)
    require(before_push["tracking_topic"] == commit_g, "fetch must update tracking ref to G")
    require(before_push["local_topic"] == commit_e, "local topic must remain rewritten at E")

    git(["push", "--force-with-lease", "origin", "topic"], worker, env, root)
    after = snapshot("after accepted push", bare, worker, env, root, commit_g, False)
    require(after["local_topic"] == commit_e, "local topic must remain at E")
    require(after["remote_topic"] == commit_e, "implicit lease must move remote topic to E")
    require(after["remote_main"] == commit_c, "remote main must remain C")


def scenario_force_if_includes(root):
    print("\n######## force-if-includes after fetch: reject and preserve G ########")
    bare, worker, env, commit_b, commit_c, commit_e, commit_g = setup_fixture(
        root, "lease-includes"
    )
    before_fetch = snapshot("before fetch", bare, worker, env, root, commit_g, True)
    require(before_fetch["tracking_topic"] == commit_b, "tracking ref must start at B")
    require(before_fetch["remote_topic"] == commit_g, "remote topic must be G")

    git(["fetch", "origin", "topic"], worker, env, root)
    before_push = snapshot("after fetch, before push", bare, worker, env, root, commit_g, True)
    require(before_push["tracking_topic"] == commit_g, "fetch must update tracking ref to G")
    require(before_push["local_topic"] == commit_e, "local topic must remain at E")

    git(
        ["push", "--force-with-lease", "--force-if-includes", "origin", "topic"],
        worker,
        env,
        root,
        expected_code=1,
    )
    after = snapshot("after rejected push", bare, worker, env, root, commit_g, True)
    require(after["local_topic"] == commit_e, "rejected push must leave local topic at E")
    require(after["tracking_topic"] == commit_g, "tracking ref must remain at fetched G")
    require(after["remote_topic"] == commit_g, "force-if-includes must preserve remote G")
    require(after["remote_main"] == commit_c, "remote main must remain C")


def main():
    with tempfile.TemporaryDirectory(prefix="R11-T036-") as temp_dir:
        root = Path(temp_dir)
        scenario_stale_lease(root)
        scenario_implicit_lease_after_fetch(root)
        scenario_force_if_includes(root)
    print("PASS: lease, fetch, force-if-includes, ancestry, refs, and clean-state checks passed")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except CheckFailure as error:
        print(str(error), flush=True)
        sys.exit(1)
