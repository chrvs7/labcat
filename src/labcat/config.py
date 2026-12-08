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
    # Typos in a config key should fail loudly instead of being ignored.
    model_config = ConfigDict(extra="forbid")


class Target(Model):
    url: str
    min_severity: Literal["warn", "crit"] = "warn"


class SummaryConfig(Model):
    enabled: bool = False
    # In the host's local time zone.
    cron: str = "0 18 * * SUN"

    @field_validator("cron")
    @classmethod
    def valid_cron(cls, value: str) -> str:
        Cron(value)
        return value


class NotifyConfig(Model):
    targets: list[Target] = Field(default_factory=list)
    cooldown_minutes: int = Field(default=30, ge=1)
    fail_threshold: int = Field(default=2, ge=1)
    summary: SummaryConfig = Field(default_factory=SummaryConfig)


class HeartbeatConfig(Model):
    # A dead man's switch URL (healthchecks.io, Uptime Kuma push, ...) that
    # alerts you when labcat stops checking in.
    url: str | None = None
    interval: int = Field(default=300, ge=30)


class HistoryConfig(Model):
    enabled: bool = True
    path: Path = Path("labcat.db")
    retention_days: int = Field(default=30, ge=1)


Enabled = bool | Literal["auto"]


class DiskConfig(Model):
    enabled: Enabled = True
    interval: int = Field(default=300, ge=5)
    mounts: Literal["auto"] | list[str] = "auto"
    warn: float = Field(default=80, gt=0, le=100)
    crit: float = Field(default=90, gt=0, le=100)


class SystemConfig(Model):
    enabled: bool = True
    interval: int = Field(default=60, ge=5)
    # CPU is averaged over the interval. Busy is fine, so this only warns.
    cpu_warn: float = Field(default=95, gt=0, le=100)
    memory_warn: float = Field(default=90, gt=0, le=100)
    memory_crit: float = Field(default=95, gt=0, le=100)
    # 5 minute load average divided by the number of cores.
    load_warn: float = Field(default=2.0, gt=0)
    temp_warn: float = 85
    temp_crit: float = 95


class RaidConfig(Model):
    enabled: Enabled = "auto"
    interval: int = Field(default=60, ge=5)


class SmartConfig(Model):
    enabled: Enabled = "auto"
    # SMART data changes slowly and some drives wake up to answer.
    interval: int = Field(default=3600, ge=60)
    devices: Literal["auto"] | list[str] = "auto"
    timeout: float = Field(default=30, gt=0)
    temp_warn: int = 50
    temp_crit: int = 60
    # NVMe drives run a lot hotter than spinning disks and that's normal.
    nvme_temp_warn: int = 70
    nvme_temp_crit: int = 80


class DockerConfig(Model):
    enabled: Enabled = "auto"
    interval: int = Field(default=60, ge=5)
    host: str = Field(
        default_factory=lambda: os.environ.get("DOCKER_HOST", "unix:///var/run/docker.sock")
    )
    watch: Literal["all"] | list[str] = "all"
    ignore: list[str] = Field(default_factory=list)
    restart_alert: int = Field(default=3, ge=1)
    unhealthy_minutes: int = Field(default=5, ge=0)


class SystemdConfig(Model):
    enabled: Enabled = "auto"
    interval: int = Field(default=60, ge=5)
    # Units that should always be active.
    units: list[str] = Field(default_factory=list)
    # Also alert on any unit on the host that ends up failed.
    any_failed: bool = True
    restart_alert: int = Field(default=3, ge=1)


class Pm2Config(Model):
    enabled: Enabled = "auto"
    interval: int = Field(default=60, ge=5)
    # Under nvm, pm2 usually isn't on the PATH a systemd service gets.
    bin: str = "pm2"
    # pm2 keeps one daemon per user. When labcat runs as root (for smart and
    # wireguard), set this to the user whose pm2 you want to watch.
    user: str | None = None
    watch: Literal["all"] | list[str] = "all"
    ignore: list[str] = Field(default_factory=list)
    restart_alert: int = Field(default=3, ge=1)


class TailscaleConfig(Model):
    enabled: Enabled = "auto"
    interval: int = Field(default=120, ge=5)
    # Peers (by hostname) that should always be online.
    peers: list[str] = Field(default_factory=list)
    key_expiry_days: int = Field(default=14, ge=0)


class WireguardPeer(Model):
    name: str
    public_key: str


class WireguardConfig(Model):
    enabled: Enabled = "auto"
    interval: int = Field(default=60, ge=5)
    # Empty means every peer with persistent-keepalive set, since those are
    # the tunnels that are supposed to stay up.
    peers: list[WireguardPeer] = Field(default_factory=list)
    # Active tunnels re-handshake every 2 minutes.
    handshake_minutes: int = Field(default=5, ge=3)


class HttpConfig(Model):
    name: str
    url: str
    interval: int = Field(default=60, ge=5)
    timeout: float = Field(default=10, gt=0)
    expect_status: int = 200
    keyword: str | None = None
    warn_ms: int | None = None
    verify_tls: bool = True


class TcpConfig(Model):
    name: str
    host: str
    port: int = Field(ge=1, le=65535)
    interval: int = Field(default=60, ge=5)
    timeout: float = Field(default=5, gt=0)


class PingConfig(Model):
    name: str
    host: str
    interval: int = Field(default=60, ge=5)
    count: int = Field(default=3, ge=1, le=20)
    warn_ms: float | None = None
    # Losing one packet out of a few is common on wifi and not worth a page.
    warn_loss: float = Field(default=50, ge=0, le=100)


class CommandConfig(Model):
    name: str
    # A string is split like a shell would, but it isn't run through a shell.
    run: str | list[str]
    interval: int = Field(default=300, ge=5)
    timeout: float = Field(default=30, gt=0)


class MinecraftConfig(Model):
    name: str
    host: str
    port: int = Field(default=25565, ge=1, le=65535)
    interval: int = Field(default=60, ge=5)
    timeout: float = Field(default=5, gt=0)


class JellyfinConfig(Model):
    name: str
    url: str
    # Optional. With a key, failed scheduled tasks (like library scans) alert too.
    api_key: str | None = None
    interval: int = Field(default=300, ge=5)
    timeout: float = Field(default=10, gt=0)


class ChecksConfig(Model):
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
    # Checks from other packages, by entry point name. Each one validates its own options.
    plugins: dict[str, dict[str, Any]] = Field(default_factory=dict)

    @model_validator(mode="after")
    def unique_names(self) -> Self:
        # Names become alert keys, so two checks sharing one would share state.
        for kind in ("http", "tcp", "ping", "command", "minecraft", "jellyfin"):
            names = [item.name for item in getattr(self, kind)]
            dupes = sorted({n for n in names if names.count(n) > 1})
            if dupes:
                raise ValueError(f"duplicate {kind} check names: {', '.join(dupes)}")
        return self


class Config(Model):
    host_name: str = Field(default_factory=socket.gethostname)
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
