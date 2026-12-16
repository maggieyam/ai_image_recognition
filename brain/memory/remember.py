"""
Remember: each picture's episode, what the brain worked out about it, kept
under the picture's id in a JSON file of its own:

    {"description": "...", "characters": [{"caption": "...", "feeling": "..."}],
     "moods": [{"mood": "...", "score": 0.42}]}

Describing the same picture again replaces its episode. Remember runs last, so
a picture whose reply fails partway leaves none. Episodes stay on disk until
deleted by hand.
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


class Remember(Ability):
    """Saves the picture's episode; gives nothing to the workspace or the page."""

    needs = ("picture_id", "description", "characters", "moods")

    def __init__(self, folder):
        """folder: where episodes are kept, one file per picture id."""
        self.folder = Path(folder)

    def run(self, workspace):
        episode = {
            "description": workspace["description"],
            "characters": [
                {"caption": c["character"], "feeling": feeling(c["emotion"])} for c in workspace["characters"]
            ],
            "moods": [{"mood": m, "score": p} for m, p in workspace["moods"]],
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
