"""Terminal chat for ReliefLink.

    python cli.py                         interactive chat
    python cli.py --reset                 start from fresh demo data
    python cli.py --script FILE --out F   replay a scripted conversation and
                                          save the transcript (used for the
                                          evidence in evidence/transcripts/)

The terminal chat runs exactly the same pipeline as the Streamlit app, which
makes it handy for demonstrating one module at a time.
"""
from __future__ import annotations

import argparse
import dataclasses
import sys
from pathlib import Path
from typing import List, Optional

from src.config import load_settings
from src.db.seed import reset_database
from src.orchestrator import Orchestrator


def run_script(orchestrator: Orchestrator, lines: List[str], title: str) -> str:
    """Replay user lines and return a Markdown transcript."""
    state = orchestrator.new_state()
    out = ["# Transcript: {}".format(title), ""]
    for line in lines:
        out.append("**User:** {}".format(line if line else "(empty message)"))
        out.append("")
        for reply in orchestrator.handle_message(line, state):
            out.append("**ReliefLink:** {}".format(reply.text))
            out.append("")
    return "\n".join(out).rstrip() + "\n"


def read_script(path: Path) -> List[str]:
    """One user message per line; lines starting with '#' are comments.

    The literal line ``<empty>`` sends an empty message.
    """
    lines = []
    for raw in path.read_text(encoding="utf-8").splitlines():
        if raw.startswith("#") or not raw.strip():
            continue
        lines.append("" if raw.strip() == "<empty>" else raw.strip())
    return lines


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="ReliefLink terminal chat")
    parser.add_argument("--reset", action="store_true", help="rebuild the demo database first")
    parser.add_argument("--db", default=None, help="database file to use")
    parser.add_argument("--script", default=None, help="file with one user message per line")
    parser.add_argument("--out", default=None, help="where to save the transcript")
    args = parser.parse_args(argv)

    settings = load_settings()
    if args.db:
        settings = dataclasses.replace(settings, db_path=str(Path(args.db).resolve()))
    if args.reset:
        reset_database(settings.db_path)
    orchestrator = Orchestrator(settings)

    if args.script:
        script = Path(args.script)
        transcript = run_script(orchestrator, read_script(script), script.stem)
        if args.out:
            Path(args.out).parent.mkdir(parents=True, exist_ok=True)
            Path(args.out).write_text(transcript, encoding="utf-8")
            print("Transcript saved to", args.out)
        else:
            print(transcript)
        return 0

    print("ReliefLink (understanding backend: {}). Type 'help' for examples, 'quit' to exit.".format(
        orchestrator.parser.backend))
    state = orchestrator.new_state()
    while True:
        try:
            line = input("you> ")
        except (EOFError, KeyboardInterrupt):
            print()
            break
        if line.strip().lower() in ("quit", "exit", "bye"):
            break
        for reply in orchestrator.handle_message(line, state):
            print("bot> " + reply.text.replace("  \n", "\n     "))
    return 0


if __name__ == "__main__":
    sys.exit(main())
