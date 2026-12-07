from fromage_grader.content import CONTENT_DIR_ENV, content_dir, load_definitions


def test_the_checkout_content_has_the_a2_exam_keyed_by_its_session_ref():
    definitions = load_definitions()
    assert "delf-a2-tp@1" in definitions
    assert any(c.key == "lexique" for c in definitions["delf-a2-tp@1"].grid)


def test_the_content_folder_can_be_moved_with_an_environment_variable(monkeypatch, tmp_path):
    monkeypatch.setenv(CONTENT_DIR_ENV, str(tmp_path))
    assert content_dir() == tmp_path
    assert load_definitions() == {}
