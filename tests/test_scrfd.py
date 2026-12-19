import threading

import numpy as np
from PIL import Image

from brain.networks.scrfd import Scrfd

SIZE = 640  # the model's input, square
STRIDES = (8, 16, 32)


class FakeSession:
    """
    SCRFD's model: for each stride, a score, 4 distances to the box's sides and
    5 points, at 2 anchors per place, all in strides from the place. `faces`
    are (stride, row, column, anchor, score, distances, points).
    """

    def __init__(self, faces):
        self.faces, self.given = faces, []

    def run(self, outputs, feeds):
        (self.given,) = feeds.values()
        counts = [(SIZE // s) ** 2 * 2 for s in STRIDES]
        scores = [np.zeros((n, 1), np.float32) for n in counts]
        boxes = [np.zeros((n, 4), np.float32) for n in counts]
        points = [np.zeros((n, 10), np.float32) for n in counts]
        for stride, row, column, anchor, score, distances, face_points in self.faces:
            k, i = STRIDES.index(stride), (row * (SIZE // stride) + column) * 2 + anchor
            scores[k][i], boxes[k][i], points[k][i] = score, distances, np.ravel(face_points)
        return scores + boxes + points


def scrfd_finding(faces):
    scrfd = Scrfd.__new__(Scrfd)
    scrfd.session, scrfd.input, scrfd.lock = FakeSession(faces), "input.1", threading.Lock()
    return scrfd


POINTS = [[-1, -1], [1, -1], [0, 0], [-1, 1], [1, 1]]


def test_a_face_comes_with_its_box_and_5_points_on_the_photo():
    # The 320x160 photo is scaled up to 640x320 to fit the model's input: twice its size.
    scrfd = scrfd_finding([(8, 10, 20, 0, 0.9, [2, 3, 4, 5], POINTS)])  # around (160, 80) in the input
    (face,) = scrfd.find_faces_with_points(Image.new("RGB", (320, 160), "white"))
    assert np.allclose(face["box"], [72, 28, 96, 60])
    assert np.allclose(face["points"], [[76, 36], [84, 36], [80, 40], [76, 44], [84, 44]])


def test_the_photo_fills_the_top_left_of_the_input_in_rgb_scaled_around_127_5():
    scrfd = scrfd_finding([])
    assert scrfd.find_faces_with_points(Image.new("RGB", (320, 160), (255, 0, 0))) == []
    given = scrfd.session.given
    assert given.shape == (1, 3, SIZE, SIZE) and given.dtype == np.float32
    assert np.allclose(given[0, :, 0, 0], [127.5 / 128, -127.5 / 128, -127.5 / 128])  # red
    assert np.allclose(given[0, :, SIZE - 1, 0], -127.5 / 128)  # black below the photo


def test_unlikely_faces_and_overlapping_finds_of_the_same_face_are_dropped_best_first():
    scrfd = scrfd_finding([
        (8, 10, 20, 0, 0.7, [2, 3, 4, 5], POINTS),
        (8, 10, 20, 1, 0.9, [2, 3, 4, 4], POINTS),  # the same face, found better
        (16, 30, 30, 0, 0.6, [2, 2, 2, 2], POINTS),  # another face
        (32, 5, 5, 0, 0.4, [2, 2, 2, 2], POINTS),  # too unlikely to be a face
    ])
    faces = scrfd.find_faces_with_points(Image.new("RGB", (640, 640)))
    assert [face["box"] for face in faces] == [[144, 56, 192, 112], [448, 448, 512, 512]]
