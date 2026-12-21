"""
Reading faces: who the main characters in a photo are and how each one looks
like they feel. Putting that into words is language/speech.py.

1. YuNet, and SCRFD for close-ups: find the main characters by their faces,
   each with its 5 points; Florence-2 says who each one is.
2. The face-emotion model: read each character's face.
3. AuraFace: each face's vector, and the name of the person in semantic memory
   (memory/semantic.py) it matches, if any.

face_vectors finds the same main characters, and gives the AuraFace vector of
each one's face: the faces the app is taught.

Why a face model reads the emotion: guessing feelings from Florence-2's
description alone, Qwen 1.5B got 7 of 40 OASIS face photos right; worded from
the face model's results, 23 of 40 (as many as the face model).

Every photo is searched for faces; nothing first checks whether there's a
person (Qwen 1.5B couldn't reliably tell from the description; experiments on
issue #5). A face found on an animal or a statue is read like a person's: the
emotion is a guess at how a face looks, which fits them too. Objects rarely
get one: 1 of 62 OASIS object photos (a concrete wall).
"""
import logging

from brain.ability import Ability
from brain.language.sentences import lower_first
from brain.memory.semantic import names_for

# Faces shorter than this share of the photo's height are background people
# (a crowd behind the main character). Provisional: to be set from real photos.
MIN_FACE_HEIGHT = 0.1
# At most this many main characters (the biggest faces): each one costs a
# Florence-2 caption, a face-model pass and an AuraFace vector before any
# feelings are said.
MAX_PEOPLE = 4
# The face model's emotion labels as feelings.
FEELING_WORDS = {
    "Anger": "angry", "Contempt": "contemptuous", "Disgust": "disgusted", "Fear": "afraid",
    "Happiness": "happy", "Neutral": "neutral", "Sadness": "sad", "Surprise": "surprised",
}


