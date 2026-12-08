import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from labcat.checks.base import Status
from labcat.checks.tailscale import evaluate_peers, evaluate_self
from labcat.config import TailscaleConfig

FIXTURE = (Path(__file__).parent / "fixtures" / "tailscale_status.json").read_text()
NOW = datetime(2026, 12, 8, 20, 0, tzinfo=UTC)


def status() -> dict[str, Any]:
    data: dict[str, Any] = json.loads(FIXTURE)
    return data


def self_result(data: dict[str, Any], now: datetime = NOW) -> tuple[Status, str]:
    result = evaluate_self(data, TailscaleConfig(), now)
    return result.status, result.message


def test_running() -> None:
    assert self_result(status()) == (Status.OK, "tailscale running")


def test_logged_out() -> None:
    data = status()
    data["BackendState"] = "NeedsLogin"
    assert self_result(data) == (Status.CRIT, "tailscale is NeedsLogin")


def test_key_expiry_warning() -> None:
    soon = datetime(2027, 2, 1, tzinfo=UTC)
    assert self_result(status(), soon) == (
        Status.WARN,
        "tailscale node key expires in 6d19h, re-auth or disable key expiry",
    )


def test_health_warning() -> None:
    data = status()
    data["Health"] = ["Tailscale can't reach the configured DNS servers."]
    assert self_result(data) == (
        Status.WARN,
        "tailscale health: Tailscale can't reach the configured DNS servers.",
    )


def test_peers() -> None:
    config = TailscaleConfig(peers=["desktop", "laptop", "nas"])
    results = evaluate_peers(status(), config, NOW)
    assert [(r.check, r.status, r.message) for r in results] == [
        ("tailscale.desktop", Status.OK, "tailscale desktop online"),
        ("tailscale.laptop", Status.CRIT, "tailscale laptop offline, last seen 3h38m ago"),
        ("tailscale.nas", Status.CRIT, "tailscale nas not in tailnet"),
    ]
