"""
How well AuraFace matches the faces the app finds (issue #54), on LFW
(front-on faces) and CPLFW (side views). A model evaluation, not a test: it
reports scores rather than a pass or fail, and needs the models and datasets,
so neither pytest nor CI runs it.

Each image goes through the ways of finding a face and making its AuraFace
vector, each way on the images it gets in the app:

- A: YuNet's box and 5 face points, the face lined up by them; images as they are.
- B: Florence-2's box, the face cropped but not lined up; close-ups, as the app
  only asks Florence-2 when YuNet finds no main character (find_characters in
  brain/perception/faces.py).
- C: AuraFace's own pipeline (insightface), the reference; on both.

Ways A and B use the app's YuNet face score and box clean-up. The app itself
doesn't change: its YuNet code keeps only the box, so Way A reads the points here.

Run it on the Mac, from the repo's folder:

    pip install insightface
    python -m evals.face_matching

It needs, in data/ (git-ignored: never commit them):

- LFW: its pairs list, data/lfw/pairs.txt, and its original images (lfw.tgz,
  not a funneled version, which would flatter Ways A and B) as
  data/lfw/lfw/<name>/<name>_0001.jpg.
- CPLFW: its pairs list, data/cplfw/pairs_CPLFW.txt, and its images in
  data/cplfw/images/.

AuraFace's two model files download to models/auraface/ on first use. The
setup checks run first; if one fails, the run stops, says which, and saves
nothing. Then it prints a results table for each dataset and saves them, with
the model files' hashes, the pairs files and the git commit, in data/evals/.
"""
import hashlib
import platform
import subprocess
import sys
import time
from collections import Counter, namedtuple
from datetime import datetime
from pathlib import Path

import cv2
import numpy as np
from PIL import Image

from brain.networks import MODELS_DIR, gpu
from brain.networks.yunet import YUNET_FILE, YuNet
from brain.perception.faces import _clean_boxes

REPO = Path(__file__).resolve().parents[1]
DATA_DIR = REPO / "data"

AURAFACE_ID = "fal/AuraFace-v1"
AURAFACE_DIR = MODELS_DIR / "auraface"
RECOGNITION_FILE, DETECTION_FILE = "glintr100.onnx", "scrfd_10g_bnkps.onnx"
DETECTION_SIZE = (640, 640)  # as AuraFace's model card runs its pipeline

FOLDS = 10
PAIRS_PER_FOLD = 600  # 300 of the same person and 300 of two people
SIMILARITIES = np.round(np.arange(0.0, 1.0, 0.05), 2)  # the table's rows
# A close-up is the central 60% of each side of the image. LFW's images are
# 250 px with the face about 110 px across in the middle, so this leaves the
# face filling the frame with its chin and forehead still in it.
CLOSE_UP_SHARE = 0.6
# Way C's face finder misses a face that fills the whole frame: on 100 LFW
# close-ups it found 5 bare, and all 100 with a black border a quarter of the
# close-up's width on each side. So Way C gets close-ups with that border.
CLOSE_UP_BORDER = 0.25
FACE_SIZE = 112  # AuraFace's input, in pixels
# Where AuraFace (an ArcFace model) expects the 5 points in its 112 px input,
# as insightface lines faces up: the eye on the image's left, the eye on its
# right, the nose tip, then the mouth corners on the image's left and right.
ARCFACE_POINTS = np.array(
    [[38.2946, 51.6963], [73.5318, 51.5014], [56.0252, 71.7366], [41.5493, 92.3655], [70.7299, 92.2041]]
)
POINT_NAMES = ("left eye", "right eye", "nose tip", "left mouth corner", "right mouth corner")  # on the image

