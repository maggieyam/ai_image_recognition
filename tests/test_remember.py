import json
import logging

from brain.memory.remember import Remember
from brain.workspace import Workspace

PICTURE_ID = "9f86d081884c7d659a2feaa0c55ad015a3bf4f1b2b0b822cd15d6c15b0f00a08"
SAID = [{"saw": "I saw a woman in the rain."}, {"i_feel": "It makes me feel lonely."}, {"genres": ["noir", "romance", "fable"]}]


def described(description):
    """A workspace once every ability before Remember has run."""
    return Workspace(
        picture_id=PICTURE_ID,
        description=description,
        characters=[{"character": "a woman in a red coat", "box": [0, 0, 9, 9], "emotion": "Sadness"}],
        moods=[("lonely", 0.5), ("sad", 0.3), ("gloomy", 0.1)],
        said=SAID,
        semantic="the fingerprint",
    )


def test_an_episode_keeps_what_was_worked_out_about_the_picture_and_what_was_said(tmp_path):
    Remember(tmp_path).run(described("A woman waits in the rain."))
    assert json.loads((tmp_path / f"{PICTURE_ID}.json").read_text()) == {
        "description": "A woman waits in the rain.",
        "characters": [{"caption": "a woman in a red coat", "feeling": "sad"}],
        "moods": [{"mood": "lonely", "score": 0.5}, {"mood": "sad", "score": 0.3}, {"mood": "gloomy", "score": 0.1}],
        "reply": SAID,
        "semantic": "the fingerprint",
    }


def test_describing_the_same_picture_again_replaces_its_episode(tmp_path):
    Remember(tmp_path).run(described("A woman waits in the rain."))
    Remember(tmp_path).run(described("A woman waits at a bus stop."))
    assert [f.name for f in tmp_path.iterdir()] == [f"{PICTURE_ID}.json"]  # no half-written copies left
    assert json.loads((tmp_path / f"{PICTURE_ID}.json").read_text())["description"] == "A woman waits at a bus stop."


def test_an_episode_that_cant_be_saved_is_logged_and_the_reply_goes_on(tmp_path, caplog):
    blocked = tmp_path / "episodes"
    blocked.write_text("a file where the folder should be")
    with caplog.at_level(logging.ERROR):
        Remember(blocked).run(described("A woman waits in the rain."))  # doesn't raise
    assert "episode" in caplog.text


def test_an_episode_keeps_each_characters_face_vector_its_name_if_known_and_semantic_memorys_fingerprint(tmp_path):
    workspace = described("A woman waits in the rain.")
    workspace.post(
        characters=[
            {"character": "a woman in a red coat", "emotion": "Sadness", "vector": [0.6, 0.8], "name": "Anna"},
            {"character": "a man with a beard", "emotion": "Anger", "vector": [1.0, 0.0]},
            {"character": "a girl crying", "emotion": "Sadness"},  # her vector couldn't be made
        ],
        semantic="the fingerprint",
    )
    Remember(tmp_path).run(workspace)
    episode = json.loads((tmp_path / f"{PICTURE_ID}.json").read_text())
    assert episode["characters"] == [
        {"caption": "a woman in a red coat", "feeling": "sad", "vector": [0.6, 0.8], "name": "Anna"},
        {"caption": "a man with a beard", "feeling": "angry", "vector": [1.0, 0.0]},
        {"caption": "a girl crying", "feeling": "sad"},
    ]
    assert episode["semantic"] == "the fingerprint"
