import logging

from PIL import Image

from brain.memory.semantic import add_face_vectors
from brain.perception.faces import MAX_PEOPLE, ReadFaces, _clean_boxes, face_vectors, main_characters
from brain.workspace import Workspace


def face(x, height):
    return {"box": [x, 100, x + 50, 100 + height]}


def test_main_characters_drop_background_faces():
    main, crowd = face(100, 250), face(10, 25)  # 250 and 25 px tall in a 1000 px photo
    assert main_characters([main, crowd], image_height=1000) == [main]


def test_main_characters_keep_the_biggest_faces_left_to_right():
    faces = [face(x, height) for x, height in [(500, 300), (0, 120), (300, 200), (100, 400), (700, 150), (900, 110)]]
    kept = main_characters(faces, image_height=1000)
    assert len(kept) == MAX_PEOPLE
    assert [f["box"][0] for f in kept] == [100, 300, 500, 700]  # the 4 biggest, left to right


def test_face_boxes_are_kept_inside_the_picture_and_never_empty():
    boxes = [[10.4, 20.6, 60.4, 80.6], [-5.0, 90.0, 25.0, 130.0], [150.0, 20.0, 160.0, 30.0]]
    assert _clean_boxes(boxes, (100, 120)) == [[10, 21, 60, 81], [0, 90, 25, 120]]


def found(box, points=None):
    """A face as YuNet and SCRFD find it: its box and its 5 points."""
    x1, y1, x2, y2 = box
    return {"box": box, "points": points or [[x1 + 1, y1 + 1]] * 5}


class FakeFaceFinder:
    """Finds the given faces with their points; records the pictures it looked at."""

    def __init__(self, faces):
        self.faces, self.looked_at = faces, []

    def find_faces_with_points(self, image):
        self.looked_at.append(image)
        return self.faces


class FakeFlorence:
    """Captions every crop the same."""

    def caption(self, image):
        return "A man with a beard."


def characters_in(photo, yunet_faces, scrfd_faces=()):
    yunet, scrfd = FakeFaceFinder(yunet_faces), FakeFaceFinder(list(scrfd_faces))
    return ReadFaces(yunet, scrfd, FakeFlorence(), None, None, None).find_characters(photo), scrfd


def test_each_main_character_is_found_with_their_5_points_and_said_who_they_are_left_to_right():
    right, left = found([300, 100, 400, 250]), found([50, 100, 150, 250])
    got, scrfd = characters_in(Image.new("RGB", (500, 500)), [right, left, found([0, 0, 10, 10])])
    assert [(c["box"], c["points"][0], c["character"]) for c in got] == [
        ([50, 100, 150, 250], [51, 101], "a man with a beard"),
        ([300, 100, 400, 250], [301, 101], "a man with a beard"),
    ]
    assert got[0]["face"].size == (100, 150) and scrfd.looked_at == []


def test_scrfd_finds_a_close_up_yunet_missed_and_florence_says_who_it_is():
    photo = Image.new("RGB", (400, 300))  # a border of 100 px: a quarter of the width
    close_up = found([110, 110, 490, 390], [[200, 210], [300, 210], [250, 260], [210, 320], [290, 320]])
    (got,), scrfd = characters_in(photo, [found([0, 0, 10, 10])], [close_up])  # only a tiny face in the background
    assert scrfd.looked_at[0].size == (600, 500)
    assert got["box"] == [10, 10, 390, 290] and got["points"][0] == [100, 110]  # moved back onto the photo
    assert got["character"] == "a man with a beard" and got["face"].size == (380, 280)


def test_a_crowd_of_small_faces_doesnt_make_scrfd_look_for_a_close_up():
    crowd = [found([x, 10, x + 10, 20]) for x in range(0, 100, 20)]
    got, scrfd = characters_in(Image.new("RGB", (500, 500)), crowd, [found([100, 100, 400, 450])])
    assert got == [] and scrfd.looked_at == []


class FakeEmotions:
    """Reads the emotion written on each fake face, one face per call."""

    def __init__(self):
        self.faces = []

    def recognize(self, face):
        self.faces.append(face)
        return {"emotion": face, "valence": 0.0, "arousal": 0.0}


class FakeAuraFace:
    """A face's vector is its first point, of length 1; records the pictures it was given."""

    def __init__(self):
        self.images = []

    def vector(self, image, points):
        self.images.append(image)
        return points[0]


MAN = {"character": "a man with a beard", "face": "Anger", "points": [[1.0, 0.0]] * 5}
GIRL = {"character": "a girl crying", "face": "Sadness", "points": [[0.0, 1.0]] * 5}


def read(characters, emotions=None, auraface=None, semantic="no-semantic-memory.db"):
    """What reading these characters' faces posts and tells the page, and the fake models."""
    emotions, auraface = emotions or FakeEmotions(), auraface or FakeAuraFace()
    faces, looked = ReadFaces(None, None, None, emotions, auraface, semantic), []
    faces.find_characters = lambda image: looked.append(image) or [dict(c) for c in characters]
    workspace = Workspace(image="image")
    events = list(faces.run(workspace))
    return workspace["characters"], events, emotions, looked


