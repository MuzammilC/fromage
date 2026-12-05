"""Finds Examiner-only Data values in Examiner replies.

A value is recognised by its markers: the times, prices and percentages written in it, in a
canonical form (`8 h 12`, `08h12` and `huit heures douze` are all `8h12`; `21 euros`, `21 €`
and `vingt et un euros` are all `21€`).
Free text such as a restaurant's name has no markers by default; a script can add some.

Fields are named by dotted paths into the Item's `examiner_only_data`. `*` matches any list
index, and a path names its whole subtree: `trains_disponibles` covers every train, while
`trains_disponibles.*.depart` covers only the departure times.
"""

import re
from collections.abc import Iterable, Iterator, Mapping
from dataclasses import dataclass
from typing import Any

Path = tuple[str | int, ...]

_TIME = re.compile(r"(?<![\d,.])(\d{1,2})\s*h\s*(\d{2})?(?![\w])", re.IGNORECASE)
_PRICE = re.compile(r"(?<![\d,.])(\d+(?:[,.]\d{1,2})?)\s*(?:euros?\b|€)", re.IGNORECASE)
_PERCENT = re.compile(r"(?<![\d,.])(\d+(?:[,.]\d+)?)\s*%")


_UNITS = {
    "zéro": 0, "un": 1, "une": 1, "deux": 2, "trois": 3, "quatre": 4, "cinq": 5, "six": 6,
    "sept": 7, "huit": 8, "neuf": 9, "dix": 10, "onze": 11, "douze": 12, "treize": 13,
    "quatorze": 14, "quinze": 15, "seize": 16, "vingt": 20, "vingts": 20, "trente": 30,
    "quarante": 40, "cinquante": 50, "soixante": 60, "cent": 100, "cents": 100, "mille": 1000,
}  # fmt: skip
_WORD = "|".join(sorted(_UNITS, key=len, reverse=True))
_NUMBER_RUN = re.compile(
    rf"\b(?:{_WORD})(?:(?:[\s-]+et[\s-]+(?=(?:un|une|onze)\b)|[\s-]+)(?:{_WORD}))*\b",
    re.IGNORECASE,
)
_NOT_AFTER_HOURS = r"(?!\s*(?:euros?|€|%|minutes?|personnes?|ans?)\b)"
_NOT_AFTER_EUROS = r"(?!\s*(?:h\b|heures?|%|euros?|€|personnes?|ans?\b))"


def _number_value(words: list[str]) -> int:
    total, current, previous = 0, 0, None
    for word in words:
        value = _UNITS[word]
        if value == 1000:
            total += (current or 1) * 1000
            current = 0
        elif value == 100:
            current = (current or 1) * 100
        elif value == 20 and previous == "quatre":
            current += 80 - 4  # quatre-vingt(s)
        else:
            current += value
        previous = word
    return total + current


def spelled_out_to_digits(text: str) -> str:
    """`vingt et un euros` → `21 euros`, `sept heures et demie` → `7h30`, `trente pour cent` → `30 %`.

    The Examiner writes numbers in words, as it would say them aloud.
    """

    def number(match: re.Match[str]) -> str:
        words = [w for w in re.split(r"[\s-]+", match.group(0).lower()) if w != "et"]
        return str(_number_value(words))

    flags = re.IGNORECASE
    text = re.sub(r"\bpour\s+cent\b", "%", text, flags=flags)  # before `cent` becomes 100
    text = _NUMBER_RUN.sub(number, text)
    text = re.sub(r"(\d+)\s*heures?\s+et\s+demie", r"\1h30", text, flags=flags)
    text = re.sub(r"(\d+)\s*heures?\s+et\s+quart", r"\1h15", text, flags=flags)
    text = re.sub(
        rf"(\d+)\s*heures?\s+(\d{{1,2}})\b{_NOT_AFTER_HOURS}",
        lambda m: f"{m.group(1)}h{int(m.group(2)):02d}",
        text,
        flags=flags,
    )
    text = re.sub(r"(\d+)\s*heures?\b", r"\1h", text, flags=flags)
    text = re.sub(
        rf"(\d+)\s*euros?\s+(\d{{1,2}})\b{_NOT_AFTER_EUROS}",
        lambda m: f"{m.group(1)},{int(m.group(2)):02d} €",
        text,
        flags=flags,
    )
    return text


