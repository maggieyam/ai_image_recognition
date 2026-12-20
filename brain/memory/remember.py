"""
Remember: each picture's episode, what the brain worked out about it, kept
under the picture's id in a JSON file of its own:

    {"description": "...",
     "characters": [{"caption": "...", "feeling": "...", "vector": [512 numbers], "name": "Anna"}],
     "moods": [{"mood": "...", "score": 0.42}],
     "reply": [{"saw": "I saw ..."}, {"feelings": "..."}, ..., {"genres": [...]}],
     "semantic": "<semantic memory's fingerprint>"}

Each character's "vector" is their face's (none if it couldn't be made), and
"name" is there only for someone semantic memory knew. "reply" is what the
brain said about the picture (Speak's "said"), so it can be sent again: a
picture whose episode has one, made while semantic memory was as it is now
("semantic", memory/semantic.py's fingerprint; null if it couldn't be read),
is recalled instead of being described again. Describing a picture with no
such episode replaces it.
Remember runs last, so a picture whose reply fails partway leaves none.
Episodes stay on disk until deleted by hand.
"""
import json
import logging
import os
import tempfile
from pathlib import Path

from brain.ability import Ability
from brain.perception.faces import feeling

# Where the app keeps its episodes: in memory/ at the repo root, which is never committed.
EPISODES = Path(__file__).resolve().parents[2] / "memory" / "episodes"


def recall(folder, picture_id):
    """
    The episode kept in `folder` under `picture_id`, or None if there's none.
    One that can't be read is logged, and is None too: the picture is then
    described again, and its episode replaced.
    """
    try:
        return json.loads((Path(folder) / f"{picture_id}.json").read_text())
    except FileNotFoundError:
        return None
    except Exception:
        logging.exception("reading the episode failed")
        return None


class Remember(Ability):
    """Saves the picture's episode; gives nothing to the workspace or the page."""

    needs = ("picture_id", "description", "characters", "moods", "said", "semantic")

    def __init__(self, folder):
        """folder: where episodes are kept, one file per picture id."""
        self.folder = Path(folder)

    def run(self, workspace):
        episode = {
            "description": workspace["description"],
            "characters": [_character(c) for c in workspace["characters"]],
            "moods": [{"mood": m, "score": p} for m, p in workspace["moods"]],
            "reply": workspace["said"],
            "semantic": workspace["semantic"],
        }
        # The user can't see or fix memory, so a failed save leaves the reply as it is.
        try:
            self._save(workspace["picture_id"], episode)
        except Exception:
            logging.exception("saving the episode failed")

    def _save(self, picture_id, episode):
        """
        Write the episode to its own temporary file, then rename it over
        <picture_id>.json: a crash, or the same picture saved twice at once,
        never leaves half a file.
        """
        self.folder.mkdir(parents=True, exist_ok=True)
        fd, temporary = tempfile.mkstemp(dir=self.folder, suffix=".tmp")
        try:
            with os.fdopen(fd, "w") as file:
                json.dump(episode, file)
            os.replace(temporary, self.folder / f"{picture_id}.json")
        except BaseException:
            os.unlink(temporary)
            raise


def _character(character):
    """A character as their episode keeps them: caption, feeling, and their face's vector and name if they have them."""
    kept = {"caption": character["character"], "feeling": feeling(character["emotion"])}
    kept.update({key: character[key] for key in ("vector", "name") if key in character})
    return kept
