"""Loads Exam Definitions and their reviewed Items from `content/` at start-up."""

import os
from dataclasses import dataclass
from pathlib import Path

import yaml
from fromage_exam_definition import ExamDefinition, Item, load_exam_definition, parse_item

CONTENT_DIR_ENV = "FROMAGE_CONTENT_DIR"


class UnknownExamDefinition(KeyError):
    """A Session refers to an Exam Definition this agent does not have."""


def content_dir() -> Path:
    """`FROMAGE_CONTENT_DIR`, else `content/` at the repo root (running from a checkout)."""
    if configured := os.environ.get(CONTENT_DIR_ENV):
        return Path(configured)
    return Path(__file__).resolve().parents[4] / "content"


@dataclass(frozen=True)
class ContentLibrary:
    definitions: dict[str, ExamDefinition]
    items: dict[str, list[Item]]
    """Reviewed Items by the Exam Definition ref they belong to."""

    def for_ref(self, ref: str) -> tuple[ExamDefinition, list[Item]]:
        if ref not in self.definitions:
            raise UnknownExamDefinition(ref)
        return self.definitions[ref], list(self.items.get(ref, []))


def load_library(root: Path | None = None) -> ContentLibrary:
    """Reads every Exam Definition and Item. A broken file stops the start-up, not a Session."""
    root = root or content_dir()
    definitions: dict[str, ExamDefinition] = {}
    for path in sorted((root / "exams").glob("*.yaml")):
        definition = load_exam_definition(path)
        definitions[f"{definition.id}@{definition.version}"] = definition

    items: dict[str, list[Item]] = {ref: [] for ref in definitions}
    for path in sorted((root / "items").glob("*.yaml")):
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
        ref = data.get("exam_definition") if isinstance(data, dict) else None
        if ref not in definitions:
            raise ValueError(f"{path.name}: unknown Exam Definition {ref!r}")
        item = parse_item(data, definitions[ref])
        if item.root.status.value == "reviewed":
            items[ref].append(item)
    return ContentLibrary(definitions, items)