# Setup checks, and their tolerances.
VECTOR_CHECK = "Our line-up and vector code"
POINTS_CHECK = "How Way A reads YuNet's points"
PAIRS_CHECK = "Pairs and scoring"
CHECK_IMAGES = 100  # the first LFW images the two model checks run on
# Our vector and the pipeline's, made from the same 5 points, run the same
# model on the same runtime: only rounding in the line-up separates them, which
# keeps their similarity above 0.9999. A colour swap, other pixel scaling or a
# mirrored line-up moves a face's vector by far more than 0.001.
SAME_VECTOR = 0.999
# The median distance from each of YuNet's points to the pipeline's, as a
# share of the distance between the eyes. Two face finders that agree differ
# by about 0.05 to 0.1 on front-on faces. Swapped eyes are 1 off, and any other
# wrong order at least 0.7: in AuraFace's own point layout (ARCFACE_POINTS), the
# nearest two points, the nose tip and a mouth corner, are 0.72 eye distances apart.
POINT_TOLERANCE = 0.25
ROWS_AT_ONCE = 512  # images whose similarity to every other is worked out at once

Pair = namedtuple("Pair", "first second same fold")  # images named relative to the dataset's images folder
Dataset = namedtuple("Dataset", "name views pairs_file images_dir read_pairs where")
WayRun = namedtuple("WayRun", "column description way close_ups")


class SetupCheckFailed(Exception):
    def __init__(self, check, detail):
        super().__init__(f"{check}: {detail}")


# Datasets and their pairs


def datasets(data_dir=DATA_DIR):
    """LFW and CPLFW, where they go in data_dir, and how to read their pairs lists."""
    lfw, cplfw = data_dir / "lfw", data_dir / "cplfw"
    return [
        Dataset(
            "LFW", "front-on faces", lfw / "pairs.txt", lfw / "lfw", read_lfw_pairs,
            f"LFW (https://vis-www.cs.umass.edu/lfw/): put its pairs list at {_shown(lfw / 'pairs.txt')}, and its "
            f"original images (lfw.tgz, not a funneled version) in {_shown(lfw / 'lfw')}/, as <name>/<name>_0001.jpg",
        ),
        Dataset(
            "CPLFW", "side views", cplfw / "pairs_CPLFW.txt", cplfw / "images", read_cplfw_pairs,
            f"CPLFW (http://www.whdeng.cn/CPLFW/): put its pairs list at {_shown(cplfw / 'pairs_CPLFW.txt')}, "
            f"and its images in {_shown(cplfw / 'images')}/",
        ),
    ]


def missing_datasets(sets):
    """Where to put each dataset that's missing, or None if they're all there."""
    missing = [d for d in sets if not (d.pairs_file.is_file() and d.images_dir.is_dir())]
    if not missing:
        return None
    lines = ["Datasets missing (data/ is git-ignored: never commit them):"] + [f"- {d.where}" for d in missing]
    return "\n".join(lines)


def read_lfw_pairs(path):
    """
    LFW's pairs.txt: a line with the number of folds and the pairs of each
    kind per fold, then each fold's same-person pairs ("name n1 n2") and its
    pairs of two people ("name1 n1 name2 n2").
    """
    lines = [line.split() for line in path.read_text().splitlines() if line.strip()]
    per_fold = 2 * int(lines[0][1])
    pairs = []
    for i, fields in enumerate(lines[1:]):
        fold = i // per_fold
        if len(fields) == 3:
            name, a, b = fields
            pairs.append(Pair(_lfw_image(name, a), _lfw_image(name, b), True, fold))
        elif len(fields) == 4:
            name1, a, name2, b = fields
            pairs.append(Pair(_lfw_image(name1, a), _lfw_image(name2, b), False, fold))
        else:
            raise ValueError(f"line {i + 2} of {path.name} isn't a pair: {' '.join(fields)!r}")
    return pairs


def _lfw_image(name, number):
    return f"{name}/{name}_{int(number):04d}.jpg"


