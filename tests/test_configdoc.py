from pathlib import Path

from labcat.configdoc import render

DOC = Path(__file__).parent.parent / "docs" / "config.md"


def test_config_reference_is_current() -> None:
    # If this fails: python -m labcat.configdoc > docs/config.md
    assert DOC.read_text() == render()


def test_machine_specific_defaults_stay_out() -> None:
    # Both default to something read from the machine that generates the docs.
    doc = render()
    assert "| `host_name` | str | see notes |" in doc
    assert "| `host` | str | see notes |" in doc
