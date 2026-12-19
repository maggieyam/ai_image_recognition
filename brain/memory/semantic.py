"""
Semantic memory: the people the app knows, each by name with a vector of
their face from each photo it was taught with, never the photos:

    {"people": [{"name": "Anna", "vectors": [[512 numbers], ...]}]}

The same name, trimmed and ignoring upper and lower case, is the same person;
the first spelling is kept. The file is read fresh each time, so a restart
changes nothing, and it stays on disk until deleted by hand.
"""
import json
import os
import tempfile
import threading
from pathlib import Path

# Where the app keeps what it knows: in memory/ at the repo root, which is never committed.
SEMANTIC = Path(__file__).resolve().parents[2] / "memory" / "semantic.json"
# Held from reading the file to writing it back, so two teachings at once can't lose either's vectors.
_LOCK = threading.Lock()


def known_people(file):
    """
    The people kept in `file`, [] if there's no such file. Raises if it can't
    be read, so it's never written over and no one in it is lost.
    """
    try:
        return json.loads(Path(file).read_text())["people"]
    except FileNotFoundError:
        return []


def add_face_vectors(file, name, vectors):
    """Add face `vectors` to the person called `name` in `file`, who is new if no one has that name."""
    with _LOCK:
        people = known_people(file)
        same = name.strip().casefold()
        person = next((p for p in people if p["name"].strip().casefold() == same), None)
        if person is None:
            person = {"name": name.strip(), "vectors": []}
            people.append(person)
        person["vectors"] += [[float(x) for x in vector] for vector in vectors]
        _write(Path(file), {"people": people})


def _write(file, memory):
    """
    Write to a temporary file of its own, then rename it over `file`: a crash,
    or two writes at once, never leaves half a file.
    """
    file.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(dir=file.parent, suffix=".tmp")
    try:
        with os.fdopen(fd, "w") as out:
            json.dump(memory, out)
        os.replace(temporary, file)
    except BaseException:
        os.unlink(temporary)
        raise
