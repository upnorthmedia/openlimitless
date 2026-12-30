"""Reads the made-up recordings of made_up.toml."""

import tomllib
from pathlib import Path
from typing import Any

FILE = Path(__file__).with_name("made_up.toml")


def load(file: Path = FILE) -> tuple[dict[str, dict[str, Any]], dict[str, dict[str, Any]]]:
    """The recordings and the days by name, each with what it is judged by. A recording's lines are
    (voice, words)."""
    said = tomllib.loads(file.read_text())
    lines = {
        name: _lines(one, file.parent)
        for name, one in (said["case"] | said["part"]).items()
        if "parts" not in one
    }
    cases = {
        name: case | {"lines": [line for part in case.get("parts", [name]) for line in lines[part]]}
        for name, case in said["case"].items()
    }
    return cases, said["day"]


def _lines(one: dict[str, Any], folder: Path) -> list[tuple[str, str]]:
    text = one.get("lines") or (folder / one["file"]).read_text()
    heads = [line.partition(": ") for line in text.splitlines() if line and not line.startswith("#")]
    return [(head.partition("/")[2], words) for head, _, words in heads]
