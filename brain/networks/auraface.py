"""
AuraFace (fal/AuraFace-v1, Apache-2.0, 261 MB): a face's vector, 512 numbers
of length 1. Two vectors of the same person are alike (issue #54 measured how
alike). It takes the face lined up by its 5 points (eyes, nose tip, mouth
corners), as AuraFace's own pipeline (insightface) does.

Its files download to models/auraface/ on first use, from the model's repo at a
pinned commit, and are checked: SCRFD (scrfd.py) comes from the same repo.
AuraFace runs on the GPU through ONNX Runtime, as the face-emotion model does.
"""
import hashlib
import os
import tempfile
import urllib.request

import cv2
import numpy as np
import onnxruntime
from PIL import ImageOps

from brain.networks import MODELS_DIR, gpu

AURAFACE_DIR = MODELS_DIR / "auraface"
# Pinned to a commit, so a changed or moved file isn't used.
AURAFACE_URL = "https://huggingface.co/fal/AuraFace-v1/resolve/af6d057c9b0ec4071d4c49c80e3539258798b609/"
RECOGNITION_FILE = "glintr100.onnx"
RECOGNITION_SHA256 = "a7933ea5330113b01c9b60351d8f4c33003f145d8470ac5f0e52ee2effe25c60"
DOWNLOAD_SECONDS = 60  # a stalled download fails instead of hanging startup
CHUNK = 1 << 20  # bytes read at a time: the files are too big to hold whole

FACE_SIZE = 112  # AuraFace's input, in pixels
# Where AuraFace (an ArcFace model) expects the 5 points in its 112 px input,
# as insightface lines faces up: the eye on the image's left, the eye on its
# right, the nose tip, then the mouth corners on the image's left and right.
ARCFACE_POINTS = np.array(
    [[38.2946, 51.6963], [73.5318, 51.5014], [56.0252, 71.7366], [41.5493, 92.3655], [70.7299, 92.2041]]
)
# SCRFD misses a face that fills the whole photo: on 100 LFW close-ups it found
# 5 bare, and all 100 with a black border a quarter of the photo's width on each
# side (issue #54). So it gets close-ups with that border.
CLOSE_UP_BORDER = 0.25


class AuraFace:
    def __init__(self):
        self.session = onnxruntime.InferenceSession(
            str(auraface_file(RECOGNITION_FILE, RECOGNITION_SHA256)), providers=["CPUExecutionProvider"]
        )
        gpu.use_for_onnx(self.session)
        self.input = self.session.get_inputs()[0].name

    def vector(self, image, points):
        """
        The vector, length 1, of the face in a PIL image with these 5 points
        ([x, y] each, in ARCFACE_POINTS' order). The model takes the face lined
        up, in RGB scaled to -1..1, channels first.
        """
        face = line_up(np.asarray(image), points).astype(np.float32)
        out = self.session.run(None, {self.input: ((face - 127.5) / 127.5).transpose(2, 0, 1)[None]})[0][0]
        return out / np.linalg.norm(out)


def similarity_matrix(points, onto):
    """
    The 2x3 matrix of the rotation, single scale and shift that best moves
    points onto `onto`, by least squares (Umeyama's method, as insightface's
    line-up uses through scikit-image).
    """
    mean_from, mean_to = points.mean(axis=0), onto.mean(axis=0)
    centred_from, centred_to = points - mean_from, onto - mean_to
    covariance = centred_to.T @ centred_from / len(points)
    u, s, vt = np.linalg.svd(covariance)
    sign = np.array([1.0, np.sign(np.linalg.det(covariance)) or 1.0])
    rotation = u @ np.diag(sign) @ vt
    scale = (s * sign).sum() / centred_from.var(axis=0).sum()
    shift = mean_to - scale * rotation @ mean_from
    return np.hstack([scale * rotation, shift[:, None]])


def line_up(pixels, points):
    """The face with these 5 points in an image's pixels, lined up as AuraFace expects: FACE_SIZE px square."""
    matrix = similarity_matrix(np.asarray(points, float), ARCFACE_POINTS)
    return cv2.warpAffine(pixels, matrix, (FACE_SIZE, FACE_SIZE), borderValue=0.0)


def with_border(image):
    """A PIL image with a black border CLOSE_UP_BORDER of its width on each side."""
    return ImageOps.expand(image, border=round(image.width * CLOSE_UP_BORDER), fill=(0, 0, 0))


def auraface_file(name, sha256):
    """
    One of AuraFace's model files, downloaded on first use to a temp file of
    this process's own, checked against its SHA-256, then moved in place: an
    interrupted or bad download is never kept, and processes starting together
    don't clash.
    """
    file = AURAFACE_DIR / name
    if file.exists():
        return file
    AURAFACE_DIR.mkdir(parents=True, exist_ok=True)
    fd, temp = tempfile.mkstemp(dir=AURAFACE_DIR, suffix=".part")
    try:
        digest = hashlib.sha256()
        with os.fdopen(fd, "wb") as out, urllib.request.urlopen(AURAFACE_URL + name, timeout=DOWNLOAD_SECONDS) as r:
            for chunk in iter(lambda: r.read(CHUNK), b""):
                digest.update(chunk)
                out.write(chunk)
        if digest.hexdigest() != sha256:
            raise RuntimeError(f"{AURAFACE_URL + name} didn't download correctly; start again to retry")
        os.replace(temp, file)
    finally:
        if os.path.exists(temp):
            os.unlink(temp)
    return file
