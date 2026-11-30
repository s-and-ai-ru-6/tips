#!/usr/bin/env python3
"""Task check for R11-T028: "List unpushed git commits" as an executable test.

Runs tests/guides/list_unpushed_commits.py and checks four things about it:
  1. it passes and exits 0 on the real guide commands;
  2. it fails and exits non-zero when the guide's decisive part
     (`--not --remotes`) is left out, so the test really depends on it;
  3. a failing git step stops it with a non-zero exit;
  4. it removes its temporary directory afterwards, also after a failure.

The mutations for 2 and 3 are applied here by patching the loaded module,
so the guide test itself carries no test-only switches.

Run from the repository root:  python3 work/R11-T028/check.py
Exit status is 0 only when every check passes. Results are written to
work/R11-T028/evidence.json.
"""
import importlib.util
import json
import os
import platform
import subprocess
import sys
import tempfile
import types
from pathlib import Path

sys.dont_write_bytecode = True  # keep tests/guides/ free of __pycache__

TASK = "R11-T028"
HERE = Path(__file__).resolve().parent
REPO_ROOT = HERE.parent.parent
GUIDE_TEST = REPO_ROOT / "tests" / "guides" / "list_unpushed_commits.py"
WITHOUT_DECISIVE = ["log", "--branches", "--format=%H"]

# Loads the guide test in a child process, optionally applies one mutation,
# and exits with the test's own exit status.
CHILD = """
import importlib.util, sys
sys.dont_write_bytecode = True
spec = importlib.util.spec_from_file_location("guide", sys.argv[1])
guide = importlib.util.module_from_spec(spec)
spec.loader.exec_module(guide)
mode = sys.argv[2]
if mode == "omit-decisive":
    guide.UNPUSHED_ARGS = %r
elif mode == "fail-step":
    real = guide.build_fixture
    def broken(git, root, name):
        repo = real(git, root, name)
        git(repo, "rev-parse", "--verify", "refs/heads/no-such-branch")
        return repo
    guide.build_fixture = broken
sys.exit(guide.main())
""" % (WITHOUT_DECISIVE,)


def load_guide_test():
    spec = importlib.util.spec_from_file_location("list_unpushed_commits", GUIDE_TEST)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def run_child(mode):
    return subprocess.run(
        [sys.executable, "-c", CHILD, str(GUIDE_TEST), mode], capture_output=True, text=True
    )


def main():
    guide = load_guide_test()
    checker = guide.Checker()

    print("== guide test, real commands ==")
    inner, commands, git_version, temp_dir = guide.run_scenario()
    checker.results.extend(inner.results)
    checker.expect("guide test removed its temporary directory", False, os.path.exists(temp_dir))

    print("\n== guide test, decisive part omitted ==")
    real_args = guide.UNPUSHED_ARGS
    guide.UNPUSHED_ARGS = WITHOUT_DECISIVE
    try:
        mutant, _, _, _ = guide.run_scenario()
    finally:
        guide.UNPUSHED_ARGS = real_args
    checker.expect(
        "omitting --not --remotes makes at least one assertion fail",
        True,
        len(mutant.failures) > 0,
    )

    print("\n== a failing git step ==")
    created = []

    class RecordingTempDir(tempfile.TemporaryDirectory):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            created.append(self.name)

    real_fixture, real_tempfile = guide.build_fixture, guide.tempfile

    def broken_fixture(git, root, name):
        repo = real_fixture(git, root, name)
        git(repo, "rev-parse", "--verify", "refs/heads/no-such-branch")
        return repo

    guide.build_fixture = broken_fixture
    guide.tempfile = types.SimpleNamespace(TemporaryDirectory=RecordingTempDir)
    try:
        guide.run_scenario()
        raised = False
    except subprocess.CalledProcessError:
        raised = True
    finally:
        guide.build_fixture, guide.tempfile = real_fixture, real_tempfile
    checker.expect("a failing git step raises instead of being ignored", True, raised)
    checker.expect(
        "the temporary directory is removed after a failure too",
        (1, False),
        (len(created), bool(created) and os.path.exists(created[0])),
    )

    print("\n== exit status as a separate process ==")
    normal = subprocess.run(
        [sys.executable, "-B", str(GUIDE_TEST)], capture_output=True, text=True
    )
    checker.expect("guide test exits 0 on the real commands", 0, normal.returncode)
    checker.expect(
        "guide test exits non-zero with the decisive part omitted",
        True,
        run_child("omit-decisive").returncode != 0,
    )
    failed = run_child("fail-step")
    checker.expect(
        "guide test exits non-zero when a git step fails",
        True,
        failed.returncode != 0 and "CalledProcessError" in failed.stderr,
    )

    evidence = {
        "task": TASK,
        "guide": "List unpushed git commits",
        "command": "python3 work/R11-T028/check.py",
        "guide_test": "python3 tests/guides/list_unpushed_commits.py",
        "tool_versions": {
            "git": git_version,
            "python": platform.python_version(),
            "os": platform.system(),
        },
        "fixture": "main: A(notes.txt=alpha) - B(append beta) - C(todo.txt=one) pushed to a bare "
        "file:// origin, then D(plan.txt) unpushed; topic at B plus E(feature.txt), no upstream",
        "commands": commands,
        "checks": checker.results,
        "mutation_failures": [r["check"] for r in mutant.failures],
        "passed": not checker.failures,
    }
    (HERE / "evidence.json").write_text(json.dumps(evidence, indent=2) + "\n")

    print(f"\n{len(checker.results) - len(checker.failures)}/{len(checker.results)} checks passed")
    return 1 if checker.failures else 0


if __name__ == "__main__":
    sys.exit(main())
