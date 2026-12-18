import numpy as np
import pytest

from evals import face_matching as fm
from evals.face_matching import Pair, SetupCheckFailed

HALF = fm.PAIRS_PER_FOLD // 2


def test_lfw_pairs_are_read_with_their_folds(tmp_path):
    pairs_file = tmp_path / "pairs.txt"
    pairs_file.write_text(
        "2\t1\n"
        "Ann\t1\t2\n" "Ann\t1\tBob\t3\n"  # fold 1: one pair of the same person, one of two people
        "Bob\t3\t12\n" "Cy\t2\tAnn\t1\n"  # fold 2
    )
    assert fm.read_lfw_pairs(pairs_file) == [
        Pair("Ann/Ann_0001.jpg", "Ann/Ann_0002.jpg", True, 0),
        Pair("Ann/Ann_0001.jpg", "Bob/Bob_0003.jpg", False, 0),
        Pair("Bob/Bob_0003.jpg", "Bob/Bob_0012.jpg", True, 1),
        Pair("Cy/Cy_0002.jpg", "Ann/Ann_0001.jpg", False, 1),
    ]


def test_cplfw_pairs_are_read_two_lines_at_a_time_with_their_folds(tmp_path):
    pairs_file = tmp_path / "pairs_CPLFW.txt"
    lines = ["Ann_1.jpg 1", "Ann_2.jpg 1", "Ann_1.jpg 0", "Bob_3.jpg 0"] * fm.PAIRS_PER_FOLD
    pairs_file.write_text("\n".join(lines) + "\n")
    pairs = fm.read_cplfw_pairs(pairs_file)
    assert pairs[:2] == [Pair("Ann_1.jpg", "Ann_2.jpg", True, 0), Pair("Ann_1.jpg", "Bob_3.jpg", False, 0)]
    assert [p.fold for p in pairs] == [0] * fm.PAIRS_PER_FOLD + [1] * fm.PAIRS_PER_FOLD


def test_a_cplfw_pair_whose_lines_disagree_is_refused(tmp_path):
    pairs_file = tmp_path / "pairs_CPLFW.txt"
    pairs_file.write_text("Ann_1.jpg 1\nBob_3.jpg 0\n")
    with pytest.raises(ValueError, match="lines 1 and 2"):
        fm.read_cplfw_pairs(pairs_file)


def sound_pairs():
    """Pairs as both datasets' lists give them: per fold, 300 of the same person, then 300 of two people."""
    return [
        Pair("Ann/Ann_0001.jpg", "Ann/Ann_0002.jpg", True, fold) if i < HALF
        else Pair("Ann/Ann_0001.jpg", "Bob/Bob_0001.jpg", False, fold)
        for fold in range(fm.FOLDS)
        for i in range(fm.PAIRS_PER_FOLD)
    ]


def lfw_with_images(tmp_path, images=("Ann/Ann_0001.jpg", "Ann/Ann_0002.jpg", "Bob/Bob_0001.jpg")):
    dataset = fm.datasets(tmp_path)[0]
    for image in images:
        (dataset.images_dir / image).parent.mkdir(parents=True, exist_ok=True)
        (dataset.images_dir / image).write_bytes(b"")
    return dataset


def test_the_pairs_check_passes_a_sound_pairs_list(tmp_path):
    fm.check_pairs(lfw_with_images(tmp_path), sound_pairs())


def test_the_pairs_check_fails_when_an_image_is_missing(tmp_path):
    dataset = lfw_with_images(tmp_path, images=("Ann/Ann_0001.jpg", "Ann/Ann_0002.jpg"))
    with pytest.raises(SetupCheckFailed, match="Pairs and scoring.*Bob/Bob_0001.jpg"):
        fm.check_pairs(dataset, sound_pairs())


