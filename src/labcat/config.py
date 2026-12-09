import os
import re
import socket
from pathlib import Path
from typing import Any, Literal, Self

import yaml
from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    ValidationError,
    field_validator,
    model_validator,
)

from labcat.cron import Cron

ENV_PATTERN = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)\}")


class ConfigError(Exception):
    pass


class Model(BaseModel):
    # fail on typos instead of ignoring them
    # field docstrings end up in docs/config.md
    model_config = ConfigDict(extra="forbid", use_attribute_docstrings=True)


class Target(Model):
    url: str
    """An Apprise URL, like discord://id/token or ntfy://topic. Use ${VAR} for secrets."""
    min_severity: Literal["warn", "crit"] = "warn"
    """Only send alerts at this level or worse. Recoveries follow the alert they close."""
    crit_ping: str | None = None
    """Discord only: who to mention on CRIT alerts, like "@everyone" or "<@&role_id>"."""


class SummaryConfig(Model):
    """A periodic message with uptime, restarts, disk growth and alerts. Needs history."""

    enabled: bool = False
    cron: str = "0 18 * * SUN"
    """When to send it, as a 5 field cron in the host's time zone."""

    @field_validator("cron")
    @classmethod
    def valid_cron(cls, value: str) -> str:
        Cron(value)
        return value


class NotifyConfig(Model):
    """Where alerts go and how often."""

    targets: list[Target] = Field(default_factory=list)
    """Alert destinations. With none, alerts only show up in labcat's log."""
    cooldown_minutes: int = Field(default=30, ge=1)
    """While something stays broken, repeat the alert this often."""
    fail_threshold: int = Field(default=2, ge=1)
    """Failures in a row before alerting, and OKs in a row before recovering."""
    mute: list[str] = Field(default_factory=list)
    """Alert keys to never send, like "disk./" or "docker.*". The key is the alert
    title after the status, with a dot after the check name. Still logged and kept in history."""
    summary: SummaryConfig = Field(default_factory=SummaryConfig)


class HeartbeatConfig(Model):
    """Pings a dead man's switch (healthchecks.io, an Uptime Kuma push monitor...)
    so you hear about it when labcat itself stops."""

    url: str | None = None
    """URL to GET every interval. Off when empty."""
    interval: int = Field(default=300, ge=30)


class HistoryConfig(Model):
    """Every result and alert is kept in SQLite for the summary."""

    enabled: bool = True
    path: Path = Path("labcat.db")
    """Relative paths are from the working directory (/data in the Docker image)."""
    retention_days: int = Field(default=30, ge=1)
    """Results older than this are deleted."""


Enabled = bool | Literal["auto"]


class MountConfig(Model):
    path: str
    warn: float | None = Field(default=None, gt=0, le=100)
    """Overrides checks.disk.warn for this mount."""
    crit: float | None = Field(default=None, gt=0, le=100)
    """Overrides checks.disk.crit for this mount."""


class DiskConfig(Model):
    """Space used on each filesystem."""

    enabled: Enabled = True
    interval: int = Field(default=300, ge=5)
    mounts: Literal["auto"] | list[str | MountConfig] = "auto"
    """auto finds every writable filesystem on a block device. A list entry can be
    a path, or {path, warn, crit} to give that mount its own thresholds."""
    warn: float = Field(default=80, gt=0, le=100)
    """Percent used."""
    crit: float = Field(default=90, gt=0, le=100)
    """Percent used."""


class SystemConfig(Model):
    """CPU, memory, load and CPU temperature."""

    enabled: bool = True
    interval: int = Field(default=60, ge=5)
    cpu_warn: float = Field(default=95, gt=0, le=100)
    """Percent, averaged over the interval. Busy is fine, so this only warns."""
    memory_warn: float = Field(default=90, gt=0, le=100)
    memory_crit: float = Field(default=95, gt=0, le=100)
    load_warn: float = Field(default=2.0, gt=0)
    """5 minute load average divided by the number of cores."""
    temp_warn: float = 85
    """Celsius, hottest CPU sensor. Drives are covered by smart."""
    temp_crit: float = 95


class RaidConfig(Model):
    """Linux md arrays from /proc/mdstat: degraded, failed disks, rebuilds."""

    enabled: Enabled = "auto"
    interval: int = Field(default=60, ge=5)


