import os
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from labcat.checks.base import Status
from labcat.checks.wireguard import WireguardCheck, evaluate, parse_dump
from labcat.config import WireguardConfig, WireguardPeer

FIXTURES = Path(__file__).parent / "fixtures"
PEERS = parse_dump((FIXTURES / "wg_dump.txt").read_text())
# When the dump was taken, two seconds after the handshake.
TAKEN = datetime.fromtimestamp(1796760454, UTC)
OFFICE = "zJzLNW32/qtkRJsG++YxaK3qwZcjnRmFiPHb+4h1Bzg="
VPS = "575HQWioal6f8/WbPFp/OAC59cnRdlWom+K/1Q0pGRU="


def summary(config: WireguardConfig, now: datetime = TAKEN) -> list[tuple[str, Status, str]]:
    return [(r.check, r.status, r.message) for r in evaluate(PEERS, config, now)]


def test_parse_skips_interface_lines() -> None:
    assert [(p.public_key, p.keepalive) for p in PEERS] == [(OFFICE, True), (VPS, False)]
    assert PEERS[1].handshake is None


def test_default_watches_keepalive_peers() -> None:
    assert summary(WireguardConfig()) == [
        ("wireguard.wg0-zJzLNW32", Status.OK, "wireguard wg0-zJzLNW32 up, handshake 2s ago"),
    ]


def test_named_peers() -> None:
    config = WireguardConfig(
        peers=[
            WireguardPeer(name="office", public_key=OFFICE),
            WireguardPeer(name="vps", public_key=VPS),
            WireguardPeer(name="old", public_key="x" * 44),
        ]
    )
    assert summary(config, TAKEN + timedelta(minutes=10)) == [
        (
            "wireguard.office",
            Status.CRIT,
            "wireguard office last handshake 10m ago (192.0.2.20:51820)",
        ),
        (
            "wireguard.vps",
            Status.CRIT,
            "wireguard vps has never completed a handshake (192.0.2.50:51820)",
        ),
        ("wireguard.old", Status.CRIT, "wireguard old not configured"),
    ]


async def test_not_root_is_unknown(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    wg = tmp_path / "wg"
    wg.write_text(f"#!/bin/sh\ncat {FIXTURES / 'wg_not_root.txt'} >&2\nexit 1\n")
    wg.chmod(0o755)
    monkeypatch.setenv("PATH", f"{tmp_path}{os.pathsep}{os.environ['PATH']}")
    [result] = await WireguardCheck(WireguardConfig()).run()
    assert (result.status, result.message) == (
        Status.UNKNOWN,
        "wg show exited 1: Unable to access interface wg0: Operation not permitted",
    )
