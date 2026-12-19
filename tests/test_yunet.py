import threading

import numpy as np
import pytest
from PIL import Image

from brain.networks import yunet


class FakeResponse:
    def __init__(self, data):
        self.data = data

    def read(self):
        if isinstance(self.data, Exception):
            raise self.data
        return self.data

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


@pytest.mark.parametrize("data", [b"cut off", OSError("connection reset")])
def test_a_bad_yunet_download_is_never_kept(tmp_path, monkeypatch, data):
    monkeypatch.setattr(yunet, "YUNET_FILE", tmp_path / "yunet.onnx")
    monkeypatch.setattr(yunet.urllib.request, "urlopen", lambda url, timeout: FakeResponse(data))
    with pytest.raises((RuntimeError, OSError)):
        yunet._yunet_file()
    assert list(tmp_path.iterdir()) == []  # neither the model nor a leftover temp file


class FakeDetector:
    """OpenCV's YuNet: a row per face of x, y, width, height, then 5 points, then its score."""

    def __init__(self, rows):
        self.rows, self.size = rows, None

    def setInputSize(self, size):
        self.size = size

    def detect(self, image):
        return 1, None if self.rows is None else np.array(self.rows, dtype=np.float32)


def yunet_finding(rows):
    found = yunet.YuNet.__new__(yunet.YuNet)
    found.detector, found.lock = FakeDetector(rows), threading.Lock()
    return found


def test_each_face_comes_with_its_box_and_its_5_points_in_order():
    row = [10, 20, 100, 120, 30, 50, 80, 50, 55, 80, 35, 110, 75, 110, 0.9]
    (face,) = yunet_finding([row]).find_faces_with_points(Image.new("RGB", (200, 160)))
    assert face == {"box": [10, 20, 110, 140], "points": [[30, 50], [80, 50], [55, 80], [35, 110], [75, 110]]}


def test_no_faces_found_is_an_empty_list():
    assert yunet_finding(None).find_faces_with_points(Image.new("RGB", (200, 160))) == []
