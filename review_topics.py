#!/usr/bin/env python3
"""Headless CLI runner for topic-review-workbench."""

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
from pathlib import Path

try:
    import fcntl
except ImportError:  # Windows fallback
    fcntl = None

WORKBENCH_DIR = Path(__file__).resolve().parent
PROMPT_HEADER_PATH = WORKBENCH_DIR / "HEADLESS_WRAPPER_PROMPT.md"
LOCK_PATH = WORKBENCH_DIR / ".review.lock"
CREATE_NO_WINDOW = 0x08000000 if os.name == "nt" else 0


def resolve_cli_bin() -> str:
    env_bin = os.environ.get("AGY_BIN")
    if env_bin:
        return env_bin
    found = shutil.which("agy")
    if found:
        return found
    return "agy"


def load_topics(args: argparse.Namespace) -> str:
    if args.file:
        return Path(args.file).read_text(encoding="utf-8").strip()
    if args.text:
        return args.text.strip()
    if not sys.stdin.isatty():
        return sys.stdin.read().strip()
    raise SystemExit("Error: provide topics via --file, --text, or stdin.")


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Run headless AI agent topic review in topic-review-workbench."
    )
    parser.add_argument("--file", "-f", help="Path to a text/markdown file containing candidate topics.")
    parser.add_argument("--text", "-t", help="Inline candidate topics text.")
    parser.add_argument(
        "--model",
        "-m",
        default=os.environ.get("TOPIC_REVIEW_MODEL", "gemini-4-neon-medium"),
        help="Agent model ID (default: gemini-4-neon-medium).",
    )
    parser.add_argument(
        "--format",
        choices=("text", "json"),
        default="text",
        help="Output format from CLI (default: text).",
    )
    parser.add_argument(
        "--timeout",
        default="300s",
        help="CLI --print-timeout value (default: 300s).",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Skip writing REVIEW_LEDGER.md and archive files (for smoke tests).",
    )
    args = parser.parse_args()

    topics = load_topics(args)
    if not topics:
        raise SystemExit("Error: empty topics input.")

    header = PROMPT_HEADER_PATH.read_text(encoding="utf-8").strip()
    dry_run_note = ""
    if args.dry_run:
        dry_run_note = (
            "\n\n[DRY-RUN OVERRIDE] Do NOT modify reviews/REVIEW_LEDGER.md or create any archive file. "
            "Still perform read-only dedup check, live web verification, and full scoring output."
        )
    full_prompt = f"{header}{dry_run_note}\n\n---\n{topics}\n---"

    cmd = [
        resolve_cli_bin(),
        "-p",
        full_prompt,
        "--model",
        args.model,
        "--output-format",
        args.format,
        "--print-timeout",
        args.timeout,
        "--dangerously-skip-permissions",
    ]

    LOCK_PATH.parent.mkdir(parents=True, exist_ok=True)
    with open(LOCK_PATH, "w", encoding="utf-8") as lock_file:
        if fcntl is not None:
            fcntl.flock(lock_file.fileno(), fcntl.LOCK_EX)
        proc = subprocess.run(
            cmd,
            cwd=str(WORKBENCH_DIR),
            env=os.environ.copy(),
            text=True,
            creationflags=CREATE_NO_WINDOW,
        )
        return proc.returncode


if __name__ == "__main__":
    raise SystemExit(main())
