"""
The brain itself: it loads the networks, lists the abilities, and is all the
web server talks to. What comes in through the senses (senses/) goes on a
workspace, and each ability in turn adds what it makes of it.

To give the brain a new ability, write an Ability (ability.py) and list it in
build_abilities; the other abilities stay as they are. One that needs a new
sense is skipped whenever that sense took in nothing.

What the brain says goes to whoever is listening as words. Given a mouth
(effectors/mouth.py), it can also say them out loud when asked to.

It can also be taught a person, by name and photos of their face, which it
keeps in semantic memory (memory/semantic.py). That isn't an ability: no
picture is perceived, and no episode is kept. A main character whose face
matches someone it was taught is then called by their name.
"""
import logging

from brain.affect.mood import MOODS, Mood
from brain.ability import check_wiring, run
from brain.imagination.story import GENRES, MAX_IDEAS, StoryWriter
from brain.language.speech import Speak
from brain.memory.remember import EPISODES, Remember, recall
from brain.memory.semantic import SEMANTIC, add_face_vectors, fingerprint
from brain.networks import voices
from brain.networks.auraface import AuraFace
from brain.networks.clip import Clip
from brain.networks.face_emotion import FaceEmotion
from brain.networks.florence import Florence
from brain.networks.qwen import Busy, Qwen, SharedQwen
from brain.networks.scrfd import Scrfd
from brain.networks.yunet import YuNet
from brain.perception.faces import ReadFaces, face_vectors
from brain.perception.sight import Sight
from brain.workspace import Workspace

# What the web server needs besides the Brain: Busy, and what it checks requests against.
__all__ = ["Brain", "Busy", "GENRES", "MAX_IDEAS", "MOODS"]

# What a stimulus is made of: what the eyes took in, what they were looking at
# ("a picture the user showed you"), which only whoever passes it in can know,
# and the picture's id, which its episode is remembered under.
STIMULUS = ("image", "looking_at", "picture_id")
# What the brain adds to the workspace itself: this stimulus's turn at Qwen,
# and semantic memory's fingerprint, which its episode is remembered with.
FROM_THE_BRAIN = ("voice", "semantic")
STORY_WAIT = 30  # seconds a story waits for Qwen before Busy
# Seconds what the brain says about a stimulus waits for Qwen (busy writing a
# story) before it's said in plain sentences instead; perceiving never fails
# on it.
SPEECH_WAIT = 5
# Why a photo of a person being taught isn't used.
NO_FACE, MORE_THAN_ONE_FACE = "No face found", "More than one face"


def build_abilities(florence, clip, yunet, scrfd, auraface, face_emotion, semantic, episodes):
    """
    What the brain makes of a stimulus, in order: it perceives and feels,
    naming the people it knows from the `semantic` memory file, then speaks,
    then remembers it in the `episodes` folder.
    """
    abilities = [
        Sight(florence),
        Mood(clip),
        ReadFaces(yunet, scrfd, florence, face_emotion, auraface, semantic),
        Speak(),
        Remember(episodes),
    ]
    check_wiring(abilities, STIMULUS + FROM_THE_BRAIN)
    return abilities


