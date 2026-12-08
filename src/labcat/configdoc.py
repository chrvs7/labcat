"""Writes docs/config.md from the config models: python -m labcat.configdoc"""

import types
import typing
from typing import Any

from pydantic import BaseModel
from pydantic.fields import FieldInfo

from labcat.config import Config

INTRO = """# Config reference

Generated from `src/labcat/config.py` by `python -m labcat.configdoc`. Don't edit
it by hand: a test fails when it's out of date.

Any value can be `${NAME}` to read it from the environment. Unknown keys are an
error, so a typo doesn't quietly turn a check off. `enabled: auto` turns a check on
only if this host can run it, and logs one line when it can't.
"""

# Keys that mean the same thing everywhere, so they aren't documented per field.
COMMON = {
    "enabled": "",
    "interval": "Seconds between runs.",
    "timeout": "Seconds.",
    "name": "Shows up in alerts. Has to be unique within this list.",
}


def type_name(annotation: Any) -> str:
    if typing.get_origin(annotation) is typing.Literal:
        return " or ".join(str(a) for a in typing.get_args(annotation))
    if isinstance(annotation, types.UnionType) or typing.get_origin(annotation) is typing.Union:
        return " or ".join(type_name(a) for a in typing.get_args(annotation))
    if typing.get_origin(annotation) is list:
        return f"list of {type_name(typing.get_args(annotation)[0])}"
    if typing.get_origin(annotation) is dict:
        return "mapping"
    if annotation is type(None):
        return "none"
    if isinstance(annotation, type) and issubclass(annotation, BaseModel):
        return "section"
    return getattr(annotation, "__name__", str(annotation)).lower()


def default_text(field: FieldInfo) -> str:
    if field.is_required():
        return "required"
    if field.default_factory is list:
        return "`[]`"
    if field.default_factory is dict:
        return "`{}`"
    if field.default_factory is not None:
        # host_name and docker.host depend on the machine; the description says how.
        return "see notes"
    value = field.default
    if value is None:
        return "none"
    if isinstance(value, bool):
        return f"`{str(value).lower()}`"
    return f"`{value}`"


def nested_model(annotation: Any) -> type[BaseModel] | None:
    if typing.get_origin(annotation) is list:
        annotation = typing.get_args(annotation)[0]
    if isinstance(annotation, type) and issubclass(annotation, BaseModel):
        return annotation
    return None


def section(path: str, model: type[BaseModel], out: list[str]) -> None:
    rows = []
    children = []
    for name, field in model.model_fields.items():
        child = nested_model(field.annotation)
        if child and typing.get_origin(field.annotation) is not list and child.model_fields:
            children.append((f"{path}.{name}" if path else name, child))
            continue
        notes = (field.description or COMMON.get(name, "")).replace("|", "\\|")
        notes = " ".join(notes.split())
        if child:
            notes = f"A list, each item with the keys under `{path}.{name}`. {notes}".strip()
            children.append((f"{path}.{name}" if path else name, child))
        kind = "list" if child else type_name(field.annotation)
        rows.append(f"| `{name}` | {kind} | {default_text(field)} | {notes} |")

    if rows:
        out += [f"## {path}" if path else "## top level", ""]
        if model.__doc__ and model is not Config:
            out += [" ".join(model.__doc__.split()), ""]
        out += ["| key | type | default | notes |", "|---|---|---|---|", *rows, ""]
    for child_path, child in children:
        section(child_path, child, out)


def render() -> str:
    out = [INTRO]
    section("", Config, out)
    return "\n".join(out).rstrip() + "\n"


if __name__ == "__main__":
    print(render(), end="")