class ReadFaces(Ability):
    """
    The main characters in the photo, left to right, [] if no face is found:
    [{"character": "a woman in a white dress", "box": [x1, y1, x2, y2],
      "emotion": "Sadness", "valence": -0.7, "arousal": 0.4,
      "vector": [512 numbers], "name": "Anna"}, ...]. "name" is there only for
    someone semantic memory knows. The page gets them without their vectors.
    """

    needs = ("image",)
    gives = ("characters",)

    def __init__(self, yunet, scrfd, florence, face_emotion, auraface, semantic):
        """
        yunet finds the faces, scrfd the close-ups it misses, florence says who
        each belongs to, face_emotion reads each face, one at a time, and
        auraface makes its vector, to find its name in the semantic memory file
        `semantic`.
        """
        self.yunet, self.scrfd, self.florence = yunet, scrfd, florence
        self.face_emotion, self.auraface, self.semantic = face_emotion, auraface, semantic

    def run(self, workspace):
        yield {"status": "Looking at their faces…", "for": "feelings"}
        image = workspace["image"]
        # Feelings are optional: if a face can't be read, that character is left out,
        # and the rest of what the brain says still follows.
        try:
            found = self.find_characters(image)
        except Exception:
            logging.exception("finding the characters failed")
            found = []
        characters = []
        for c in found:
            points = c.pop("points")
            try:
                c.update(self.face_emotion.recognize(c.pop("face")))
            except Exception:
                logging.exception("reading a face failed")
                continue
            # A face with no vector is no one known: it keeps its caption.
            try:
                c["vector"] = [float(x) for x in self.auraface.vector(image, points)]
            except Exception:
                logging.exception("making a face's vector failed")
            characters.append(c)
        self._name(characters)
        workspace.post(characters=characters)
        yield {"characters": [{k: v for k, v in c.items() if k != "vector"} for c in characters]}

    def _name(self, characters):
        """Give each character whose vector matches someone in semantic memory their name."""
        with_vectors = [c for c in characters if "vector" in c]
        try:
            names = names_for(self.semantic, [c["vector"] for c in with_vectors])
        except Exception:
            logging.exception("reading semantic memory failed")
            return
        for c, name in zip(with_vectors, names):
            if name is not None:
                c["name"] = name

    def find_characters(self, image):
        """
        The main characters in a PIL image, found by their faces, as
        [{"character": "a woman in a white dress", "box": [x1, y1, x2, y2],
          "points": [[x, y], ...], "face": <the face, cropped>}, ...], left to
        right: main_faces finds them, and Florence-2 says who each one is.
        """
        characters = main_faces(image, self.yunet, self.scrfd)
        for c in characters:
            c.update(character=self._who(image, c["box"]), face=image.crop(c["box"]))
        return characters

    def _who(self, image, box):
        """
        Who a face belongs to ("a woman in a black jacket"): Florence-2's caption
        of the face and what's just below it (hair, shoulders, clothes). The
        crop is kept narrow: a wider one took in the person next to them, and
        both got "a man and a woman standing next to each other".
        """
        x1, y1, x2, y2 = box
        w, h = x2 - x1, y2 - y1
        around = image.crop(
            (max(0, x1 - w // 4), max(0, y1 - h // 2), min(image.width, x2 + w // 4), min(image.height, y2 + 2 * h))
        )
        return lower_first(self.florence.caption(around).rstrip("."))


def feeling(emotion):
    """The face model's emotion label as a feeling: "Sadness" -> "sad"."""
    return FEELING_WORDS.get(emotion, emotion.lower())


def main_characters(faces, image_height):
    """
    The faces big enough to be main characters, at most MAX_PEOPLE (the
    biggest), left to right. Each face has a "box" [x1, y1, x2, y2].
    """
    big = [f for f in faces if _height(f) >= MIN_FACE_HEIGHT * image_height]
    biggest = sorted(big, key=_height, reverse=True)[:MAX_PEOPLE]
    return sorted(biggest, key=lambda f: f["box"][0])


def main_faces(image, yunet, scrfd):
    """
    The main characters' faces in a PIL image, left to right, [] if there's
    none: [{"box": [x1, y1, x2, y2], "points": [[x, y], ...]}, ...], with the
    5 points to line each up by. YuNet finds the faces, and when it misses a
    close-up filling the frame, SCRFD looks on the image with a border, which
    it needs to find a face that fills the frame (issue #54).
    """
    # Imported here, not at the top: auraface.py needs OpenCV and ONNX Runtime,
    # and the page's tests import this module (through remember.py) without them.
    from brain.networks.auraface import with_border

    faces = _clean_faces(yunet.find_faces_with_points(image), image.size)
    characters = main_characters(faces, image.height)
    # YuNet misses close-ups filling the frame, sometimes finding just a small
    # face in the background. Several small faces are a crowd, though, so
    # SCRFD only looks when YuNet found at most one.
    if not characters and len(faces) <= 1:
        bordered = with_border(image)
        border = (bordered.width - image.width) // 2
        faces = [
            {"box": [v - border for v in f["box"]], "points": [[x - border, y - border] for x, y in f["points"]]}
            for f in scrfd.find_faces_with_points(bordered)
        ]
        characters = main_characters(_clean_faces(faces, image.size), image.height)
    return characters


def face_vectors(image, yunet, scrfd, auraface):
    """The AuraFace vector of each main character's face in a PIL image (main_faces), left to right."""
    return [auraface.vector(image, c["points"]) for c in main_faces(image, yunet, scrfd)]


def _clean_faces(faces, size):
    """The faces whose boxes _clean_boxes keeps, each with its box cleaned, and its points."""
    kept = []
    for face in faces:
        box = _clean_boxes([face["box"]], size)
        if box:
            kept.append({**face, "box": box[0]})
    return kept


def _height(face):
    return face["box"][3] - face["box"][1]


def _clean_boxes(boxes, size):
    """
    Face boxes [x1, y1, x2, y2] in whole pixels, kept inside the picture;
    empty ones are dropped, as an empty crop breaks the face model.
    """
    width, height = size
    clamped = [
        [max(0, round(x1)), max(0, round(y1)), min(width, round(x2)), min(height, round(y2))]
        for x1, y1, x2, y2 in boxes
    ]
    return [b for b in clamped if b[2] > b[0] and b[3] > b[1]]
