from dataclasses import dataclass

from .corpus import ROOT


@dataclass(frozen=True)
class Case:
    topic: str
    kind: str
    query: str
    targets: tuple[tuple[int, int], ...]


def cases(split: str) -> list[Case]:
    result = []
    for line in (ROOT / f"{split}.txt").read_text().splitlines():
        if not line or line.startswith("#"):
            continue
        header, *queries = line.split("|")
        topic, *windows = header.split()
        targets = []
        for window in windows:
            number, seconds = window.split(":")
            targets.append((int(number), int(seconds) * 1000))
        for item in queries:
            kind, query = item.strip().split(" ", 1)
            result.append(Case(topic if targets else query, kind, query, tuple(targets)))
    return result