def test_each_characters_face_is_read_and_posted_with_its_vector_and_without_the_face():
    characters, events, emotions, _ = read([MAN, GIRL])
    assert emotions.faces == ["Anger", "Sadness"]  # one face at a time
    assert [c["emotion"] for c in characters] == ["Anger", "Sadness"]
    assert [c["vector"] for c in characters] == [[1.0, 0.0], [0.0, 1.0]]
    assert all(not {"face", "points", "name"} & c.keys() for c in characters)  # no one is known
    assert events == [
        {"status": "Looking at their faces…", "for": "feelings"},
        {"characters": [{k: v for k, v in c.items() if k != "vector"} for c in characters]},  # the page gets no vectors
    ]


def test_a_known_face_is_named_on_the_workspace_and_for_the_page(tmp_path):
    memory = tmp_path / "semantic.db"
    add_face_vectors(memory, "Anna", [[0.0, 1.0]])
    characters, events, _, _ = read([MAN, GIRL], semantic=memory)
    assert [c.get("name") for c in characters] == [None, "Anna"]
    assert [c.get("name") for c in events[1]["characters"]] == [None, "Anna"]
    assert characters[1]["character"] == "a girl crying"  # the caption is kept too


def test_a_face_whose_vector_cant_be_made_keeps_its_caption_and_no_name(tmp_path, caplog):
    class OneBadFace(FakeAuraFace):
        def vector(self, image, points):
            if points[0] == [0.0, 1.0]:
                raise ValueError("can't line it up")
            return super().vector(image, points)

    memory = tmp_path / "semantic.db"
    add_face_vectors(memory, "Anna", [[0.0, 1.0]])
    with caplog.at_level(logging.ERROR):
        characters, _, _, _ = read([MAN, GIRL], auraface=OneBadFace(), semantic=memory)
    assert [c["character"] for c in characters] == ["a man with a beard", "a girl crying"]
    assert "vector" in characters[0] and not {"vector", "name"} & characters[1].keys()
    assert "vector" in caplog.text


def test_when_semantic_memory_cant_be_read_its_logged_and_no_one_is_named(tmp_path, caplog):
    memory = tmp_path / "semantic.db"
    memory.write_bytes(b"not a database, and long enough to have a header....")
    with caplog.at_level(logging.ERROR):
        characters, _, _, _ = read([MAN, GIRL], semantic=memory)
    assert [c["character"] for c in characters] == ["a man with a beard", "a girl crying"]
    assert all("name" not in c and "vector" in c for c in characters)
    assert "semantic memory" in caplog.text


def test_faces_are_always_looked_for_and_none_found_is_posted_too():
    characters, events, emotions, looked = read([])
    assert looked == ["image"]
    assert characters == [] and events[1] == {"characters": []}
    assert emotions.faces == []


def test_a_face_that_cant_be_read_leaves_out_only_that_character():
    class OneBadFace(FakeEmotions):
        def recognize(self, face):
            if face == "Anger":
                raise ValueError("empty crop")
            return super().recognize(face)

    characters, _, _, _ = read([MAN, GIRL], emotions=OneBadFace())
    assert [c["character"] for c in characters] == ["a girl crying"]


def test_no_characters_when_looking_for_faces_fails():
    class Broken:
        def find_faces_with_points(self, image):
            raise RuntimeError("detector crashed")

    workspace = Workspace(image=Image.new("RGB", (500, 500)))
    events = list(ReadFaces(Broken(), None, None, None, None, None).run(workspace))
    assert workspace["characters"] == [] and events[1] == {"characters": []}


def vectors(photo, yunet_faces, scrfd_faces=()):
    yunet, scrfd, auraface = FakeFaceFinder(yunet_faces), FakeFaceFinder(list(scrfd_faces)), FakeAuraFace()
    return face_vectors(photo, yunet, scrfd, auraface), scrfd, auraface


def test_each_main_characters_vector_comes_from_their_own_5_points_left_to_right():
    photo = Image.new("RGB", (500, 500))
    right, left = found([300, 100, 400, 250]), found([50, 100, 150, 250])
    got, scrfd, auraface = vectors(photo, [right, left, found([0, 0, 10, 10])])  # and a tiny face in the background
    assert got == [[51, 101], [301, 101]]
    assert auraface.images == [photo, photo] and scrfd.looked_at == []


def test_scrfd_looks_for_a_close_up_yunet_missed_on_the_photo_with_a_border():
    photo = Image.new("RGB", (400, 300))  # a border of 100 px: a quarter of the width
    close_up = found([110, 110, 490, 390], [[200, 210], [300, 210], [250, 260], [210, 320], [290, 320]])
    got, scrfd, auraface = vectors(photo, [found([0, 0, 10, 10])], [close_up])
    (bordered,) = scrfd.looked_at
    assert bordered.size == (600, 500)
    assert got == [[100, 110]]  # its points, moved back onto the photo
    assert auraface.images == [photo]


def test_a_crowd_of_small_faces_doesnt_make_scrfd_look():
    crowd = [found([x, 10, x + 10, 20]) for x in range(0, 100, 20)]
    got, scrfd, _ = vectors(Image.new("RGB", (500, 500)), crowd, [found([100, 100, 400, 450])])
    assert got == [] and scrfd.looked_at == []


def test_no_face_found_by_either_has_no_vector():
    got, scrfd, _ = vectors(Image.new("RGB", (500, 500)), [], [])
    assert got == [] and len(scrfd.looked_at) == 1
