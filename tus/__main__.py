"""Manage the local TUS service."""

import argparse
import sys
from getpass import getpass
from pathlib import Path

import uvicorn

from .access import RecoveryRequired, issue_pair
from .app import HOST, PORT, create_app
from .db import DEFAULT_HOME


def main() -> None:
    parser = argparse.ArgumentParser(prog="python -m tus")
    parser.add_argument("--home", type=Path, default=DEFAULT_HOME)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("pair", help="Issue a one-time pairing code at a local terminal")
    commands.add_parser("serve", help="Run the private loopback service")
    args = parser.parse_args()

    try:
        if args.command == "serve":
            uvicorn.run(
                create_app(args.home), host=HOST, port=PORT,
                proxy_headers=False, access_log=False, lifespan="on",
            )
            return
        if not sys.stdin.isatty() or not sys.stdout.isatty():
            parser.error("Pairing requires a local terminal.")

        def reveal_recovery(secret: str) -> None:
            print(f"Recovery secret (retain offline): {secret}", flush=True)

        try:
            code = issue_pair(args.home, reveal_recovery=reveal_recovery)
        except RecoveryRequired:
            code = issue_pair(args.home, recovery=getpass("Recovery secret: "))
        print(f"Pairing code (valid for five minutes): {code}")
    except BlockingIOError:
        parser.error("This TUS home is already in use. Stop the service before offline setup.")
    except ValueError as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
