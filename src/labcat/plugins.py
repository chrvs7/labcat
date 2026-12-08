import logging
from importlib.metadata import entry_points
from typing import Any

from labcat.checks.base import Check
from labcat.config import ConfigError

log = logging.getLogger(__name__)

GROUP = "labcat.checks"


def load_plugins(configs: dict[str, dict[str, Any]]) -> list[Check]:
    """Builds checks from installed packages.

    A package registers a factory under the "labcat.checks" entry point group.
    labcat calls it with that plugin's options from the config, and it returns
    one Check or a list of them.
    """
    available = {ep.name: ep for ep in entry_points(group=GROUP)}
    checks: list[Check] = []
    for name, options in configs.items():
        if name not in available:
            log.error("skipping plugin %s: no installed package provides it", name)
            continue
        factory = available[name].load()
        try:
            made = factory(options)
        except (ValueError, TypeError) as e:
            # pydantic's ValidationError is a ValueError, so bad options land here.
            raise ConfigError(f"plugin {name}: {e}") from None
        checks += made if isinstance(made, list) else [made]
    return checks
