import logging
from pathlib import Path

import pytest

from labcat.config import ConfigError
from labcat.plugins import load_plugins

PLUGIN = """
from pydantic import BaseModel

from labcat.checks.base import Check, CheckResult, Status


class Options(BaseModel):
    pools: list[str]
    interval: int = 300


class ZfsCheck(Check):
    def __init__(self, pool: str, interval: int) -> None:
        self.pool = pool
        self.name = f"zfs.{pool}"
        self.interval = interval

    async def run(self) -> list[CheckResult]:
        return [CheckResult(self.name, Status.OK, None, f"zfs {self.pool} online")]


def make(options: dict) -> list[ZfsCheck]:
    opts = Options.model_validate(options)
    return [ZfsCheck(pool, opts.interval) for pool in opts.pools]
"""


@pytest.fixture
def installed(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Lays out a package the way pip installs one, entry point and all."""
    (tmp_path / "labcat_zfs.py").write_text(PLUGIN)
    dist = tmp_path / "labcat_zfs-1.0.dist-info"
    dist.mkdir()
    (dist / "METADATA").write_text("Metadata-Version: 2.1\nName: labcat-zfs\nVersion: 1.0\n")
    (dist / "entry_points.txt").write_text("[labcat.checks]\nzfs = labcat_zfs:make\n")
    monkeypatch.syspath_prepend(str(tmp_path))


async def test_loads_installed_plugin(installed: None) -> None:
    checks = load_plugins({"zfs": {"pools": ["tank", "backup"], "interval": 600}})
    assert [(c.name, c.interval) for c in checks] == [("zfs.tank", 600), ("zfs.backup", 600)]
    [result] = await checks[0].run()
    assert result.message == "zfs tank online"


def test_bad_options_are_a_config_error(installed: None) -> None:
    with pytest.raises(ConfigError, match="plugin zfs"):
        load_plugins({"zfs": {"pool": "tank"}})


def test_missing_plugin_is_skipped(caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level(logging.ERROR):
        assert load_plugins({"nope": {}}) == []
    assert "skipping plugin nope" in caplog.text
