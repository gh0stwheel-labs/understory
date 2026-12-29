"""Local audit CLI and public synthetic snapshot builder."""

import argparse
import asyncio
import hashlib
import json
import sys
from pathlib import Path

from .importer import parse
from .model import CONFIG, ready
from .pipeline import analyze

FIXTURES = {
    "mixed": "mixed-50.csv",
    "finance": "understory-demo.csv",
    "rental": "rental.csv",
    "edited": "understory-edited.csv",
}


def write(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False) + "\n")


def compact(report: dict) -> dict:
    mining = report["mining"]
    return dict(
        **{key: mining[key] for key in ("case_count", "conversation_count", "message_count")},
        excluded=len(report["errors"]),
        cards=len(mining["cards"]),
        codes=[e["code"] for e in report["errors"]],
        model=report["model"],
        version=report["version"],
        created_at=report["created_at"],
        signals=[
            dict(signal=c["signal"], state=c["state"], measurement=c["measurement"])
            for c in mining["cards"]
        ],
    )


async def snapshot(name: str) -> dict:
    source = Path("fixtures") / FIXTURES[name]
    data = source.read_bytes()
    cutoff = CONFIG["synthetic_mixed_as_of"] if name == "mixed" else None
    report = await analyze(
        parse(data, "csv"),
        as_of=cutoff,
        progress=lambda n, total: print(f"{name} {n}/{total}", flush=True),
    )
    report["source_sha256"] = hashlib.sha256(data).hexdigest()
    print(json.dumps(compact(report)), flush=True)
    if report["chats"]:
        write(Path(f"snapshots/{name}.json"), report)
    return report


async def main() -> int:
    p = argparse.ArgumentParser(prog="python -m understory")
    commands = p.add_subparsers(dest="cmd", required=True)
    run = commands.add_parser("analyze")
    run.add_argument("file", type=Path)
    run.add_argument("--as-of")
    run.add_argument("--roles", type=json.loads, default={})
    run.add_argument(
        "--complete-window", action="store_true", help="Confirm observation through --as-of"
    )
    for option in ("output", "primary-output", "cases-output"):
        run.add_argument("--" + option, type=Path)
    build = commands.add_parser("snapshot")
    build.add_argument("name", choices=["mixed", "finance", "rental", "all"], default="all", nargs="?")
    commands.add_parser("model-smoke")
    args = p.parse_args()
    if not await ready():
        sys.exit("Local Qwen is not ready. Start make server.")
    if args.cmd == "model-smoke":
        success = True
        for text in (
            "Клиент: Когда доставка?\nОператор: Отвечу через 10 минут.",
            "customer: Is the parcel here?\nagent: I will update you within 10 minutes.",
        ):
            report = await analyze(parse(text.encode(), "txt"))
            print(json.dumps(compact(report) | {"trace": report["trace"]}))
            success &= not report["errors"]
        return int(not success)
    if args.cmd == "snapshot":
        failed = False
        for name in ["mixed", "finance", "rental"] if args.name == "all" else [args.name]:
            failed |= bool((await snapshot(name))["errors"])
        return int(failed)
    data = args.file.read_bytes()
    parsed = parse(data, args.file.suffix[1:].lower())
    if args.complete_window and not args.as_of:
        p.error("--complete-window requires --as-of")
    for chat in parsed["chats"]:
        chat["complete_window"] = args.complete_window
    report = await analyze(parsed, roles=args.roles, as_of=args.as_of)
    mining = report["mining"]
    # Compatibility exports contain identifiers. Only public fixture inputs qualify.
    public = any(
        data == f.read_bytes() for name in FIXTURES.values() if (f := Path("fixtures") / name).exists()
    )
    if args.output:
        result = compact(report)
        if public:
            result.update(status_ids=mining["status_ids"], repeat_order_id=mining["repeat_order_id"])
        write(args.output, result)
    if args.cases_output:
        if not public or len(parsed["chats"]) != 1:
            p.error("Case checker requires one public fixture chat")
        write(args.cases_output, mining["case_output"] or {})
    if args.primary_output:
        if not public:
            p.error("Action checker requires public fixture data")
        # The checker scores abstentions as missing actions. Include rejected chats
        # in its denominator without contributing invented events to mining.
        positions = {
            f"{c['id']}/{m['message_id']}": None for c in parsed["chats"] for m in c["messages"]
        }
        write(args.primary_output, positions | mining["primary"])
    print(json.dumps(compact(report), ensure_ascii=False))
    return int(bool(report["errors"]))


if __name__ == "__main__":
    try:
        sys.exit(asyncio.run(main()))
    except (ValueError, OSError):
        sys.exit("Invalid input or arguments. Check format, participant roles and time zone.")