@pytest.mark.parametrize(
    "change",
    [
        lambda pairs: [pairs[0]._replace(same=False)] + pairs[1:],  # one pair's same and different swapped
        lambda pairs: [p._replace(fold=i // 500) for i, p in enumerate(pairs)],  # folds split wrongly
    ],
)
def test_the_pairs_check_fails_unless_each_fold_has_300_pairs_of_each(tmp_path, change):
    with pytest.raises(SetupCheckFailed, match="Pairs and scoring.*fold"):
        fm.check_pairs(lfw_with_images(tmp_path), change(sound_pairs()))


def test_the_pairs_check_fails_when_a_same_person_pair_names_two_people(tmp_path):
    pairs = sound_pairs()
    pairs[0] = Pair("Ann/Ann_0001.jpg", "Bob/Bob_0001.jpg", True, 0)
    with pytest.raises(SetupCheckFailed, match="Pairs and scoring.*two people"):
        fm.check_pairs(lfw_with_images(tmp_path), pairs)


def made_up_scores():
    """Every fold: 2 same-person pairs found (0.9, 0.7), 1 with no face, and 3 pairs of two people."""
    same = np.array([True, True, True, False, False, False] * fm.FOLDS)
    sims = np.array([0.9, 0.7, -np.inf, 0.3, 0.1, 0.0] * fm.FOLDS)
    return sims, same, np.repeat(np.arange(fm.FOLDS), 6)


def test_accuracy_uses_the_threshold_that_gets_the_most_right_on_the_other_folds():
    sims, same, folds = made_up_scores()
    assert fm.accuracy(sims, same, folds) == pytest.approx(5 / 6)  # 0.7 is the best threshold; no face is a miss


def test_accuracy_applies_each_folds_threshold_from_the_other_folds_only():
    sims = np.array([0.8, 0.6] * fm.FOLDS)
    same = np.array([True, False] * fm.FOLDS)
    folds = np.repeat(np.arange(fm.FOLDS), 2)
    sims[1] = 0.9  # fold 1's pair of two people scores above its same-person pair
    # Fold 1's threshold (0.8, from the other folds) calls that pair the same: half of fold 1 is wrong.
    assert fm.accuracy(sims, same, folds) == pytest.approx((9 * 1.0 + 0.5) / fm.FOLDS)


def test_false_match_and_non_match_rates_at_each_similarity():
    sims, same, _ = made_up_scores()
    fmr, fnmr = fm.rates(sims, same, np.array([0.0, 0.5, 1.0]))
    assert fmr == pytest.approx([1, 0, 0])
    assert fnmr == pytest.approx([1 / 3, 1 / 3, 1])  # the pair with no face is always missed


def test_a_pair_with_no_face_found_is_never_the_same_person():
    vectors = {"a": np.array([1.0, 0.0]), "b": np.array([1.0, 0.0]), "c": None}
    pairs = [Pair("a", "b", True, 0), Pair("a", "c", True, 0)]
    assert list(fm.similarities(pairs, vectors)) == [1.0, -np.inf]


def test_false_matches_are_counted_on_every_pair_of_different_people():
    vectors = {
        "Ann/Ann_0001.jpg": np.array([1.0, 0.0]),
        "Bob/Bob_0001.jpg": np.array([1.0, 0.0]),
        "Cy/Cy_0001.jpg": None,  # no face found: matches no one, but its pairs still count
        "Ann/Ann_0002.jpg": np.array([0.0, 1.0]),
    }
    false_matches, pairs = fm.all_pairs_false_matches(list(vectors), vectors, np.array([0.0, 0.5]))
    assert pairs == 5  # Ann and Ann are the same person, so not counted
    assert list(false_matches) == [2, 1]


def test_the_scoring_check_passes_with_the_scoring_code():
    fm.check_scoring()


def test_the_scoring_check_fails_when_scoring_is_wrong(monkeypatch):
    monkeypatch.setattr(fm, "accuracy", lambda sims, same, folds: 1.0)
    with pytest.raises(SetupCheckFailed, match="Pairs and scoring.*accuracy"):
        fm.check_scoring()


def test_the_vector_check_passes_vectors_that_differ_only_by_rounding():
    theirs = np.eye(3, 512)
    ours = theirs + 1e-4
    fm.check_same_vectors(ours / np.linalg.norm(ours, axis=1, keepdims=True), theirs)


def test_the_vector_check_fails_on_a_vector_that_differs():
    theirs = np.eye(3, 512)
    ours = theirs.copy()
    ours[2] = np.cos(0.1) * theirs[2] + np.sin(0.1) * np.eye(1, 512, 100)[0]  # similarity 0.995
    with pytest.raises(SetupCheckFailed, match="Our line-up and vector code"):
        fm.check_same_vectors(ours, theirs)


def face_points(n=9):
    """The 5 points of n faces, as AuraFace's pipeline finds them, eyes 40 px apart."""
    template = np.array([[30, 50], [70, 50], [50, 70], [35, 90], [65, 90]], float)
    return np.stack([template + i for i in range(n)])


def test_the_yunet_points_check_passes_points_near_the_pipelines():
    pipeline = face_points()
    yunet = pipeline + np.random.default_rng(0).normal(0, 2, pipeline.shape)  # a few px off
    yunet[0] += 40  # one face found far off doesn't move the median
    fm.check_yunet_points(yunet, pipeline)


@pytest.mark.parametrize("order", [[1, 0, 2, 3, 4], [2, 0, 1, 4, 3]])  # eyes swapped; points out of order
def test_the_yunet_points_check_fails_on_points_read_in_the_wrong_order(order):
    pipeline = face_points()
    with pytest.raises(SetupCheckFailed, match="How Way A reads YuNet's points"):
        fm.check_yunet_points(pipeline[:, order], pipeline)


def test_the_face_nearest_the_centre_is_used():
    boxes = [[0, 0, 40, 40], [45, 40, 95, 100], [110, 110, 150, 150]]
    assert fm.nearest_centre(boxes, (150, 150)) == 1
    assert fm.nearest_centre([], (150, 150)) is None


def test_the_line_up_finds_the_rotation_scale_and_shift_between_points():
    angle, scale, shift = 0.3, 1.7, np.array([12.0, -5.0])
    rotation = np.array([[np.cos(angle), -np.sin(angle)], [np.sin(angle), np.cos(angle)]])
    points = fm.ARCFACE_POINTS.astype(float)
    moved = points @ (scale * rotation).T + shift
    assert fm.similarity_matrix(points, moved) == pytest.approx(np.hstack([scale * rotation, shift[:, None]]))


def test_without_the_datasets_it_stops_and_says_where_to_put_each(tmp_path):
    with pytest.raises(SystemExit) as stopped:
        fm.main(tmp_path)
    message = str(stopped.value)
    for where in ["lfw/pairs.txt", "lfw/lfw", "cplfw/pairs_CPLFW.txt", "cplfw/images"]:
        assert str(tmp_path / where) in message


def test_a_failed_setup_check_stops_the_run_and_saves_nothing(tmp_path):
    lfw, cplfw = fm.datasets(tmp_path)
    lfw.images_dir.mkdir(parents=True)
    lfw.pairs_file.write_text("10\t300\n" + "Ann\t1\t2\n" * 6000)  # names images that aren't there
    cplfw.images_dir.mkdir(parents=True)
    cplfw.pairs_file.write_text("Ann_1.jpg 1\nAnn_2.jpg 1\n" * 6000)
    with pytest.raises(SystemExit, match="Setup check failed: Pairs and scoring: LFW.*No results saved"):
        fm.main(tmp_path)
    assert not (tmp_path / "evals").exists()
