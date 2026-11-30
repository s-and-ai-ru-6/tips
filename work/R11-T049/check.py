#!/usr/bin/env python3
"""Verify the send-email guide's prerequisites and an isolated three-commit setup."""

import json
import os
from pathlib import Path
import subprocess
import tempfile


ROOT = Path(__file__).resolve().parents[2]
EVIDENCE = Path(__file__).with_name("results.json")


def run(command, cwd, env):
    return subprocess.run(
        command,
        cwd=cwd,
        env=env,
        check=True,
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    ).stdout.strip()


def main():
    with tempfile.TemporaryDirectory(prefix="r11-t049-") as directory:
        temp = Path(directory)
        repo = temp / "repo"
        repo.mkdir()
        global_config = temp / "isolated-global-config"
        env = os.environ.copy()
        env["GIT_CONFIG_GLOBAL"] = str(global_config)
        env["GIT_CONFIG_NOSYSTEM"] = "1"

        run(["git", "init", "--initial-branch=main"], repo, env)
        for key, value in (
            ("user.name", "Course Student"),
            ("user.email", "student@example.invalid"),
            ("sendemail.from", "student@example.invalid"),
            ("sendemail.smtpServer", "smtp.example.invalid"),
            ("sendemail.smtpEncryption", "tls"),
            ("sendemail.smtpServerPort", "587"),
        ):
            run(["git", "config", "--local", key, value], repo, env)

        (repo / "notes.txt").write_text("alpha\n", encoding="utf-8")
        run(["git", "add", "notes.txt"], repo, env)
        run(["git", "commit", "-m", "A: create notes"], repo, env)
        commit_a = run(["git", "rev-parse", "HEAD"], repo, env)

        (repo / "notes.txt").write_text("alpha\nbeta\n", encoding="utf-8")
        run(["git", "add", "notes.txt"], repo, env)
        run(["git", "commit", "-m", "B: append notes"], repo, env)
        commit_b = run(["git", "rev-parse", "HEAD"], repo, env)
        run(["git", "branch", "topic", commit_b], repo, env)

        (repo / "todo.txt").write_text("one\n", encoding="utf-8")
        run(["git", "add", "todo.txt"], repo, env)
        run(["git", "commit", "-m", "C: add todo"], repo, env)
        commit_c = run(["git", "rev-parse", "HEAD"], repo, env)

        actual = {
            "current_branch": run(["git", "branch", "--show-current"], repo, env),
            "commit_count": run(["git", "rev-list", "--count", "main"], repo, env),
            "topic_commit": run(["git", "rev-parse", "topic"], repo, env),
            "main_commit": run(["git", "rev-parse", "main"], repo, env),
            "merge_base": run(["git", "merge-base", "topic", "main"], repo, env),
            "notes": (repo / "notes.txt").read_text(encoding="utf-8"),
            "todo": (repo / "todo.txt").read_text(encoding="utf-8"),
            "working_tree": run(["git", "status", "--porcelain"], repo, env),
            "staged_changes": run(["git", "diff", "--cached", "--name-only"], repo, env),
            "local_author": run(["git", "config", "--local", "user.name"], repo, env),
            "local_email": run(["git", "config", "--local", "user.email"], repo, env),
            "local_sender": run(
                ["git", "config", "--local", "sendemail.from"], repo, env
            ),
            "local_smtp_server": run(
                ["git", "config", "--local", "sendemail.smtpServer"], repo, env
            ),
            "local_smtp_encryption": run(
                ["git", "config", "--local", "sendemail.smtpEncryption"], repo, env
            ),
            "local_smtp_port": run(
                ["git", "config", "--local", "sendemail.smtpServerPort"], repo, env
            ),
            "global_config_created": global_config.exists(),
        }

        expected = {
            "current_branch": "main",
            "commit_count": "3",
            "topic_commit": commit_b,
            "main_commit": commit_c,
            "merge_base": commit_b,
            "notes": "alpha\nbeta\n",
            "todo": "one\n",
            "working_tree": "",
            "staged_changes": "",
            "local_author": "Course Student",
            "local_email": "student@example.invalid",
            "local_sender": "student@example.invalid",
            "local_smtp_server": "smtp.example.invalid",
            "local_smtp_encryption": "tls",
            "local_smtp_port": "587",
            "global_config_created": False,
        }
        assert run(["git", "rev-parse", f"{commit_b}^"], repo, env) == commit_a
        assert actual == expected, f"Expected {expected!r}, got {actual!r}"

        guide = (ROOT / "README.md").read_text(encoding="utf-8")
        start = guide.index("### Send a collection of patches as emails")
        end = guide.find("\n### ", start + 1)
        section = guide[start:] if end == -1 else guide[start:end]
        assert (
            "* [Send a collection of patches as emails]"
            "(#send-a-collection-of-patches-as-emails)" in guide
        ), "README table-of-contents link is missing or malformed"
        for required in (
            "git status --short",
            "git branch --show-current",
            "git diff --cached --stat",
            "git config --local sendemail.smtpServer",
            "git send-email --to=maintainer@example.com topic..main",
            "git send-email [<options>] <file|directory>",
            "git send-email [<options>] <format-patch options>",
        ):
            assert required in section, f"README send-email section is missing {required!r}"
        assert section.count("```") == 2, "README send-email section has unbalanced code fences"

        result = {
            "inputs": {
                "branch": "main",
                "author": ["Course Student", "student@example.invalid"],
                "commits": [
                    "A creates notes.txt containing alpha\\n",
                    "B appends beta\\n to notes.txt",
                    "C creates todo.txt containing one\\n",
                ],
                "topic_branch": "topic at commit B",
                "global_config": "isolated temp path; system config disabled",
            },
            "expected": expected,
            "actual": actual,
            "commit_ids": {"A": commit_a, "B": commit_b, "C": commit_c},
            "tool_versions": {
                "git": run(["git", "--version"], repo, env),
                "python": run(["python3", "--version"], ROOT, env),
            },
        }
        EVIDENCE.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
        print(f"PASS: {len(expected)} Git-state facts and README guide checks")
        print(f"Evidence: {EVIDENCE.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
