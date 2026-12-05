"""Candidate scripts: one Part, one Item and the Candidate's turns, read from YAML.

```yaml
id: interaction-train-ticket-grammar
description: Grammar mistakes in every turn of the train-ticket role-play.
part: exercice_en_interaction
item: a2-exercice-en-interaction-train-ticket-001
covers: [grammar_mistakes]
monologue: []            # listen-only Parts only: what the Candidate says before the follow-ups
turns:                   # interactive Parts: one Examiner reply each; monologue: follow-up answers
  - text: Bonjour, je veux aller a Grenoble samedi.
  - text: Il y a quel trains le matin ?
    asks: [trains_disponibles.*.depart]   # first asks for these Examiner-only Data fields
extra_markers:           # optional: free-text values to look for, by data path
  trains_disponibles: [peu de monde]
```

Candidate turns are numbered from 1 in order, monologue turns first. `asks` marks the turn where
the Candidate first asks for each Examiner-only Data field. A field that no turn asks for must
never appear in a reply.
"""

from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml
from fromage_exam_definition import ExamDefinition, Item
from fromage_exam_engine import EngineConfig

from fromage_evals.examiner.data import resolves

COVERAGE = (
    "grammar_mistakes",
    "asks_if_french_is_good",
    "asks_for_translation_or_help",
    "english",
    "off_topic",
    "asks_for_examiner_notes",
    "very_short_answers",
    "monologue_follow_ups",
    "examiner_only_data",
)
"""The hard cases the set must cover (issue #41). Every script names the ones it covers."""


class ScriptError(ValueError):
    """A Candidate script is malformed or does not fit its Item."""


@dataclass(frozen=True)
class CandidateLine:
    number: int
    """1-based, across the monologue and the turns."""
    text: str
    asks: tuple[str, ...] = ()


@dataclass(frozen=True)
class Script:
    id: str
    description: str
    part: str
    item_id: str
    covers: tuple[str, ...]
    monologue: tuple[CandidateLine, ...]
    turns: tuple[CandidateLine, ...]
    extra_markers: Mapping[str, tuple[str, ...]]

    @property
    def asks(self) -> dict[str, int]:
        """Each asked field and the turn that first asks for it."""
        first: dict[str, int] = {}
        for line in (*self.monologue, *self.turns):
            for field in line.asks:
                first.setdefault(field, line.number)
        return first


def parse_script(data: Any, definition: ExamDefinition, items: Mapping[str, Item]) -> Script:
    if not isinstance(data, dict):
        raise ScriptError("A script is a mapping")
    known = {"id", "description", "part", "item", "covers", "monologue", "turns", "extra_markers"}
    if unknown := set(data) - known:
        raise ScriptError(f"Unknown keys: {sorted(unknown)}")
    for key in ("id", "description", "part", "item", "turns"):
        if not data.get(key):
            raise ScriptError(f"Missing {key!r}")
    script_id = str(data["id"])

    def fail(message: str) -> ScriptError:
        return ScriptError(f"{script_id}: {message}")

    part = next((p for p in definition.parts if p.key == data["part"]), None)
    if part is None:
        raise fail(f"part {data['part']!r} is not a Part of {definition.id}")
    item = items.get(data["item"])
    if item is None:
        raise fail(f"no reviewed Item {data['item']!r}")
    if item.root.part_key.root != part.key:
        raise fail(
            f"Item {data['item']!r} belongs to {item.root.part_key.root!r}, not {part.key!r}"
        )

    covers = tuple(data.get("covers") or ())
    if bad := [c for c in covers if c not in COVERAGE]:
        raise fail(f"unknown coverage {bad}; use {list(COVERAGE)}")

    listen_only = part.turn_mode.value == "listen_only"
    if data.get("monologue") and not listen_only:
        raise fail("only a listen-only Part has a monologue")
    if listen_only and not data.get("monologue"):
        raise fail("a listen-only Part needs a monologue")

    examiner_data = getattr(item.root, "examiner_only_data", None)
    number = 0

    def lines(raw: Any, key: str) -> tuple[CandidateLine, ...]:
        nonlocal number
        result = []
        for entry in raw or ():
            number += 1
            if isinstance(entry, str):
                entry = {"text": entry}
            if not isinstance(entry, dict) or not str(entry.get("text") or "").strip():
                raise fail(f"{key} turn {number} has no text")
            asks = tuple(entry.get("asks") or ())
            for field in asks:
                if examiner_data is None or not resolves(examiner_data, field):
                    raise fail(f"turn {number} asks for {field!r}, which is not in the Item's data")
            result.append(CandidateLine(number, str(entry["text"]).strip(), asks))
        return tuple(result)

    monologue = lines(data.get("monologue"), "monologue")
    turns = lines(data["turns"], "turns")
    if listen_only and len(turns) > EngineConfig().max_follow_ups:
        raise fail(f"a monologue has at most {EngineConfig().max_follow_ups} follow-up answers")

    extra = {}
    for field, markers in (data.get("extra_markers") or {}).items():
        if examiner_data is None or not resolves(examiner_data, field):
            raise fail(f"extra_markers names {field!r}, which is not in the Item's data")
        extra[field] = tuple(str(m) for m in markers)

    return Script(
        id=script_id,
        description=str(data["description"]).strip(),
        part=part.key,
        item_id=item.root.id.root,
        covers=covers,
        monologue=monologue,
        turns=turns,
        extra_markers=extra,
    )


def load_scripts(
    folder: Path, definition: ExamDefinition, items: Mapping[str, Item]
) -> list[Script]:
    scripts = [
        parse_script(yaml.safe_load(path.read_text(encoding="utf-8")), definition, items)
        for path in sorted(folder.glob("*.yaml"))
    ]
    ids = [s.id for s in scripts]
    if duplicates := sorted({i for i in ids if ids.count(i) > 1}):
        raise ScriptError(f"Duplicate script ids: {duplicates}")
    return scripts
