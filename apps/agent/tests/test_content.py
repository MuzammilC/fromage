from pathlib import Path

import pytest
from fromage_agent.content import UnknownExamDefinition, load_library

CONTENT = Path(__file__).resolve().parents[3] / "content"


def test_loads_the_definition_and_only_its_reviewed_items():
    library = load_library(CONTENT)
    definition, items = library.for_ref("delf-a2-tp@1")
    assert definition.id == "delf-a2-tp"
    assert items
    assert {i.root.status.value for i in items} == {"reviewed"}
    assert {i.root.exam_definition.root for i in items} == {"delf-a2-tp@1"}


def test_unknown_exam_definition_is_reported_by_name():
    with pytest.raises(UnknownExamDefinition, match="delf-b9@1"):
        load_library(CONTENT).for_ref("delf-b9@1")


def test_an_item_for_a_missing_definition_stops_start_up(tmp_path):
    (tmp_path / "exams").mkdir()
    (tmp_path / "items").mkdir()
    source = next((CONTENT / "items").glob("a2-*.yaml"))
    (tmp_path / "items" / source.name).write_text(source.read_text(encoding="utf-8"))
    with pytest.raises(ValueError, match="delf-a2-tp@1"):
        load_library(tmp_path)
