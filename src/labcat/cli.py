import argparse
import asyncio
import logging
import os
import sys
from pathlib import Path

from labcat import __version__
from labcat.config import Config, ConfigError, load_config
from labcat.main import Agent
from labcat.notify.notifier import Notifier


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="labcat")
    parser.add_argument("--version", action="version", version=f"labcat {__version__}")
    parser.add_argument(
        "-c",
        "--config",
        type=Path,
        default=Path(os.environ.get("LABCAT_CONFIG", "config.yaml")),
        help="config file (default: $LABCAT_CONFIG or ./config.yaml)",
    )
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("run", help="start the agent")
    sub.add_parser("test-notify", help="send a test message to every notify target")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        config = load_config(args.config)
        if args.command == "run":
            logging.basicConfig(
                level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s"
            )
            # httpx logs every request at INFO, which buries the lines that matter
            logging.getLogger("httpx").setLevel(logging.WARNING)
            asyncio.run(Agent(config).run())
        elif args.command == "test-notify":
            return asyncio.run(test_notify(config))
    except ConfigError as e:
        print(e, file=sys.stderr)
        return 2
    return 0


async def test_notify(config: Config) -> int:
    notifier = Notifier(config.notify.targets)
    results = await notifier.send_to_all(f"[{config.host_name}] OK test message from labcat")
    if not results:
        print("no notify targets configured")
        return 1
    for name, ok in results.items():
        print(f"{name}: {'sent' if ok else 'FAILED'}")
    return 0 if all(results.values()) else 1
