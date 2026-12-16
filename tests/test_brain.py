import json

import pytest
import torch
from PIL import Image

from brain.affect.mood import MOODS
from brain.brain import Brain, build_faculties
from brain.networks.qwen import SharedQwen


class FakeFlorence:
    def describe(self, image):
        return "The image shows a man with a beard. He is smiling."

    def caption(self, image):
        return "A man with a beard."

    def find_faces(self, image):
        return []


class FakeYuNet:
    def __init__(self, boxes):
        self.boxes = boxes

    def find_faces(self, image):
        return self.boxes


class FakeEmotions:
    def recognize(self, face):
        return {"emotion": "Happiness", "valence": 0.6, "arousal": 0.3}


class FakeClip:
    """Every picture feels mostly playful."""

    def text_vectors(self, texts):
        return torch.tensor([[float(any(s in t for s in synonyms)) for synonyms in MOODS.values()] for t in texts])

    def image_vector(self, image):
        return torch.tensor([float(mood == "playful") for mood in MOODS])

    def probabilities(self, image_vec, label_vecs):
        return (10 * label_vecs @ image_vec).softmax(dim=0)


class FakeQwen:
    """Says the same things about every picture, a few characters at a time."""

    def stream(self, messages, temperature, max_tokens, schema=None):
        reply = json.dumps({
            "saw": "I saw a man.", "they_look": "He looks happy.", "i_feel": "I feel playful.",
            "story_offer": "Shall I write a story?",
        })
        yield from (reply[i:i + 9] for i in range(0, len(reply), 9))


def brain_with(faces, episodes, qwen=None):
    """
    A Brain with fake networks; `faces` are the face boxes YuNet finds, and
    `episodes` the folder it remembers pictures in.
    """
    brain = Brain.__new__(Brain)
    brain.clip, brain.qwen = FakeClip(), qwen or SharedQwen(FakeQwen())
    brain.faculties = build_faculties(FakeFlorence(), brain.clip, FakeYuNet(faces), FakeEmotions(), episodes)
    brain.mouth = brain.voicebox = None
    return brain


def kinds(events):
    """What each event is, in order, with the pieces of one sentence counted once."""
    names = [f"status for {e['for']}" if "status" in e else next(iter(e)) for e in events]
    return [n for i, n in enumerate(names) if i == 0 or n != names[i - 1]]


def test_the_brain_perceives_and_feels_then_says_it_all(tmp_path):
    events = list(brain_with(faces=[[100, 100, 300, 400]], episodes=tmp_path).perceive(image=Image.new("RGB", (500, 500)), looking_at="a picture"))
    assert kinds(events) == [
        "caption",
        "status for feelings", "characters",
        "saw", "feelings",
        "status for i_feel", "i_feel", "moods",
        "status for story_intention", "story_intention", "genres",
    ]
    assert events[0] == {
        "caption": "A man with a beard.",
        "description": "The image shows a man with a beard. He is smiling.",
    }
    characters = next(e["characters"] for e in events if "characters" in e)
    assert characters == [{
        "box": [100, 100, 300, 400], "character": "a man with a beard",
        "emotion": "Happiness", "valence": 0.6, "arousal": 0.3,
    }]
    assert next(e["moods"] for e in events if "moods" in e)[0]["mood"] == "playful"
    assert {"saw": "I saw a man."} in events and {"feelings": "He looks happy."} in events


PICTURE_ID = "9f86d081884c7d659a2feaa0c55ad015a3bf4f1b2b0b822cd15d6c15b0f00a08"


def test_each_picture_described_leaves_its_episode_under_its_id_by_the_time_the_reply_ends(tmp_path):
    brain = brain_with(faces=[[100, 100, 300, 400]], episodes=tmp_path)
    events = list(brain.perceive(image=Image.new("RGB", (500, 500)), looking_at="a picture", picture_id=PICTURE_ID))
    episode = json.loads((tmp_path / f"{PICTURE_ID}.json").read_text())
    assert episode == {
        "description": "The image shows a man with a beard. He is smiling.",
        "characters": [{"caption": "a man with a beard", "feeling": "happy"}],
        "moods": next(e["moods"] for e in events if "moods" in e),  # the top moods, as the page got them
    }
    assert episode["moods"][0]["mood"] == "playful" and len(episode["moods"]) == 3


class CrashingQwen:
    """Breaks off partway through what the brain says, the last thing before it remembers."""

    def in_passing(self, wait):
        return self

    def stream(self, messages, temperature, max_tokens, schema=None):
        yield '{"saw": "I saw a man."'
        raise RuntimeError("Qwen crashed")


def test_a_reply_that_fails_partway_leaves_no_episode(tmp_path):
    brain = brain_with(faces=[], episodes=tmp_path, qwen=CrashingQwen())
    events = brain.perceive(image=Image.new("RGB", (500, 500)), looking_at="a picture", picture_id=PICTURE_ID)
    assert "caption" in next(events)  # it had started
    with pytest.raises(RuntimeError, match="Qwen crashed"):
        list(events)
    assert list(tmp_path.iterdir()) == []


class FakeVoice:
    def sounds(self, text):
        yield f"the sound of {text!r}", 22050


class FakeMouth:
    def __init__(self):
        self.said, self.hushed = [], 0

    def say(self, sounds):
        self.said.append(sounds)

    def talking(self):
        return len(self.said) > self.hushed

    def hush(self):
        self.hushed += 1


def test_with_a_mouth_the_brain_says_things_out_loud_in_its_voice_and_can_be_hushed(tmp_path):
    brain = brain_with(faces=[], episodes=tmp_path)
    brain.mouth, brain.voicebox = FakeMouth(), FakeVoice()
    assert brain.say_aloud("I saw a man.") is True
    (sounds,) = brain.mouth.said
    assert list(sounds) == [("the sound of 'I saw a man.'", 22050)]
    assert brain.talking() is True
    brain.hush()
    assert brain.mouth.hushed == 1 and brain.talking() is False


def test_without_a_mouth_the_brain_says_nothing_out_loud(tmp_path):
    brain = brain_with(faces=[], episodes=tmp_path)
    assert brain.say_aloud("I saw a man.") is False and brain.talking() is False
    brain.hush()  # nothing to stop