def read_cplfw_pairs(path):
    """
    CPLFW's pairs_CPLFW.txt: one image per line ("Name_1.jpg 1"), two lines
    to a pair, labelled 0 for two people. It lists every same-person pair
    first, then every pair of two people; the nth 300 pairs of each kind make fold n.
    """
    lines = [line.split() for line in path.read_text().splitlines() if line.strip()]
    if len(lines) % 2:
        raise ValueError(f"{path.name} has an odd number of lines, so they don't make pairs")
    pairs, seen = [], Counter()
    for i in range(0, len(lines), 2):
        (a, label_a), (b, label_b) = lines[i], lines[i + 1]
        if (label_a == "0") != (label_b == "0"):
            raise ValueError(f"lines {i + 1} and {i + 2} of {path.name} disagree on whether it's the same person")
        same = label_a != "0"
        pairs.append(Pair(a, b, same, seen[same] // (PAIRS_PER_FOLD // 2)))
        seen[same] += 1
    return pairs


def person(image):
    """Whose face an image is: "Ann_Lee/Ann_Lee_0001.jpg" or "Ann_Lee_1.jpg" -> "Ann_Lee"."""
    return Path(image).stem.rsplit("_", 1)[0]


def paired_images(pairs):
    """Every image the pairs name, once each, in the order they're first named."""
    return list(dict.fromkeys(image for p in pairs for image in (p.first, p.second)))


# Scoring


def similarities(pairs, vectors):
    """
    The similarity of each pair's two faces. An image with no face found
    (vector None) matches no one, as in the app: its pairs get -inf.
    """
    found = [(vectors[p.first], vectors[p.second]) for p in pairs]
    return np.array([float(np.dot(a, b)) if a is not None and b is not None else -np.inf for a, b in found])


def accuracy(sims, same, folds):
    """
    The average over the folds of the share of each fold's pairs that are
    right, at the threshold that gets the most right on the other folds.
    """
    right = []
    for fold in range(FOLDS):
        test = folds == fold
        threshold = _best_threshold(sims[~test], same[~test])
        right.append(np.mean((sims[test] >= threshold) == same[test]))
    return float(np.mean(right))


def _best_threshold(sims, same):
    """The similarity at or above which calling pairs the same gets the most right (the lowest, if several do)."""
    candidates = np.append(np.unique(sims[np.isfinite(sims)]), np.inf)
    right = [np.sum((sims >= t) == same) for t in candidates]
    return candidates[int(np.argmax(right))]


def rates(sims, same, thresholds=SIMILARITIES):
    """
    At each similarity threshold: the false match rate (the share of pairs of
    two people at or above it) and the false non-match rate (the share of
    same-person pairs below it).
    """
    matched = sims[:, None] >= thresholds[None, :]
    return matched[~same].mean(axis=0), (~matched[same]).mean(axis=0)


def all_pairs_false_matches(images, vectors, thresholds=SIMILARITIES):
    """
    For every pair of these images of two different people, not only those in
    the pairs list: how many are at or above each similarity threshold, and
    how many such pairs there are. Pairs with no face found count, and never match.
    """
    people = np.unique([person(i) for i in images], return_inverse=True)[1]
    found = np.array([vectors[i] is not None for i in images])
    size = next((len(v) for v in vectors.values() if v is not None), 1)
    matrix = np.zeros((len(images), size), np.float32)
    for row, image in enumerate(images):
        if vectors[image] is not None:
            matrix[row] = vectors[image]
    at_or_above = np.zeros(len(thresholds) + 1, np.int64)
    pairs = 0
    for start in range(0, len(images), ROWS_AT_ONCE):
        rows = np.arange(start, min(start + ROWS_AT_ONCE, len(images)))
        different = (np.arange(len(images))[None, :] > rows[:, None]) & (people[None, :] != people[rows, None])
        pairs += int(different.sum())
        usable = different & found[rows, None] & found[None, :]
        sims = (matrix[rows] @ matrix.T)[usable]
        at_or_above += np.bincount(np.searchsorted(thresholds, sims, side="right"), minlength=len(thresholds) + 1)
    # A similarity counted in bin k is at or above the first k thresholds.
    return np.cumsum(at_or_above[::-1])[::-1][1:], pairs


# Setup checks


def check_pairs(dataset, pairs):
    """
    Every image the pairs list names exists; each fold has 300 pairs of each
    kind; each same-person pair names one person.
    """

    def failed(detail):
        return SetupCheckFailed(PAIRS_CHECK, f"{dataset.name}: {detail}")

    missing = [i for i in paired_images(pairs) if not (dataset.images_dir / i).is_file()]
    if missing:
        raise failed(
            f"{len(missing)} images in {dataset.pairs_file.name} aren't in {dataset.images_dir}, such as {missing[0]}"
        )
    counts, half = Counter((p.fold, p.same) for p in pairs), PAIRS_PER_FOLD // 2
    for fold in sorted({p.fold for p in pairs} | set(range(FOLDS))):
        same, different = counts[(fold, True)], counts[(fold, False)]
        if fold >= FOLDS or same != half or different != half:
            raise failed(
                f"fold {fold + 1} has {same} same-person and {different} different-person pairs; "
                f"each of {FOLDS} folds needs {half} of each"
            )
    two_people = [p for p in pairs if p.same and person(p.first) != person(p.second)]
    if two_people:
        first = two_people[0]
        raise failed(f"{len(two_people)} same-person pairs name two people, such as {first.first} and {first.second}")


def check_scoring():
    """Made-up similarities score to their known answers."""
    same = np.array([True, True, True, False, False, False] * FOLDS)
    sims = np.array([0.9, 0.7, -np.inf, 0.3, 0.1, 0.0] * FOLDS)  # one same-person pair has no face
    fmr, fnmr = rates(sims, same, np.array([0.0, 0.5, 1.0]))
    vectors = {
        "A/A_0001.jpg": np.array([1.0, 0.0]),
        "B/B_0001.jpg": np.array([1.0, 0.0]),
        "C/C_0001.jpg": None,
        "A/A_0002.jpg": np.array([0.0, 1.0]),
    }
    false_matches, pairs = all_pairs_false_matches(list(vectors), vectors, np.array([0.0, 0.5]))
    answers = {
        "accuracy": (accuracy(sims, same, np.repeat(np.arange(FOLDS), 6)), 5 / 6),
        "false match rates": (fmr, [1, 0, 0]),
        "false non-match rates": (fnmr, [1 / 3, 1 / 3, 1]),
        "false matches among all pairs": ([*false_matches, pairs], [2, 1, 5]),
    }
    wrong = [what for what, (got, known) in answers.items() if not np.allclose(got, known)]
    if wrong:
        raise SetupCheckFailed(PAIRS_CHECK, f"made-up similarities give the wrong {', '.join(wrong)}")


def check_same_vectors(ours, theirs):
    """Our line-up and vector code, given the pipeline's own 5 points, gives its vector apart from rounding."""
    if not len(ours):
        raise SetupCheckFailed(VECTOR_CHECK, "AuraFace's pipeline found no face to compare with")
    agreement = np.sum(np.asarray(ours) * np.asarray(theirs), axis=1)
    if agreement.min() < SAME_VECTOR:
        raise SetupCheckFailed(
            VECTOR_CHECK,
            f"on {len(agreement)} LFW faces, our vectors and AuraFace's pipeline's have a similarity as low as "
            f"{agreement.min():.4f}; rounding alone keeps it at {SAME_VECTOR} or more",
        )


def check_yunet_points(yunet, pipeline):
    """Each of YuNet's 5 points, as Way A reads them, is near the pipeline's matching point, on the median."""
    yunet, pipeline = np.asarray(yunet, float), np.asarray(pipeline, float)
    if not len(yunet):
        raise SetupCheckFailed(POINTS_CHECK, "YuNet and AuraFace's pipeline found no face in the same image")
    eyes = np.linalg.norm(pipeline[:, 0] - pipeline[:, 1], axis=1)
    off = np.median(np.linalg.norm(yunet - pipeline, axis=2) / eyes[:, None], axis=0)
    if (off > POINT_TOLERANCE).any():
        each = ", ".join(f"{name} {o:.2f}" for name, o in zip(POINT_NAMES, off))
        raise SetupCheckFailed(
            POINTS_CHECK,
            f"on {len(yunet)} LFW faces, the median distance from AuraFace's pipeline's points, in eye distances: "
            f"{each}; each must be at most {POINT_TOLERANCE}",
        )


# Finding faces and making vectors


def nearest_centre(boxes, size):
    """Which of the boxes [x1, y1, x2, y2] is nearest the centre of an image this size; None if there are none."""
    if not len(boxes):
        return None
    centre = np.array(size) / 2
    middles = np.array([[(x1 + x2) / 2, (y1 + y2) / 2] for x1, y1, x2, y2 in boxes])
    return int(np.argmin(np.linalg.norm(middles - centre, axis=1)))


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


def line_up(bgr, points):
    """The face with these 5 points, lined up as AuraFace expects: FACE_SIZE px square, BGR."""
    matrix = similarity_matrix(np.asarray(points, float), ARCFACE_POINTS * FACE_SIZE / 112)
    return cv2.warpAffine(bgr, matrix, (FACE_SIZE, FACE_SIZE), borderValue=0.0)


def close_up(image):
    """The middle of a PIL image, cropped so its face fills the frame."""
    width, height = image.size
    w, h = round(width * CLOSE_UP_SHARE), round(height * CLOSE_UP_SHARE)
    left, top = (width - w) // 2, (height - h) // 2
    return image.crop((left, top, left + w, top + h))


class WithBorder:
    """A way that gets each image with a black border CLOSE_UP_BORDER of its width on each side."""

    def __init__(self, way):
        self.way = way

    def vector_of(self, image):
        from PIL import ImageOps

        return self.way.vector_of(ImageOps.expand(image, border=round(image.width * CLOSE_UP_BORDER), fill=(0, 0, 0)))


def _bgr(image):
    return cv2.cvtColor(np.asarray(image), cv2.COLOR_RGB2BGR)


class AuraFace:
    """Our vector code: an AuraFace vector from a face already FACE_SIZE px square, as #53 would make it."""

    def __init__(self, model_file):
        import onnxruntime

        self.session = onnxruntime.InferenceSession(str(model_file), providers=["CPUExecutionProvider"])
        gpu.use_for_onnx(self.session)
        self.input = self.session.get_inputs()[0].name

    def vector(self, face):
        """The face's vector, length 1. The model takes RGB, scaled to -1..1, channels first."""
        rgb = face[:, :, ::-1].astype(np.float32)
        out = self.session.run(None, {self.input: ((rgb - 127.5) / 127.5).transpose(2, 0, 1)[None]})[0][0]
        return out / np.linalg.norm(out)


class LinedUpYuNet:
    """Way A: YuNet's box and 5 points, as the app finds faces, then the face lined up by its points."""

    def __init__(self, auraface):
        self.detector, self.auraface = YuNet().detector, auraface

    def nearest_face(self, bgr):
        """The face nearest the centre, as (box, 5 points); None if there's none."""
        height, width = bgr.shape[:2]
        self.detector.setInputSize((width, height))
        _, found = self.detector.detect(bgr)
        faces = []
        for row in [] if found is None else found:
            x, y, w, h = row[:4]
            box = _clean_boxes([[x, y, x + w, y + h]], (width, height))
            # OpenCV names the points right eye, left eye, nose tip, right and
            # left mouth corners; the person's right is the image's left, the
            # order ARCFACE_POINTS uses. The points check confirms it.
            if box:
                faces.append((box[0], row[4:14].reshape(5, 2)))
        i = nearest_centre([box for box, _ in faces], (width, height))
        return None if i is None else faces[i]

    def vector_of(self, image):
        """
        The vector of the face nearest the centre of a PIL image, and the
        seconds from the found face to its vector; (None, None) if there's none.
        """
        bgr = _bgr(image)
        face = self.nearest_face(bgr)
        if face is None:
            return None, None
        start = time.perf_counter()
        vector = self.auraface.vector(line_up(bgr, face[1]))
        return vector, time.perf_counter() - start


class CroppedFlorence:
    """Way B: Florence-2's box, as the app finds close-ups, the face cropped but not lined up."""

    def __init__(self, auraface):
        from brain.networks.florence import Florence

        self.florence, self.auraface = Florence(), auraface

    def vector_of(self, image):
        """As LinedUpYuNet.vector_of."""
        boxes = _clean_boxes(self.florence.find_faces(image), image.size)
        i = nearest_centre(boxes, image.size)
        if i is None:
            return None, None
        start = time.perf_counter()
        x1, y1, x2, y2 = boxes[i]
        vector = self.auraface.vector(cv2.resize(_bgr(image)[y1:y2, x1:x2], (FACE_SIZE, FACE_SIZE)))
        return vector, time.perf_counter() - start


class AuraFacePipeline:
    """Way C, the reference: AuraFace's own pipeline (insightface), as its model card runs it."""

    def __init__(self):
        from insightface.app import FaceAnalysis

        # insightface reads the models in <root>/models/<name>/.
        self.app = FaceAnalysis(
            name=AURAFACE_DIR.name, root=str(AURAFACE_DIR.parents[1]),
            allowed_modules=["detection", "recognition"], providers=["CPUExecutionProvider"],
        )
        self.app.prepare(ctx_id=0, det_size=DETECTION_SIZE)
        self.recognition = self.app.models["recognition"]
        # On the same runtime as our vector code, so the two can be compared and timed alike.
        gpu.use_for_onnx(self.recognition.session)

    def nearest_face(self, bgr):
        """The face nearest the centre, with its box and 5 points, as the pipeline finds it; None if there's none."""
        from insightface.app.common import Face

        boxes, points = self.app.det_model.detect(bgr, max_num=0, metric="default")
        i = nearest_centre(boxes[:, :4], (bgr.shape[1], bgr.shape[0]))
        return None if i is None else Face(bbox=boxes[i, :4], kps=points[i], det_score=boxes[i, 4])

    def vector(self, bgr, face):
        self.recognition.get(bgr, face)  # lines the face up by its points and makes its vector
        return face.normed_embedding

    def vector_of(self, image):
        """As LinedUpYuNet.vector_of."""
        bgr = _bgr(image)
        face = self.nearest_face(bgr)
        if face is None:
            return None, None
        start = time.perf_counter()
        vector = self.vector(bgr, face)
        return vector, time.perf_counter() - start


def _auraface_files():
    """AuraFace's recognition and detection model files, downloaded on first use."""
    files = [AURAFACE_DIR / RECOGNITION_FILE, AURAFACE_DIR / DETECTION_FILE]
    if not all(f.exists() for f in files):
        from huggingface_hub import snapshot_download

        snapshot_download(AURAFACE_ID, local_dir=AURAFACE_DIR, allow_patterns=[f.name for f in files])
    return files


def check_models(yunet_way, pipeline, auraface, dataset, pairs):
    """The two setup checks that need the models, on the first CHECK_IMAGES of LFW's images."""
    ours, theirs, yunet_points, pipeline_points = [], [], [], []
    for name in paired_images(pairs)[:CHECK_IMAGES]:
        bgr = _bgr(Image.open(dataset.images_dir / name).convert("RGB"))
        face = pipeline.nearest_face(bgr)
        if face is None:
            continue
        theirs.append(pipeline.vector(bgr, face))
        ours.append(auraface.vector(line_up(bgr, face.kps)))
        found = yunet_way.nearest_face(bgr)
        if found is not None:
            yunet_points.append(found[1])
            pipeline_points.append(face.kps)
    check_same_vectors(ours, theirs)
    check_yunet_points(yunet_points, pipeline_points)


# Running it


def run_way(label, way, dataset, images, close_ups):
    """Each image's vector (None if no face was found) and the seconds each found face took."""
    vectors, seconds = {}, []
    for n, name in enumerate(images, 1):
        image = Image.open(dataset.images_dir / name).convert("RGB")
        vectors[name], took = way.vector_of(close_up(image) if close_ups else image)
        if took is not None:
            seconds.append(took)
        if n % 1000 == 0 or n == len(images):
            print(f"{dataset.name}, {label}: {n} of {len(images)} images", file=sys.stderr)
    return vectors, seconds


def score(pairs, images, vectors, seconds):
    sims = similarities(pairs, vectors)
    same = np.array([p.same for p in pairs])
    fmr, fnmr = rates(sims, same)
    false_matches, all_pairs = all_pairs_false_matches(images, vectors)
    return {
        "accuracy": accuracy(sims, same, np.array([p.fold for p in pairs])),
        "fmr": fmr,
        "fnmr": fnmr,
        "fmr_all": false_matches / max(all_pairs, 1),
        "all_pairs": all_pairs,
        "no_face": sum(v is None for v in vectors.values()),
        "images": len(images),
        # The first face is left out: it includes setting the runtime up.
        "ms_per_face": 1000 * float(np.mean(seconds[1:])) if len(seconds) > 1 else float("nan"),
    }


def _percent_right(error_rate):
    """The share judged right, as a percentage with enough digits to show the error's first two digits."""
    if error_rate <= 0:
        return "100%"
    if error_rate >= 1:
        return "0%"
    digits = max(1, 1 - int(np.floor(np.log10(100 * error_rate))))
    return f"{100 * (1 - error_rate):.{digits}f}%"


def results_table(dataset, runs, scores, pairs):
    """
    The markdown results for one dataset: a summary of each way, then each way
    at each cut-off. Every number is higher-is-better, and each column is described.
    """
    same = sum(p.same for p in pairs)
    different = len(pairs) - same
    lines = [
        f"## {dataset.name}: {dataset.views}",
        "",
        "### Each way of finding faces",
        "",
        "Higher is better in every column.",
        "",
        "| Way | Images it gets | Accuracy ↑ | Faces found ↑ | Faces per second ↑ |",
        "|---|---|---|---|---|",
    ]
    for run in runs:
        s = scores[run.column]
        per_second = f"{1000 / s['ms_per_face']:.0f}" if s["ms_per_face"] > 0 else "–"
        lines.append(
            f"| {run.column}: {run.description} | {'close-ups' if run.close_ups else 'as they are'} | "
            f"{100 * s['accuracy']:.2f}% | {s['images'] - s['no_face']:,} of {s['images']:,} | {per_second} |"
        )
    lines += [
        "",
        f"- **Accuracy:** of the {len(pairs):,} pairs in the pairs list ({same:,} of the same person, {different:,} "
        "of two people), the share judged right. Each of the 10 folds uses the cut-off that does best on the other "
        "9. 50% is no better than a coin toss.",
        "- **Faces found:** the images in which this way found a face. An image with no face found matches no one, "
        "so its same-person pairs are missed.",
        "- **Faces per second:** how many found faces this way turns into vectors each second on this computer, "
        "leaving out the first face, which includes setting up.",
        "",
        "### At each cut-off",
        "",
        "Two faces count as the same person when their similarity is at or above the cut-off. Higher is better in "
        "every column, but raising the cut-off keeps more strangers apart and recognises the same person less "
        "often, so no row is best at both. Choose the row whose balance suits the app: it is the match threshold.",
        "",
    ]
    kinds = ("Strangers kept apart ↑", "Strangers kept apart, all pairs ↑", "Same person recognised ↑")
    header = ["Cut-off"] + [f"{r.column}: {kind}" for r in runs for kind in kinds]
    lines += ["| " + " | ".join(header) + " |", "|" + "---|" * len(header)]
    for k, threshold in enumerate(SIMILARITIES):
        cells = [f"{threshold:.2f}"]
        for run in runs:
            s = scores[run.column]
            cells += [_percent_right(s["fmr"][k]), _percent_right(s["fmr_all"][k]), _percent_right(s["fnmr"][k])]
        lines.append("| " + " | ".join(cells) + " |")
    lines += [
        "",
        f"- **Strangers kept apart:** of the {different:,} pairs of two people in the pairs list, the share not "
        "called the same person. Each one short of 100% is a stranger who would be named as someone else.",
        f"- **Strangers kept apart, all pairs:** the same, over all {scores[runs[0].column]['all_pairs']:,} pairs of "
        f"two people among the paired images, which shows rates finer than the pairs list's 1 in {different:,}.",
        f"- **Same person recognised:** of the {same:,} same-person pairs, the share called the same person. Each "
        "one short of 100% is a known person who would be missed.",
    ]
    return "\n".join(lines)


def _sha256(path):
    digest = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _shown(path):
    """A path relative to the repo, where it's in it."""
    try:
        return path.relative_to(REPO)
    except ValueError:
        return path


def _git_commit():
    found = subprocess.run(["git", "describe", "--always", "--dirty"], cwd=REPO, capture_output=True, text=True)
    return found.stdout.strip() or "unknown"


def _processor():
    if platform.system() == "Darwin":
        brand = subprocess.run(["sysctl", "-n", "machdep.cpu.brand_string"], capture_output=True, text=True)
        if brand.stdout.strip():
            return brand.stdout.strip()
    return platform.processor() or platform.machine()


def _florence_revision():
    from huggingface_hub import try_to_load_from_cache

    from brain.networks.florence import FLORENCE_ID

    found = try_to_load_from_cache(FLORENCE_ID, "config.json")
    return f"{FLORENCE_ID} at revision {Path(found).parent.name}" if isinstance(found, str) else FLORENCE_ID


def records(sets, model_files, auraface):
    """What made these results: the git commit, the runtime and processor, and the model and pairs files' hashes."""
    import onnxruntime

    files = [*model_files, YUNET_FILE, *(d.pairs_file for d in sets)]
    return "\n".join(
        [
            "# How well AuraFace matches the faces the app finds",
            "",
            f"Made by `python -m evals.face_matching` on {datetime.now():%Y-%m-%d %H:%M}, "
            f"at git commit {_git_commit()}.",
            "",
            f"Time per face, from a found face to its vector, averaged over all faces but the first: ONNX Runtime "
            f"{onnxruntime.__version__} with {auraface.session.get_providers()[0]}, on {_processor()}.",
            "",
            "| File | SHA-256 |",
            "|---|---|",
            *(f"| {_shown(f)} | {_sha256(f)} |" for f in files),
            "",
            f"Florence-2: {_florence_revision()}.",
        ]
    )


def main(data_dir=DATA_DIR):
    sets = datasets(data_dir)
    missing = missing_datasets(sets)
    if missing:
        raise SystemExit(missing)
    try:
        pairs = {}
        for dataset in sets:
            try:
                pairs[dataset.name] = dataset.read_pairs(dataset.pairs_file)
            except ValueError as e:
                raise SetupCheckFailed(PAIRS_CHECK, f"{dataset.name}: {e}") from e
            check_pairs(dataset, pairs[dataset.name])
        check_scoring()
        model_files = _auraface_files()
        try:
            pipeline = AuraFacePipeline()
        except ImportError as e:
            raise SystemExit("Way C, AuraFace's own pipeline, needs insightface: pip install insightface") from e
        auraface = AuraFace(model_files[0])
        yunet_way = LinedUpYuNet(auraface)
        check_models(yunet_way, pipeline, auraface, sets[0], pairs[sets[0].name])
    except SetupCheckFailed as failed:
        raise SystemExit(f"Setup check failed: {failed}. No results saved.") from failed

    runs = [
        WayRun("A", "YuNet box and 5 points, lined up", yunet_way, False),
        WayRun("C", "AuraFace's own pipeline", pipeline, False),
        WayRun("B", "Florence-2 box, cropped, not lined up", CroppedFlorence(auraface), True),
        WayRun("C on close-ups", "AuraFace's own pipeline, close-up with a border", WithBorder(pipeline), True),
    ]
    tables = []
    for dataset in sets:
        images = paired_images(pairs[dataset.name])
        scores = {}
        for run in runs:
            vectors, seconds = run_way(run.column, run.way, dataset, images, run.close_ups)
            scores[run.column] = score(pairs[dataset.name], images, vectors, seconds)
        tables.append(results_table(dataset, runs, scores, pairs[dataset.name]))
    results = "\n\n".join([records(sets, model_files, auraface), *tables]) + "\n"
    print(results)
    out = data_dir / "evals" / f"face-matching-{datetime.now():%Y-%m-%d-%H%M}.md"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(results)
    print(f"Saved to {_shown(out)}", file=sys.stderr)


if __name__ == "__main__":
    main()
