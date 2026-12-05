"""Fails if a tracked file looks like it holds a secret (run locally and in CI).

Checks every file `git ls-files` lists: known key formats (Anthropic, OpenAI, Telegram bot tokens, AWS,
GitHub, private keys) and filled-in KEY/TOKEN/PASSWORD/SECRET assignments outside test files. Also fails
if .env itself is tracked. Prints the file and line, never the matched value.

Usage: python3 scripts/check_secrets.py
"""

import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PATTERNS = {
    "Anthropic key": re.compile(r"sk-ant-[A-Za-z0-9_-]{20,}"),
    "OpenAI key": re.compile(r"\bsk-(?:proj-)?[A-Za-z0-9]{32,}"),
    "Telegram bot token": re.compile(r"\b\d{8,10}:AA[A-Za-z0-9_-]{30,}"),
    "AWS access key": re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
    "GitHub token": re.compile(r"\bgh[pousr]_[A-Za-z0-9]{36,}"),
    "private key": re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----"),
}
# NAME=value lines with a real-looking value, in env-style files only.
ASSIGN = re.compile(r"^\s*([A-Z0-9_]*(?:KEY|TOKEN|PASSWORD|SECRET)[A-Z0-9_]*)\s*=\s*(\S{12,})\s*$")
ENV_LIKE = re.compile(r"(^|/)(\.env[^/]*|[^/]*\.env)$")
SKIP_SUFFIX = (".png", ".jpg", ".ico", ".woff", ".woff2", ".lock", ".pyc")


def tracked() -> list[str]:
    out = subprocess.run(["git", "ls-files", "-z"], cwd=ROOT, capture_output=True, check=True).stdout
    return [p for p in out.decode().split("\0") if p]


def main() -> int:
    problems = []
    files = tracked()
    if ".env" in files:
        problems.append(".env is tracked by git (it holds your keys): git rm --cached .env")
    for rel in files:
        if rel.endswith(SKIP_SUFFIX) or rel == "frontend/package-lock.json":
            continue
        path = ROOT / rel
        try:
            text = path.read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError):
            continue
        for n, line in enumerate(text.splitlines(), 1):
            for name, rx in PATTERNS.items():
                if rx.search(line):
                    problems.append(f"{rel}:{n}: looks like a {name}")
            if ENV_LIKE.search(rel) and not rel.endswith(".example"):
                m = ASSIGN.match(line)
                if m:
                    problems.append(f"{rel}:{n}: {m.group(1)} has a value")
    for p in problems:
        print(p)
    print(f"checked {len(files)} files: {'FAIL' if problems else 'no secrets found'}")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