class SmartConfig(Model):
    """Drive health from smartctl. Needs root, or SYS_RAWIO in Docker (and
    SYS_ADMIN for NVMe drives)."""

    enabled: Enabled = "auto"
    interval: int = Field(default=3600, ge=60)
    """SMART data changes slowly, and some drives spin up to answer."""
    devices: Literal["auto"] | list[str] = "auto"
    """auto uses smartctl --scan."""
    timeout: float = Field(default=30, gt=0)
    temp_warn: int = 50
    """Celsius, for SATA drives."""
    temp_crit: int = 60
    nvme_temp_warn: int = 70
    """NVMe drives run a lot hotter than spinning disks, and that's normal."""
    nvme_temp_crit: int = 80


class DockerConfig(Model):
    """Stopped containers, restart loops and containers unhealthy for too long."""

    enabled: Enabled = "auto"
    interval: int = Field(default=60, ge=5)
    host: str = Field(
        default_factory=lambda: os.environ.get("DOCKER_HOST", "unix:///var/run/docker.sock")
    )
    """Defaults to $DOCKER_HOST, then the local socket. Point it at a read-only socket proxy."""
    watch: Literal["all"] | list[str] = "all"
    """Container names. Listed containers alert when they're missing."""
    ignore: list[str] = Field(default_factory=list)
    restart_alert: int = Field(default=3, ge=1)
    """Restarts within an hour that count as a restart loop."""
    unhealthy_minutes: int = Field(default=5, ge=0)
    """How long a health check can fail before alerting."""


class SystemdConfig(Model):
    """Failed units, inactive units you care about, and restart loops."""

    enabled: Enabled = "auto"
    interval: int = Field(default=60, ge=5)
    units: list[str] = Field(default_factory=list)
    """Units that should always be active."""
    any_failed: bool = True
    """Also alert on any unit on the host that ends up failed."""
    restart_alert: int = Field(default=3, ge=1)
    """Restarts within an hour that count as a restart loop."""


class Pm2Config(Model):
    """Errored, stopped and crash looping pm2 apps."""

    enabled: Enabled = "auto"
    interval: int = Field(default=60, ge=5)
    bin: str = "pm2"
    """Full path if pm2 isn't on the PATH, which is usual with nvm under systemd."""
    user: str | None = None
    """pm2 runs one daemon per user. When labcat runs as root, the user to check."""
    watch: Literal["all"] | list[str] = "all"
    ignore: list[str] = Field(default_factory=list)
    restart_alert: int = Field(default=3, ge=1)
    """Restarts within an hour that count as a restart loop."""


class TailscaleConfig(Model):
    """This node's connection and key expiry, plus peers that should stay online."""

    enabled: Enabled = "auto"
    interval: int = Field(default=120, ge=5)
    peers: list[str] = Field(default_factory=list)
    """Peer hostnames that should always be online."""
    key_expiry_days: int = Field(default=14, ge=0)
    """Warn this many days before the node key expires."""


class WireguardPeer(Model):
    name: str
    public_key: str


class WireguardConfig(Model):
    """Tunnels whose last handshake is too old. wg show needs root or NET_ADMIN."""

    enabled: Enabled = "auto"
    interval: int = Field(default=60, ge=5)
    peers: list[WireguardPeer] = Field(default_factory=list)
    """Peers to watch, as name and public_key. Empty watches every peer with
    persistent-keepalive set, since those tunnels are meant to stay up."""
    handshake_minutes: int = Field(default=5, ge=3)
    """Active tunnels re-handshake every 2 minutes."""


class HttpConfig(Model):
    """GET a URL and check the status code, a keyword and response time."""

    name: str
    url: str
    interval: int = Field(default=60, ge=5)
    timeout: float = Field(default=10, gt=0)
    expect_status: int = 200
    keyword: str | None = None
    """Text the response body has to contain."""
    warn_ms: int | None = None
    verify_tls: bool = True


class TcpConfig(Model):
    """Checks that a port accepts connections."""

    name: str
    host: str
    port: int = Field(ge=1, le=65535)
    interval: int = Field(default=60, ge=5)
    timeout: float = Field(default=5, gt=0)


class PingConfig(Model):
    """ICMP ping, for packet loss and round trip time."""

    name: str
    host: str
    interval: int = Field(default=60, ge=5)
    count: int = Field(default=3, ge=1, le=20)
    warn_ms: float | None = None
    warn_loss: float = Field(default=50, ge=0, le=100)
    """Percent. Losing one packet out of a few is common on wifi."""


class CommandConfig(Model):
    """Runs a command. Exit 0 is OK, 1 WARN, 2 CRIT, 3 UNKNOWN, like Nagios plugins.
    The first line of output becomes the alert message."""

    name: str
    run: str | list[str]
    """A string is split like a shell would, but isn't run through one."""
    interval: int = Field(default=300, ge=5)
    timeout: float = Field(default=30, gt=0)


