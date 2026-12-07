"""Loads the Exam Definitions the Grader judges against, from `content/exams/`."""

import os
from pathlib import Path

from fromage_exam_definition import ExamDefinition, load_exam_definition

CONTENT_DIR_ENV = "FROMAGE_CONTENT_DIR"


def content_dir() -> Path:
    """`FROMAGE_CONTENT_DIR`, else `content/` at the repo root (running from a checkout)."""
    if configured := os.environ.get(CONTENT_DIR_ENV):
        return Path(configured)
    return Path(__file__).resolve().parents[4] / "content"


def load_definitions(root: Path | None = None) -> dict[str, ExamDefinition]:
    """Every Exam Definition, keyed by the ref a Session stores: `<id>@<version>`."""
    root = root or content_dir()
    definitions: dict[str, ExamDefinition] = {}
    for path in sorted((root / "exams").glob("*.yaml")):
        definition = load_exam_definition(path)
        definitions[f"{definition.id}@{definition.version}"] = definition
    return definitions
