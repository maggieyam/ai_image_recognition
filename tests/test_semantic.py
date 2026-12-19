import json

import pytest

from brain.memory.semantic import add_face_vectors, known_people

ANNA = [[0.6, 0.8], [0.8, 0.6], [1.0, 0.0]]


def test_a_persons_face_vectors_are_kept_under_their_name_and_nothing_else(tmp_path):
    memory = tmp_path / "semantic.json"
    add_face_vectors(memory, "Anna", ANNA)
    assert json.loads(memory.read_text()) == {"people": [{"name": "Anna", "vectors": ANNA}]}
    assert [f.name for f in tmp_path.iterdir()] == ["semantic.json"]  # no half-written copies left


def test_the_same_name_in_any_case_adds_to_that_person_and_keeps_the_first_spelling(tmp_path):
    memory = tmp_path / "semantic.json"
    add_face_vectors(memory, "Anna", ANNA)
    add_face_vectors(memory, "Ben", [[0.0, 1.0]])
    add_face_vectors(memory, "anna", [[0.0, -1.0]])
    assert known_people(memory) == [
        {"name": "Anna", "vectors": [*ANNA, [0.0, -1.0]]},
        {"name": "Ben", "vectors": [[0.0, 1.0]]},
    ]


def test_people_are_read_from_disk_so_a_restart_keeps_them(tmp_path):
    memory = tmp_path / "semantic.json"
    add_face_vectors(memory, "Anna", ANNA)
    # A restarted app has nothing in hand but the file.
    assert known_people(tmp_path / "semantic.json") == [{"name": "Anna", "vectors": ANNA}]


def test_with_no_memory_file_no_one_is_known(tmp_path):
    assert known_people(tmp_path / "semantic.json") == []


def test_a_memory_file_that_cant_be_read_fails_and_is_left_as_it_is(tmp_path):
    memory = tmp_path / "semantic.json"
    memory.write_text('{"people": [{"name": "Anna", "vec')
    with pytest.raises(ValueError):
        add_face_vectors(memory, "Ben", [[0.0, 1.0]])
    assert memory.read_text() == '{"people": [{"name": "Anna", "vec'  # no one is lost
