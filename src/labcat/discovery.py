import contextlib
import json
import shutil
import socket
import subprocess
from dataclasses import dataclass, field
from datetime import date

import httpx
import psutil

from labcat.checks.disk import discover_mounts
from labcat.checks.docker import docker_reachable
from labcat.checks.pm2 import pm2_available
from labcat.checks.raid import MDSTAT, parse_mdstat
from labcat.checks.systemd import systemd_available
from labcat.checks.tailscale import tailscale_available
from labcat.checks.wireguard import wg_available
from labcat.config import DockerConfig

# Above this are ephemeral ports: short-lived client sockets, not services.
EPHEMERAL_START = 32768
WILDCARD = {"0.0.0.0", "::"}


@dataclass
class Host:
    name: str
    mounts: list[str] = field(default_factory=list)
    arrays: list[str] = field(default_factory=list)
    smart_devices: list[str] | None = None  # None: smartctl not installed
    containers: list[str] | None = None  # None: docker not reachable
    pm2: bool = False
    systemd: bool = False
    tailscale: bool = False
    wireguard: bool = False
    ports: list[tuple[int, str]] = field(default_factory=list)


def find_smart_devices() -> list[str] | None:
    if not shutil.which("smartctl"):
        return None
    try:
        done = subprocess.run(
            ["smartctl", "--scan-open", "--json"], capture_output=True, text=True, timeout=30
        )
        return [d["name"] for d in json.loads(done.stdout).get("devices", [])]
    except (subprocess.TimeoutExpired, json.JSONDecodeError):
        return []


def find_containers() -> list[str] | None:
    host = DockerConfig().host
    if not docker_reachable(host):
        return None
    if host.startswith("unix://"):
        transport = httpx.HTTPTransport(uds=host.removeprefix("unix://"))
        client = httpx.Client(transport=transport, base_url="http://docker", timeout=10)
    else:
        client = httpx.Client(base_url=host.replace("tcp://", "http://", 1), timeout=10)
    with client:
        containers = client.get("/containers/json").json()
    return sorted(c["Names"][0].lstrip("/") for c in containers)


def process_name(pid: int | None) -> str | None:
    if not pid:
        return None
    # Processes owned by other users can't be looked at without root.
    with contextlib.suppress(psutil.Error):
        return psutil.Process(pid).name()
    return None


def find_ports() -> list[tuple[int, str]]:
    """Ports listening on every address, named after their process when we can see it."""
    found: dict[int, str] = {}
    for conn in psutil.net_connections("tcp"):
        if conn.status != psutil.CONN_LISTEN or not conn.laddr:
            continue
        ip, port = conn.laddr.ip, conn.laddr.port
        if ip not in WILDCARD or port >= EPHEMERAL_START:
            continue
        # The same port shows up for IPv4 and IPv6; keep whichever has a name.
        name = process_name(conn.pid)
        if name or port not in found:
            found[port] = f"{name or 'port'}-{port}"
    return sorted(found.items())


def discover() -> Host:
    try:
        arrays = [a.name for a in parse_mdstat(MDSTAT.read_text())]
    except FileNotFoundError:
        arrays = []
    return Host(
        name=socket.gethostname(),
        mounts=discover_mounts(),
        arrays=arrays,
        smart_devices=find_smart_devices(),
        containers=find_containers(),
        pm2=pm2_available("pm2"),
        systemd=systemd_available(),
        tailscale=tailscale_available(),
        wireguard=wg_available(),
        ports=find_ports(),
    )


def quote(value: str) -> str:
    # JSON strings are valid YAML and handle spaces, colons and the rest.
    return json.dumps(value)


def render(host: Host) -> str:
    def flag(found: bool, why: str) -> str:
        return f"{'true' if found else 'false'}  # {why}"

    lines = [
        f"# Written by labcat init on {date.today()}. Change anything you like;",
        "# every option is described in docs/config.md.",
        f"host_name: {quote(host.name)}",
        "",
        "notify:",
        "  # Alerts only go to the log until you add a target, for example:",
        "  #   - url: ${DISCORD_WEBHOOK_URL}",
        "  #     min_severity: warn",
        "  targets: []",
        "  summary:",
        "    enabled: true",
        '    cron: "0 18 * * SUN"',
        "",
        "checks:",
        "  disk:",
        f"    mounts: [{', '.join(map(quote, host.mounts))}]"
        if host.mounts
        else "    enabled: false  # no filesystems on block devices found",
        "  raid:",
        "    enabled: "
        + flag(
            bool(host.arrays), f"found {', '.join(host.arrays)}" if host.arrays else "no md arrays"
        ),
        "  smart:",
    ]
    if host.smart_devices is None:
        lines.append("    enabled: false  # smartctl not installed")
    elif not host.smart_devices:
        lines.append("    enabled: false  # smartctl found no drives (labcat may need root)")
    else:
        lines += [
            "    enabled: true",
            f"    devices: [{', '.join(map(quote, host.smart_devices))}]",
        ]
    lines.append("  docker:")
    if host.containers is None:
        lines.append("    enabled: false  # docker not reachable")
    else:
        lines += [f"    enabled: true  # {len(host.containers)} running", "    watch: all"]
    lines += [
        "  pm2:",
        "    enabled: " + flag(host.pm2, "pm2 found" if host.pm2 else "pm2 not installed"),
        "  systemd:",
        "    enabled: "
        + flag(host.systemd, "alerts on any failed unit" if host.systemd else "not running"),
        "  tailscale:",
        "    enabled: " + flag(host.tailscale, "installed" if host.tailscale else "not installed"),
        "  wireguard:",
        "    enabled: " + flag(host.wireguard, "installed" if host.wireguard else "not installed"),
    ]
    if host.ports:
        lines += [
            "  # Every port listening on all addresses. Remove what you don't care about.",
            "  tcp:",
        ]
        for port, name in host.ports:
            lines += [f"    - name: {quote(name)}", "      host: localhost", f"      port: {port}"]
    return "\n".join(lines) + "\n"