class MinecraftConfig(Model):
    """Java server status ping. Catches frozen servers whose port is still open.
    Needs the minecraft extra: pip install "labcat[minecraft]"."""

    name: str
    host: str
    port: int = Field(default=25565, ge=1, le=65535)
    interval: int = Field(default=60, ge=5)
    timeout: float = Field(default=5, gt=0)


class JellyfinConfig(Model):
    """Jellyfin's health endpoint, and failed scheduled tasks like library scans."""

    name: str
    url: str
    api_key: str | None = None
    """Optional. With one, failed scheduled tasks alert too."""
    interval: int = Field(default=300, ge=5)
    timeout: float = Field(default=10, gt=0)


class ChecksConfig(Model):
    """Every check. List style ones (http, tcp...) need a unique name each."""

    disk: DiskConfig = Field(default_factory=DiskConfig)
    system: SystemConfig = Field(default_factory=SystemConfig)
    raid: RaidConfig = Field(default_factory=RaidConfig)
    smart: SmartConfig = Field(default_factory=SmartConfig)
    docker: DockerConfig = Field(default_factory=DockerConfig)
    pm2: Pm2Config = Field(default_factory=Pm2Config)
    systemd: SystemdConfig = Field(default_factory=SystemdConfig)
    tailscale: TailscaleConfig = Field(default_factory=TailscaleConfig)
    wireguard: WireguardConfig = Field(default_factory=WireguardConfig)
    http: list[HttpConfig] = Field(default_factory=list)
    tcp: list[TcpConfig] = Field(default_factory=list)
    ping: list[PingConfig] = Field(default_factory=list)
    command: list[CommandConfig] = Field(default_factory=list)
    minecraft: list[MinecraftConfig] = Field(default_factory=list)
    jellyfin: list[JellyfinConfig] = Field(default_factory=list)
    plugins: dict[str, dict[str, Any]] = Field(default_factory=dict)
    """Checks from other packages, keyed by entry point name. See docs/writing-a-check.md."""

    @model_validator(mode="after")
    def unique_names(self) -> Self:
        # names are alert keys, dupes would share state
        for kind in ("http", "tcp", "ping", "command", "minecraft", "jellyfin"):
            names = [item.name for item in getattr(self, kind)]
            dupes = sorted({n for n in names if names.count(n) > 1})
            if dupes:
                raise ValueError(f"duplicate {kind} check names: {', '.join(dupes)}")
        return self


class Config(Model):
    host_name: str = Field(default_factory=socket.gethostname)
    """Shown at the start of every alert. Defaults to the machine's hostname."""
    notify: NotifyConfig = Field(default_factory=NotifyConfig)
    history: HistoryConfig = Field(default_factory=HistoryConfig)
    heartbeat: HeartbeatConfig = Field(default_factory=HeartbeatConfig)
    checks: ChecksConfig = Field(default_factory=ChecksConfig)

    @model_validator(mode="after")
    def summary_needs_history(self) -> Self:
        if self.notify.summary.enabled and not self.history.enabled:
            raise ValueError("notify.summary is built from history, so history must be enabled")
        return self


def expand_env(value: Any) -> Any:
    if isinstance(value, str):
        return ENV_PATTERN.sub(_env_lookup, value)
    if isinstance(value, list):
        return [expand_env(v) for v in value]
    if isinstance(value, dict):
        return {k: expand_env(v) for k, v in value.items()}
    return value


def _env_lookup(match: re.Match[str]) -> str:
    name = match.group(1)
    if name not in os.environ:
        raise ConfigError(f"environment variable {name} is not set")
    return os.environ[name]


def load_config(path: Path) -> Config:
    try:
        raw = yaml.safe_load(path.read_text())
    except FileNotFoundError:
        raise ConfigError(f"config file not found: {path}") from None
    except yaml.YAMLError as e:
        raise ConfigError(f"{path} is not valid YAML: {e}") from None
    if raw is None:
        raw = {}
    if not isinstance(raw, dict):
        raise ConfigError(f"{path} should be a YAML mapping at the top level")
    try:
        return Config.model_validate(expand_env(raw))
    except ValidationError as e:
        raise ConfigError(_format_errors(e)) from None


def _format_errors(error: ValidationError) -> str:
    lines = ["config has errors:"]
    for err in error.errors():
        where = ".".join(str(part) for part in err["loc"])
        lines.append(f"  {where}: {err['msg']}")
    return "\n".join(lines)