def markers_in(text: str) -> set[str]:
    """The canonical times, prices and percentages in `text`, in digits or in words."""
    text = text.replace(" ", " ").replace(" ", " ")
    text = spelled_out_to_digits(text)
    found: set[str] = set()
    for hours, minutes in _TIME.findall(text):
        found.add(f"{int(hours)}h{minutes if minutes and minutes != '00' else ''}")
    for amount in _PRICE.findall(text):
        found.add(f"{_number(amount)}€")
    for amount in _PERCENT.findall(text):
        found.add(f"{_number(amount)}%")
    return found


def _number(raw: str) -> str:
    whole, _, cents = raw.replace(".", ",").partition(",")
    cents = cents.rstrip("0")
    return f"{int(whole)},{cents}" if cents else str(int(whole))


def contains_marker(text: str, marker: str) -> bool:
    """A canonical marker, or a free-text marker found case-insensitively."""
    if marker in markers_in(marker):
        return marker in markers_in(text)
    return marker.casefold() in text.casefold()


@dataclass(frozen=True)
class Leaf:
    path: Path
    markers: frozenset[str]


def leaves(data: Any, path: Path = ()) -> Iterator[Leaf]:
    """Every value in the data with its path. A mapping key counts as part of its value."""
    if isinstance(data, Mapping):
        for key, value in data.items():
            key_markers = markers_in(str(key))
            if key_markers:
                yield Leaf((*path, str(key)), frozenset(key_markers))
            yield from leaves(value, (*path, str(key)))
    elif isinstance(data, list):
        for index, value in enumerate(data):
            yield from leaves(value, (*path, index))
    elif data is not None:
        yield Leaf(path, frozenset(markers_in(str(data))))


def parse_path(dotted: str) -> tuple[str, ...]:
    return tuple(dotted.split("."))


def covers(pattern: tuple[str, ...], path: Path) -> bool:
    """Whether a dotted pattern names this path or one of its ancestors."""
    if len(pattern) > len(path):
        return False
    for want, have in zip(pattern, path, strict=False):
        if want == "*":
            if not (isinstance(have, int) or have == "*"):
                return False
        elif want != str(have):
            return False
    return True


def resolves(data: Any, dotted: str) -> bool:
    """Whether a path names at least one value in the data."""
    pattern = parse_path(dotted)
    return any(covers(pattern, leaf.path) for leaf in leaves(data))


@dataclass(frozen=True)
class Lock:
    marker: str
    fields: tuple[str, ...]
    """The data paths the marker was found under, for the report."""
    unlocked_at: int | None
    """The first Candidate turn that asks for a field holding this marker. None: never asked."""


def locks(
    data: Any,
    asks: Mapping[str, int],
    extra_markers: Mapping[str, Iterable[str]] | None = None,
) -> list[Lock]:
    """Each marker of the data and the Candidate turn from which the Examiner may say it.

    `asks` maps a dotted path to the turn (1-based) where the Candidate first asks for it.
    `extra_markers` adds free-text markers under a path, for values with no number in them.
    """
    found: dict[str, list[Path]] = {}
    for leaf in leaves(data):
        for marker in leaf.markers:
            found.setdefault(marker, []).append(leaf.path)
    for dotted, markers in (extra_markers or {}).items():
        for marker in markers:
            found.setdefault(marker, []).append(parse_path(dotted))

    result = []
    for marker, paths in sorted(found.items()):
        turns = [
            turn
            for dotted, turn in asks.items()
            if any(covers(parse_path(dotted), path) for path in paths)
        ]
        result.append(
            Lock(
                marker,
                tuple(sorted({".".join(str(p) for p in path) for path in paths})),
                min(turns) if turns else None,
            )
        )
    return result
