import argparse
import asyncio
import logging
import os
import sys
from pathlib import Path

from labcat import __version__
from labcat.config import Config, ConfigError, load_config
from labcat.discovery import discover, render
from labcat.main import Agent, build_checks
from labcat.notify.notifier import Note, Notifier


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
    sub.add_parser("check-config", help="validate the config and show which checks would run")
    init = sub.add_parser("init", help="scan this host and write a starter config")
    init.add_argument("--force", action="store_true", help="overwrite an existing config")
    return parser


def setup_logging(fmt: str) -> None:
    logging.basicConfig(level=logging.INFO, format=fmt)
    # httpx logs every request at INFO
    logging.getLogger("httpx").setLevel(logging.WARNING)


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.command == "init":
        return init(args.config, args.force)
    try:
        config = load_config(args.config)
        if args.command == "run":
            setup_logging("%(asctime)s %(levelname)s %(name)s: %(message)s")
            asyncio.run(Agent(config).run())
        elif args.command == "test-notify":
            return asyncio.run(test_notify(config))
        elif args.command == "check-config":
            return check_config(config)
    except ConfigError as e:
        print(e, file=sys.stderr)
        return 2
    return 0


async def test_notify(config: Config) -> int:
    notifier = Notifier(config.notify.targets)
    note = Note(
        title="test message",
        body="labcat can reach this target. alerts will look like this one.",
        host=config.host_name,
    )
    results = await notifier.send_to_all(note)
    if not results:
        print("no notify targets configured")
        return 1
    for name, ok in results.items():
        print(f"{name}: {'sent' if ok else 'FAILED'}")
    return 0 if all(results.values()) else 1


def init(path: Path, force: bool) -> int:
    if path.exists() and not force:
        print(f"{path} already exists, use --force to overwrite it", file=sys.stderr)
        return 1
    path.write_text(render(discover()))
    print(f"wrote {path}, check it over and then run: labcat check-config")
    return 0


def check_config(config: Config) -> int:
    setup_logging("%(message)s")
    # catches bad apprise urls and auto checks that can't run here
    Notifier(config.notify.targets)
    checks = build_checks(config)
    targets = len(config.notify.targets)
    print(f"config ok: {targets} notify target{'s' * (targets != 1)}, {len(checks)} checks")
    for check in checks:
        print(f"  {check.name} every {check.interval}s")
    return 0
