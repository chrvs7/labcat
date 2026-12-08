import os
import re
import socket
from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError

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
    cron: str = "0 18 * * SUN"


class NotifyConfig(Model):
    targets: list[Target] = Field(default_factory=list)
    cooldown_minutes: int = Field(default=30, ge=1)
    fail_threshold: int = Field(default=2, ge=1)
    summary: SummaryConfig = Field(default_factory=SummaryConfig)


Enabled = bool | Literal["auto"]


class DiskConfig(Model):
    enabled: Enabled = True
    interval: int = Field(default=300, ge=5)
    mounts: Literal["auto"] | list[str] = "auto"
    warn: float = Field(default=80, gt=0, le=100)
    crit: float = Field(default=90, gt=0, le=100)


class RaidConfig(Model):
    enabled: Enabled = "auto"
    interval: int = Field(default=60, ge=5)


class DockerConfig(Model):
    enabled: Enabled = "auto"
    interval: int = Field(default=60, ge=5)
    host: str = "unix:///var/run/docker.sock"
    watch: Literal["all"] | list[str] = "all"
    ignore: list[str] = Field(default_factory=list)
    restart_alert: int = Field(default=3, ge=1)
    unhealthy_minutes: int = Field(default=5, ge=0)


class ChecksConfig(Model):
    disk: DiskConfig = Field(default_factory=DiskConfig)
    raid: RaidConfig = Field(default_factory=RaidConfig)
    docker: DockerConfig = Field(default_factory=DockerConfig)


class Config(Model):
    host_name: str = Field(default_factory=socket.gethostname)
    notify: NotifyConfig = Field(default_factory=NotifyConfig)
    checks: ChecksConfig = Field(default_factory=ChecksConfig)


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
