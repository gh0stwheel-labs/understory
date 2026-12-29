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
    parser.add_argument("--no-latest", action="store_true", help="Build only the versioned report")
    parser.add_argument(
        "--download", action="store_true", help="Fetch pinned IRC and SGD archives only"
    )
    parser.add_argument(
        "--limit", type=int, help="Stop after this many selected histories, resume without the flag"
    )
    args = parser.parse_args()
    if args.limit is not None and args.limit <= 0:
        parser.error("--limit must be positive")
    if (args.no_latest or args.profile) and args.command != "report":
        parser.error("--profile and --no-latest apply only to report")
    if args.download and args.command != "prepare":
        parser.error("--download applies only to prepare")
    os.umask(0o077)
    if args.command == "prepare":
        prepare(download=args.download)
        return 0
    if args.command == "report":
        from .report import publish

        publish(args.profile, latest=not args.no_latest)
        return 0
    try:
        return asyncio.run(run(args.command, args.limit))
    except KeyboardInterrupt:
        print("Interrupted. Completed local jobs remain available for resume.")
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
