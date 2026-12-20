import sqlite3
import threading

import pytest

from brain.memory.semantic import add_face_vectors, known_people

ANNA = [[0.6, 0.8], [0.8, 0.6], [1.0, 0.0]]


def test_a_persons_face_vectors_are_kept_under_their_name_and_nothing_else(tmp_path):
    memory = tmp_path / "semantic.db"
    add_face_vectors(memory, "Anna", ANNA)
    assert known_people(memory) == [{"name": "Anna", "vectors": ANNA}]
    assert [f.name for f in tmp_path.iterdir()] == ["semantic.db"]  # no journal or half-written copy left


def test_the_same_name_in_any_case_adds_to_that_person_and_keeps_the_first_spelling(tmp_path):
    memory = tmp_path / "semantic.db"
    add_face_vectors(memory, "Anna", ANNA)
    add_face_vectors(memory, "Ben", [[0.0, 1.0]])
    add_face_vectors(memory, " anna ", [[0.0, -1.0]])
    assert known_people(memory) == [
        {"name": "Anna", "vectors": [*ANNA, [0.0, -1.0]]},
        {"name": "Ben", "vectors": [[0.0, 1.0]]},
    ]


def test_names_match_ignoring_case_beyond_a_to_z(tmp_path):
    memory = tmp_path / "semantic.db"
    add_face_vectors(memory, "Ölga", [[1.0, 0.0]])
    add_face_vectors(memory, "ölga", [[0.0, 1.0]])
    assert known_people(memory) == [{"name": "Ölga", "vectors": [[1.0, 0.0], [0.0, 1.0]]}]


def test_people_are_read_from_disk_so_a_restart_keeps_them(tmp_path):
    memory = tmp_path / "semantic.db"
    add_face_vectors(memory, "Anna", ANNA)
    # A restarted app has nothing in hand but the file.
    assert known_people(tmp_path / "semantic.db") == [{"name": "Anna", "vectors": ANNA}]


def test_with_no_memory_file_no_one_is_known_and_none_is_made(tmp_path):
    assert known_people(tmp_path / "semantic.db") == []
    assert list(tmp_path.iterdir()) == []


def test_an_empty_file_left_by_a_crash_before_the_first_save_means_no_one_is_known(tmp_path):
    memory = tmp_path / "semantic.db"
    memory.touch()  # what connecting leaves if the power goes before the first save is done
    assert known_people(memory) == []
    add_face_vectors(memory, "Anna", ANNA)
    assert known_people(memory) == [{"name": "Anna", "vectors": ANNA}]


def test_a_failed_save_keeps_nothing_of_it(tmp_path):
    memory = tmp_path / "semantic.db"
    add_face_vectors(memory, "Anna", ANNA)
    with pytest.raises(ValueError):
        add_face_vectors(memory, "Ben", [[0.0, 1.0], ["not a number"]])  # fails after Ben is added
    assert known_people(memory) == [{"name": "Anna", "vectors": ANNA}]


def test_a_save_sqlite_ends_itself_raises_its_own_error_and_keeps_nothing_of_it(tmp_path, monkeypatch):
    memory = tmp_path / "semantic.db"
    add_face_vectors(memory, "Anna", ANNA)
    connect = sqlite3.connect

    def full_disk(*args, **kwargs):
        db = connect(*args, **kwargs)
        db.execute("PRAGMA max_page_count = 1")  # no room to grow, so SQLite rolls back by itself
        return db

    monkeypatch.setattr(sqlite3, "connect", full_disk)
    with pytest.raises(sqlite3.OperationalError, match="full"):
        add_face_vectors(memory, "Ben", [[0.1] * 512] * 50)
    monkeypatch.undo()
    assert known_people(memory) == [{"name": "Anna", "vectors": ANNA}]


def test_a_memory_file_that_cant_be_read_fails_and_is_left_as_it_is(tmp_path):
    memory = tmp_path / "semantic.db"
    memory.write_bytes(b"not a database, and long enough to have a header....")
    before = memory.read_bytes()
    with pytest.raises(sqlite3.DatabaseError):
        known_people(memory)
    with pytest.raises(sqlite3.DatabaseError):
        add_face_vectors(memory, "Ben", [[0.0, 1.0]])
    assert memory.read_bytes() == before  # no one is lost


def test_two_teachings_of_a_new_person_at_once_make_one_person_with_both_vectors(tmp_path):
    memory = tmp_path / "semantic.db"
    start = threading.Barrier(8)

    def teach(i):
        start.wait()
        add_face_vectors(memory, "Anna" if i % 2 else "anna", [[float(i), 0.0]])

    threads = [threading.Thread(target=teach, args=(i,)) for i in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    (anna,) = known_people(memory)
    assert sorted(v[0] for v in anna["vectors"]) == [float(i) for i in range(8)]
