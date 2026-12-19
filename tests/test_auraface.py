import io

import numpy as np
import pytest
from PIL import Image, ImageDraw

from brain.networks import auraface
from brain.networks.auraface import ARCFACE_POINTS, FACE_SIZE, AuraFace, line_up, with_border


def test_a_face_is_lined_up_so_its_eye_lands_where_auraface_expects_it():
    # The face is twice AuraFace's size, turned 30 degrees and moved; a dot marks its left eye.
    turn = np.radians(30)
    rotation = np.array([[np.cos(turn), -np.sin(turn)], [np.sin(turn), np.cos(turn)]])
    points = 2 * ARCFACE_POINTS @ rotation.T + [150, 60]
    photo = Image.new("RGB", (400, 400))
    x, y = points[0]
    ImageDraw.Draw(photo).ellipse([x - 3, y - 3, x + 3, y + 3], fill="white")
    face = line_up(np.asarray(photo), points)
    assert face.shape == (FACE_SIZE, FACE_SIZE, 3)
    brightest = np.unravel_index(np.argmax(face[:, :, 0]), face.shape[:2])[::-1]
    assert np.linalg.norm(np.array(brightest) - ARCFACE_POINTS[0]) < 2


class FakeSession:
    """AuraFace's model: records what it's given, and always gives the vector [3, 4]."""

    def __init__(self):
        self.given = []

    def run(self, outputs, feeds):
        self.given.append(feeds["data"])
        return [np.array([[3.0, 4.0]], dtype=np.float32)]


def test_a_vector_is_made_from_the_lined_up_face_in_rgb_scaled_to_minus_1_to_1_and_has_length_1():
    model = AuraFace.__new__(AuraFace)
    model.session, model.input = FakeSession(), "data"
    vector = model.vector(Image.new("RGB", (FACE_SIZE, FACE_SIZE), (255, 0, 0)), ARCFACE_POINTS)
    assert np.allclose(vector, [0.6, 0.8])
    (given,) = model.session.given
    assert given.shape == (1, 3, FACE_SIZE, FACE_SIZE) and given.dtype == np.float32
    assert np.allclose(given[0, 0], 1) and np.allclose(given[0, 1:], -1)  # red, then green and blue


def test_the_border_is_black_and_a_quarter_of_the_photos_width_on_each_side():
    bordered = with_border(Image.new("RGB", (400, 300), "white"))
    assert bordered.size == (600, 500)
    assert bordered.getpixel((0, 0)) == (0, 0, 0) and bordered.getpixel((100, 100)) == (255, 255, 255)


class FakeDownload(io.BytesIO):
    def __init__(self, data, fails):
        super().__init__(data)
        self.fails = fails

    def read(self, size=-1):
        if self.fails:
            raise OSError("connection reset")
        return super().read(size)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


@pytest.mark.parametrize("fails", [False, True])  # cut off, so it doesn't match its hash; or a broken connection
def test_a_bad_auraface_download_is_never_kept(tmp_path, monkeypatch, fails):
    monkeypatch.setattr(auraface, "AURAFACE_DIR", tmp_path)
    monkeypatch.setattr(auraface.urllib.request, "urlopen", lambda url, timeout: FakeDownload(b"cut off", fails))
    with pytest.raises((RuntimeError, OSError)):
        auraface.auraface_file("glintr100.onnx", "0" * 64)
    assert list(tmp_path.iterdir()) == []  # neither the model nor a leftover temp file


def test_a_good_auraface_download_is_kept(tmp_path, monkeypatch):
    import hashlib

    monkeypatch.setattr(auraface, "AURAFACE_DIR", tmp_path)
    monkeypatch.setattr(auraface.urllib.request, "urlopen", lambda url, timeout: FakeDownload(b"weights", False))
    file = auraface.auraface_file("glintr100.onnx", hashlib.sha256(b"weights").hexdigest())
    assert file == tmp_path / "glintr100.onnx" and file.read_bytes() == b"weights"
    assert list(tmp_path.iterdir()) == [file]
