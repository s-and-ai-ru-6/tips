import subprocess

result = subprocess.run(
    ["git", "stash", "push", "--invalid-option"],
    capture_output=True,
    text=True
)

print("Return code:", result.returncode)
print("Error message:", result.stderr)

assert result.returncode != 0, "Expected command to fail"

print("Test passed: invalid git stash push option failed as expected.")