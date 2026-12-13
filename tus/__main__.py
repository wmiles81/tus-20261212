"""Manage the local TUS service."""

import argparse
import json
import sqlite3
import sys
from getpass import getpass
from pathlib import Path

import httpx
import uvicorn

from . import worker

from .access import RecoveryRequired, issue_pair, set_passphrase
from .app import HOST, PORT, create_app
from .cl01 import import_cl01
from .db import DEFAULT_HOME
from .recovery import backup_home, restore


def main() -> None:
    parser = argparse.ArgumentParser(prog="python -m tus")
    parser.add_argument("--home", type=Path, default=DEFAULT_HOME)
    commands = parser.add_subparsers(dest="command", required=True)
    pairing = commands.add_parser("pair", help="Issue a one-time pairing code at a local terminal")
    pairing.add_argument("--old-host-isolated", action="store_true", help="Attest that the old authority is isolated")
    commands.add_parser("passphrase", help="Set the Owner confirmation passphrase offline")
    commands.add_parser("serve", help="Run the private loopback service")
    backup = commands.add_parser("backup", help="Save to a new directory on Owner-encrypted external storage")
    backup.add_argument("destination", type=Path)
    recovery = commands.add_parser("restore", help="Restore into a fresh isolated --home")
    recovery.add_argument("backup", type=Path)
    importer = commands.add_parser("import-cl01", help="Import the historical CL01 review")
    importer.add_argument("--source", type=Path, required=True)
    worker.configure(commands)
    args = parser.parse_args()

    try:
        if args.command == "backup":
            saved = backup_home(args.home, args.destination)
            print("Verified backup", json.loads((saved / "manifest.json").read_text())["verified_at"])
            return
        if args.command == "restore":
            print(json.dumps(restore(args.backup, args.home), indent=2))
            return
        if args.command == "import-cl01":
            print(import_cl01(args.home, args.source))
            return
        if args.command == "serve":
            uvicorn.run(
                create_app(args.home), host=HOST, port=PORT,
                proxy_headers=False, access_log=False, lifespan="on",
            )
            return
        if not sys.stdin.isatty() or not sys.stdout.isatty():
            parser.error("Pairing requires a local terminal.")

        if args.command == "worker":
            worker.main(args, f"http://{HOST}:{PORT}")
            return
        if args.command == "passphrase":
            recovery = getpass("Recovery secret: ")
            phrase = getpass("New confirmation passphrase (at least 12 characters): ")
            if phrase != getpass("Repeat passphrase: "):
                parser.error("Passphrases differ.")
            set_passphrase(args.home, recovery, phrase)
            return

        try:
            code = issue_pair(args.home)
        except RecoveryRequired:
            code = issue_pair(args.home, recovery=getpass("Recovery secret: "),
                              old_host_isolated=args.old_host_isolated)
        print(f"Pairing code (valid for five minutes): {code}")
    except httpx.HTTPStatusError as exc:
        parser.error(f"Worker request refused ({exc.response.status_code}). Check Compute before continuing.")
    except httpx.HTTPError:
        parser.error("Worker contact lost. Inspect receipts before continuing.")
    except BlockingIOError:
        parser.error("This TUS home is already in use. Stop the service before offline setup.")
    except ValueError as exc:
        parser.error(str(exc))
    except FileExistsError:
        parser.error("Choose a fresh destination that does not exist.")
    except (OSError, sqlite3.Error):
        parser.error("Could not access the local TUS home or commission evidence.")


if __name__ == "__main__":
    main()
