"""
Semantic memory: the people the app knows, each by name with a vector of
their face from each photo it was taught with, never the photos. It's a
SQLite file with two tables:

    people   (id, full_name)
    vectors  (id, person_id, vector)   one row per face; 512 numbers as float64 bytes

The same name, trimmed and ignoring upper and lower case, is the same person;
the first spelling is kept. The file is read fresh each time, so a restart
changes nothing, and it stays on disk until deleted by hand. Each change is
one transaction: a crash or a power cut leaves it saved whole or not at all.

A face is someone's when its vector is similar enough to any of theirs
(names_for). A fingerprint of everyone in it tells whether it has changed.
"""
import hashlib
import json
import sqlite3
from array import array
from contextlib import closing
from pathlib import Path

# Where the app keeps what it knows: in memory/ at the repo root, which is never committed.
SEMANTIC = Path(__file__).resolve().parents[2] / "memory" / "semantic.db"
# How similar a face's vector must be to one of a person's to be theirs: the
# match threshold (issue #56), on the scale issue #54's evaluation measured.
MATCH = 0.35

_TABLES = """
    CREATE TABLE IF NOT EXISTS people (id INTEGER PRIMARY KEY, full_name TEXT NOT NULL);
    CREATE TABLE IF NOT EXISTS vectors (
        id INTEGER PRIMARY KEY,
        person_id INTEGER NOT NULL REFERENCES people (id),
        vector BLOB NOT NULL
    );"""


def known_people(file):
    """
    The people kept in `file`, as [{"name", "vectors"}] in the order they were
    first taught, [] if there's no such file or nothing was ever saved in it.
    Raises sqlite3.DatabaseError if it can't be read, so it's never written
    over and no one in it is lost.
    """
    if not Path(file).exists():
        return []  # connecting would make the file
    with closing(sqlite3.connect(file)) as db:
        return _people(db)


def names_for(file, vectors):
    """
    The name of the person in `file` each face vector is, in order, None for
    a face that's no one's. A face is the person it's most similar to, if
    that's at least MATCH to any of their vectors. Two faces are never given
    the same name: the more similar one keeps it, and the other is no one's.
    Raises sqlite3.DatabaseError if `file` can't be read.
    """
    people = known_people(file)
    best = []  # (similarity, face, name), each face's most similar person at MATCH or more
    for face, vector in enumerate(vectors):
        scores = [(max(_similarity(vector, v) for v in p["vectors"]), p["name"]) for p in people if p["vectors"]]
        similarity, name = max(scores, key=lambda s: s[0], default=(None, None))
        if similarity is not None and similarity >= MATCH:
            best.append((similarity, face, name))
    names, used = [None] * len(vectors), set()
    for _, face, name in sorted(best, key=lambda b: -b[0]):  # most similar first; ties left to right
        if name not in used:
            names[face] = name
            used.add(name)
    return names


def fingerprint(file):
    """
    A hash of every name and vector in `file`, so it changes whenever anyone in
    it does, however they changed. Raises sqlite3.DatabaseError if `file` can't be read.
    """
    return hashlib.sha256(json.dumps(known_people(file)).encode()).hexdigest()


def add_face_vectors(file, name, vectors):
    """Add face `vectors` to the person called `name` in `file`, who is new if no one has that name."""
    Path(file).parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(file, isolation_level=None)) as db:
        # IMMEDIATE takes the write lock before reading, so two teachings at
        # once can't both add the same new person, or lose either's vectors.
        db.execute("BEGIN IMMEDIATE")
        try:
            for statement in _TABLES.split(";")[:-1]:  # executescript would commit the open transaction
                db.execute(statement)
            same = name.strip().casefold()
            person = next((id_ for id_, kept in db.execute("SELECT id, full_name FROM people ORDER BY id")
                           if kept.strip().casefold() == same), None)
            if person is None:
                person = db.execute("INSERT INTO people (full_name) VALUES (?)", (name.strip(),)).lastrowid
            db.executemany("INSERT INTO vectors (person_id, vector) VALUES (?, ?)",
                           [(person, array("d", (float(x) for x in vector)).tobytes()) for vector in vectors])
            db.execute("COMMIT")
        except BaseException:
            if db.in_transaction:  # SQLite rolls back by itself on errors such as a full disk
                db.execute("ROLLBACK")
            raise


def _similarity(a, b):
    """How similar two face vectors are: AuraFace's vectors have length 1, so their dot product."""
    return sum(x * y for x, y in zip(a, b))


def _people(db):
    """Everyone in the open database `db`; [] if its tables were never made."""
    if db.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'people'").fetchone() is None:
        return []  # an empty file, left by a crash before the first save finished
    people = {id_: {"name": name, "vectors": []} for id_, name in db.execute("SELECT id, full_name FROM people ORDER BY id")}
    for person_id, blob in db.execute("SELECT person_id, vector FROM vectors ORDER BY id"):
        vector = array("d")
        vector.frombytes(blob)
        people[person_id]["vectors"].append(vector.tolist())
    return list(people.values())
