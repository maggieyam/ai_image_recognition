"""
SCRFD (10G, with 5 face points), the face finder in AuraFace's own pipeline,
from AuraFace's repo (16.9 MB). It finds the close-ups filling the frame that
YuNet misses, given them with a border (auraface.py's with_border): issue #54
found it recognises more of them than Florence-2's boxes do.

This is our own reader of the model's output, as insightface reads it, on ONNX
Runtime and OpenCV: no new package. The face-matching evaluation
(evals/face_matching.py) checks it finds the same faces and points as
insightface's.

Licence: the repo says Apache-2.0; insightface says its own pretrained models
are for non-commercial research only. It's downloaded, never committed.

It runs on the CPU, as #54 ran it: about 13 ms a face on an M5 Max.
"""
import threading

import cv2
import numpy as np
import onnxruntime

from brain.networks.auraface import auraface_file

DETECTION_FILE = "scrfd_10g_bnkps.onnx"
DETECTION_SHA256 = "5838f7fe053675b1c7a08b633df49e7af5495cee0493c7dcf6697200b85b5b91"
INPUT_SIZE = 640  # square, as AuraFace's model card runs it
FACE_SCORE = 0.5  # SCRFD's confidence needed to count as a face, as in AuraFace's pipeline
# A face found again, overlapping a likelier find by more than this share
# (intersection over union), is the same face, and is dropped.
SAME_FACE = 0.4
STRIDES = (8, 16, 32)  # the model looks for faces on grids this many input pixels apart
ANCHORS = 2  # finds at each grid place


class Scrfd:
    def __init__(self):
        self.session = onnxruntime.InferenceSession(
            str(auraface_file(DETECTION_FILE, DETECTION_SHA256)), providers=["CPUExecutionProvider"]
        )
        self.input = self.session.get_inputs()[0].name
        # One session for every request, as YuNet's detector.
        self.lock = threading.Lock()

    def find_faces_with_points(self, image):
        """
        The faces in a PIL image, likeliest first: [{"box": [x1, y1, x2, y2],
        "points": [[x, y], ...]}, ...], with the 5 points in AuraFace's order
        (auraface.py's ARCFACE_POINTS).
        """
        pixels, scale = _input(image)
        with self.lock:
            outputs = self.session.run(None, {self.input: pixels})
        scores, boxes, points = [], [], []
        for k, stride in enumerate(STRIDES):
            places = INPUT_SIZE // stride
            # Each grid place, in input pixels, once for each of its anchors.
            centres = np.stack(np.mgrid[:places, :places][::-1], axis=-1).reshape(-1, 2) * stride
            centres = np.repeat(centres, ANCHORS, axis=0).astype(np.float32)
            score, distances, offsets = outputs[k][:, 0], outputs[k + 3] * stride, outputs[k + 6] * stride
            found = score >= FACE_SCORE
            scores.append(score[found])
            boxes.append(np.hstack([centres - distances[:, :2], centres + distances[:, 2:]])[found])
            points.append((centres[:, None, :] + offsets.reshape(-1, 5, 2))[found])
        scores, boxes, points = np.concatenate(scores), np.concatenate(boxes) / scale, np.concatenate(points) / scale
        likeliest = np.argsort(-scores, kind="stable")
        kept = _one_find_per_face(boxes[likeliest])
        return [{"box": b.tolist(), "points": p.tolist()} for b, p in zip(boxes[likeliest][kept], points[likeliest][kept])]


def _input(image):
    """
    The model's input for a PIL image, and how much the image was scaled: the
    image scaled to fit INPUT_SIZE, in the top-left corner, black around it;
    RGB, scaled around 127.5, channels first.
    """
    width, height = image.size
    ratio = height / width  # worked out as insightface does, so its sizes round the same way
    if ratio > 1:
        size = (int(INPUT_SIZE / ratio), INPUT_SIZE)
    else:
        size = (INPUT_SIZE, int(INPUT_SIZE * ratio))
    canvas = np.zeros((INPUT_SIZE, INPUT_SIZE, 3), np.uint8)
    canvas[: size[1], : size[0]] = cv2.resize(np.asarray(image), size)
    pixels = ((canvas.astype(np.float32) - 127.5) / 128).transpose(2, 0, 1)[None]
    return np.ascontiguousarray(pixels), size[1] / height


def _one_find_per_face(boxes):
    """
    Which of these boxes, likeliest first, to keep: each one that doesn't
    overlap a likelier kept one by more than SAME_FACE. Box sizes count each
    edge pixel, as insightface's do.
    """
    x1, y1, x2, y2 = boxes.T
    areas = (x2 - x1 + 1) * (y2 - y1 + 1)
    kept, left = [], np.arange(len(boxes))
    while len(left):
        best, rest = left[0], left[1:]
        kept.append(best)
        overlap = np.maximum(0, np.minimum(x2[best], x2[rest]) - np.maximum(x1[best], x1[rest]) + 1) * np.maximum(
            0, np.minimum(y2[best], y2[rest]) - np.maximum(y1[best], y1[rest]) + 1
        )
        left = rest[overlap / (areas[best] + areas[rest] - overlap) <= SAME_FACE]
    return kept
