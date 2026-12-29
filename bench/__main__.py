"""Standalone entry point for the reproducible benchmark."""

import argparse
import asyncio
import os

from .prepare import prepare
from .runner import run


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=["prepare", "smoke", "dev", "quick", "full", "report"])
    parser.add_argument("--profile", choices=["smoke", "dev", "quick", "full"])
    parser.add_argument(
        "--download", action="store_true", help="Fetch pinned IRC and SGD archives only"
    )
    parser.add_argument(
        "--limit", type=int, help="Stop after this many selected histories, resume without the flag"
    )
    args = parser.parse_args()
    os.umask(0o077)
    if args.command == "prepare":
        prepare(download=args.download)
        return 0
    if args.command == "report":
        from .report import publish

        publish(args.profile)
        return 0
    return asyncio.run(run(args.command, args.limit))


if __name__ == "__main__":
    raise SystemExit(main())