class Brain:
    def __init__(self, mouth=None, voice=None, language_model=None):
        """
        mouth: what the brain speaks out loud through (effectors/mouth.py),
        if this machine has one. voice: which of networks/voices.py it
        speaks in, by name; None for the usual one. language_model: which of
        networks/qwen.py's MODELS puts things into words, by name; None for
        the usual one.
        """
        # Florence-2 and CLIP can be called from several threads at once: they
        # take turns on the GPU themselves (networks/gpu.py). Qwen can't, so
        # everything that uses it takes turns (SharedQwen).
        florence, clip, qwen = Florence(), Clip(), Qwen(language_model)
        self.clip = clip
        self.qwen = SharedQwen(qwen)
        self.writer = StoryWriter(qwen)
        self.episodes = EPISODES
        self.yunet, self.scrfd, self.auraface = YuNet(), Scrfd(), AuraFace()
        self.semantic = SEMANTIC
        self.abilities = build_abilities(
            florence, clip, self.yunet, self.scrfd, self.auraface, FaceEmotion(), self.semantic, self.episodes
        )
        # A brain with no mouth has no use for a voice, so none is loaded.
        # (The voice box makes sound; the workspace's "voice" is a turn at Qwen.)
        self.mouth = mouth
        self.voicebox = voices.load(voice) if mouth else None
        print(f"Brain ready (device: {florence.device})")

    def perceive(self, **stimulus):
        """
        What the brain makes of what the senses took in (image=<PIL image>,
        looking_at="a picture the user showed you", picture_id=<its SHA-256>),
        as the events its abilities yield (ability.py), each as soon as it's
        ready. Without a picture_id, nothing is remembered.

        A picture whose episode has a reply, made while semantic memory was as
        it is now, isn't perceived again: its description (story ideas start
        from it) and its reply are sent at once, and no ability runs. Once
        someone is taught, a picture of them is described again, naming them.
        """
        try:
            known = fingerprint(self.semantic)
        except Exception:
            logging.exception("reading semantic memory failed")
            known = None  # so no saved reply is reused
        episode = recall(self.episodes, stimulus["picture_id"]) if "picture_id" in stimulus else None
        if episode and "reply" in episode and known is not None and episode.get("semantic") == known:
            yield {"description": episode["description"]}
            yield from episode["reply"]
            return
        workspace = Workspace(voice=self.qwen.in_passing(SPEECH_WAIT), semantic=known, **stimulus)
        yield from run(self.abilities, workspace)

    def say_aloud(self, text):
        """
        Say `text` out loud, after whatever is still being said, without
        waiting for it to be heard. False if the brain has no mouth.
        """
        if not self.mouth:
            return False
        # Each sentence's sound is made when the mouth gets to it.
        self.mouth.say(self.voicebox.sounds(text))
        return True

    def talking(self):
        """Whether the brain is saying something out loud, or about to."""
        return bool(self.mouth) and self.mouth.talking()

    def hush(self):
        """Stop talking, mid-word, and drop what was still to be said."""
        if self.mouth:
            self.mouth.hush()

    def plan_stories(self, image, description, mood, count, genre=None):
        """
        Story ideas for a picture, checked against it with CLIP: StoryWriter.plan's
        result, or None. Raises Busy if Qwen stays taken.
        """
        image_vec = self.clip.image_vector(image)  # once, for every grounding check
        with self.qwen.hold(STORY_WAIT):
            return self.writer.plan(
                description,
                mood,
                count,
                match=lambda texts: self.clip.match(image_vec, texts),
                genre=genre,
            )

    def write_story(self, description, mood, idea):
        """The story seed for one planned idea, or None. Raises Busy if Qwen stays taken."""
        with self.qwen.hold(STORY_WAIT):
            return self.writer.write(description, mood, idea)

    def remember_person(self, name, images):
        """
        Teach the brain a person: the vector of their face in each of `images`
        (PIL images; None for a file the eyes couldn't read) that shows exactly
        one main character, added to whoever is called `name` in semantic
        memory, in one write. Nothing is written if no image can be used. Each
        image's result, in order: {"used": True}, or {"used": False, "why":
        NO_FACE or MORE_THAN_ONE_FACE}.
        """
        results, vectors = [], []
        for image in images:
            found = [] if image is None else face_vectors(image, self.yunet, self.scrfd, self.auraface)
            if len(found) == 1:
                vectors.append(found[0])
                results.append({"used": True})
            else:
                results.append({"used": False, "why": MORE_THAN_ONE_FACE if found else NO_FACE})
        if vectors:
            add_face_vectors(self.semantic, name, vectors)
        return results
