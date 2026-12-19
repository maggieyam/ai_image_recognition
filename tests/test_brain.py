import json
import logging

import pytest
import torch
from PIL import Image

from brain.ability import Ability
from brain.affect.mood import MOODS
from brain.brain import Brain, build_abilities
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
    brain.episodes = episodes
    brain.abilities = build_abilities(FakeFlorence(), brain.clip, FakeYuNet(faces), FakeEmotions(), episodes)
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
        "reply": episode["reply"],  # checked below
    }
    assert episode["moods"][0]["mood"] == "playful" and len(episode["moods"]) == 3


def test_an_episode_keeps_the_reply_as_it_was_sent_in_order_without_status_lines(tmp_path):
    brain = brain_with(faces=[[100, 100, 300, 400]], episodes=tmp_path)
    events = list(brain.perceive(image=Image.new("RGB", (500, 500)), looking_at="a picture", picture_id=PICTURE_ID))
    episode = json.loads((tmp_path / f"{PICTURE_ID}.json").read_text())
    sent = [e for e in events if "status" not in e and not {"caption", "characters"} & e.keys()]
    assert kinds(episode["reply"]) == ["saw", "feelings", "i_feel", "moods", "story_intention", "genres"]
    assert episode["reply"] == sent  # the genres too, though they're picked at random


class Refuses(Ability):
    """An ability the brain mustn't run: the picture already has a reply."""

    def run(self, workspace):
        raise AssertionError("an ability ran")


class Unusable:
    """Qwen, which the brain mustn't use either."""

    def __getattr__(self, name):
        raise AssertionError(f"used {name}")


def brain_that_cant_describe(episodes):
    """A Brain whose abilities and Qwen all refuse to run."""
    brain = Brain.__new__(Brain)
    brain.clip, brain.qwen = Unusable(), Unusable()
    brain.episodes = episodes
    brain.abilities = [Refuses()]
    brain.mouth = brain.voicebox = None
    return brain


SAVED_EPISODE = {
    "description": "The image shows a man with a beard. He is smiling.",
    "characters": [{"caption": "a man with a beard", "feeling": "happy"}],
    "moods": [{"mood": "playful", "score": 0.5}],
    "reply": [
        {"saw": "I saw a man."}, {"feelings": "He looks happy."}, {"i_feel": "I feel playful."},
        {"moods": [{"mood": "playful", "score": 0.5}]},
        {"story_intention": "Shall I write a story?"}, {"genres": ["comedy", "adventure", "mystery"]},
    ],
}


def test_a_picture_with_an_episode_gets_the_same_reply_without_running_any_ability(tmp_path):
    (tmp_path / f"{PICTURE_ID}.json").write_text(json.dumps(SAVED_EPISODE))
    events = list(brain_that_cant_describe(tmp_path).perceive(
        image=Image.new("RGB", (500, 500)), looking_at="a picture", picture_id=PICTURE_ID))
    assert events == [{"description": SAVED_EPISODE["description"]}, *SAVED_EPISODE["reply"]]


EPISODE_WITHOUT_A_REPLY = json.dumps({
    "description": "An old description.", "characters": [], "moods": [{"mood": "calm", "score": 0.4}],
})


@pytest.mark.parametrize("saved", [None, EPISODE_WITHOUT_A_REPLY, '{"description": "half a fi'])
def test_a_picture_without_an_episode_with_a_reply_is_described_as_before(tmp_path, saved):
    if saved is not None:
        (tmp_path / f"{PICTURE_ID}.json").write_text(saved)
    brain = brain_with(faces=[[100, 100, 300, 400]], episodes=tmp_path)
    events = list(brain.perceive(image=Image.new("RGB", (500, 500)), looking_at="a picture", picture_id=PICTURE_ID))
    assert kinds(events)[:3] == ["caption", "status for feelings", "characters"]
    assert "story_intention" in kinds(events)
    episode = json.loads((tmp_path / f"{PICTURE_ID}.json").read_text())
    assert episode["description"] == "The image shows a man with a beard. He is smiling." and "reply" in episode


def test_an_episode_that_cant_be_read_is_logged(tmp_path, caplog):
    (tmp_path / f"{PICTURE_ID}.json").write_text('{"description": "half a fi')
    with caplog.at_level(logging.ERROR):
        list(brain_with(faces=[], episodes=tmp_path).perceive(
            image=Image.new("RGB", (500, 500)), looking_at="a picture", picture_id=PICTURE_ID))
    assert "episode" in caplog.text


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


class FacesByColour:
    """Finds as many main characters as a photo's red value, each with its own 5 points."""

    def find_faces_with_points(self, photo):
        count = photo.getpixel((0, 0))[0]
        return [{"box": [100 * n, 100, 100 * n + 90, 400], "points": [[100 * n + 1, 101]] * 5} for n in range(count)]


class FindsNothing:
    def find_faces_with_points(self, photo):
        return []


class FakeAuraFace:
    """A face's vector: the photo's green value, and where the face is."""

    def vector(self, photo, points):
        return [photo.getpixel((0, 0))[1] / 100, points[0][0] / 1000]


def brain_that_remembers(semantic):
    brain = Brain.__new__(Brain)
    brain.yunet, brain.scrfd, brain.auraface = FacesByColour(), FindsNothing(), FakeAuraFace()
    brain.semantic = semantic
    return brain


def photo(faces, shade=0):
    return Image.new("RGB", (500, 500), (faces, shade, 0))


def test_only_photos_with_exactly_one_face_are_taught_and_each_photo_says_why_not(tmp_path):
    memory = tmp_path / "semantic.json"
    photos = [photo(1, 10), photo(0), photo(1, 20), photo(2), None, photo(1, 30)]  # None: a file the eye can't read
    results = brain_that_remembers(memory).remember_person("Anna", photos)
    assert results == [
        {"used": True}, {"used": False, "why": "No face found"}, {"used": True},
        {"used": False, "why": "More than one face"}, {"used": False, "why": "No face found"}, {"used": True},
    ]
    assert json.loads(memory.read_text()) == {
        "people": [{"name": "Anna", "vectors": [[0.1, 0.001], [0.2, 0.001], [0.3, 0.001]]}]}


def test_with_no_photo_it_can_use_nothing_is_remembered(tmp_path):
    memory = tmp_path / "semantic.json"
    results = brain_that_remembers(memory).remember_person("Ben", [photo(0), photo(3)])
    assert [r["used"] for r in results] == [False, False]
    assert not memory.exists()


def test_teaching_the_same_person_again_adds_to_them(tmp_path):
    memory = tmp_path / "semantic.json"
    brain = brain_that_remembers(memory)
    brain.remember_person("Anna", [photo(1, 10), photo(1, 20), photo(1, 30)])
    brain.remember_person("anna", [photo(1, 40)])
    (anna,) = json.loads(memory.read_text())["people"]
    assert anna["name"] == "Anna" and len(anna["vectors"]) == 4
