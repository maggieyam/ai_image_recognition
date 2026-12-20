"""
End-to-end tests for adding a known person (#55, tests designed in #63), and
being called by name once known (#56, designed in #68), in headless Chrome at
1280 px.

- E1 uses the real page, server and models, and watches what the page asks to
  say out loud (nothing comes out of the speaker).
- E3, E4 and E5 mock the server with Playwright's routes, as in
  pictures_to_story_ideas.py, and hold some replies back to see the page while
  it waits. They need no models and no photos from data/.
- E2 (the screens match the mockups in #55) is a manual check.

Not part of the default `pytest` run (the file name doesn't start with
"test_"). Run the mocked ones anywhere, as CI does on every PR push:

    pytest tests/e2e -o python_files="*.py" -m "not real"

and E1 (marked real) on the Mac, with the app running:

    python app.py
    pytest tests/e2e/adding_known_people.py -m real

Needs `pip install playwright` (it uses the installed Google Chrome). E1 needs
4 photos of one person's face, each with only them in it (from LFW, say), in
data/e2e/known-faces/ (git-ignored: never put them in the repo), and skips
without them. The photo with no face, the one with two faces and the copy are
made in a temporary folder. E1 hides everyone in the app's semantic memory
(memory/semantic.db), and the episode of the 4th photo, which it describes,
in memory/episodes/, before it starts; after, it removes the ones it taught
and the episode it saved, and puts back what the user had.
"""
import hashlib
import json
import sqlite3
from contextlib import closing

import pytest

from brain.memory.remember import EPISODES
from brain.memory.semantic import SEMANTIC, add_face_vectors, known_people
from pictures_to_story_ideas import (  # noqa: F401  (forget, page and heard are fixtures)
    REPO, VIEWPORT, FakeServer, choose, copies, describe_chosen, drop, forget, heard, made_picture, page, paste,
    reply_words,
)

playwright = pytest.importorskip("playwright.sync_api")

FOLDER = REPO / "data" / "e2e" / "known-faces"
PHOTOS = sorted(p for p in FOLDER.glob("*") if p.suffix.lower() in {".jpg", ".jpeg", ".png", ".webp"}) \
    if FOLDER.is_dir() else []
REMEMBER_SECONDS = 60  # a few model passes a photo; more when the models are cold
SERVER_ERROR = "Something went wrong on the server. Please try again."


def real(test):
    """A test of the real app, with its models and photos. CI leaves it out with -m "not real"."""
    return pytest.mark.real(pytest.mark.skipif(len(PHOTOS) < 4, reason=f"needs 4 photos in {FOLDER}")(test))


# ---- The real app's semantic memory ----

def _remove_people(names):
    """Remove everyone called one of `names` (casefolded) from the app's semantic memory, in one transaction."""
    if not SEMANTIC.exists():
        return
    with closing(sqlite3.connect(SEMANTIC)) as db, db:
        if db.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'people'").fetchone() is None:
            return
        ids = [(id_,) for id_, name in db.execute("SELECT id, full_name FROM people")
               if name.strip().casefold() in names]
        db.executemany("DELETE FROM vectors WHERE person_id = ?", ids)
        db.executemany("DELETE FROM people WHERE id = ?", ids)


@pytest.fixture
def forget_people():
    """
    forget_people(names): the real app knows no one by these names while the
    test runs. After it, the ones it taught are removed, and any the user had
    are put back. Other people are never touched. If there was no semantic
    memory before and no one is left in it, none is left after.
    """
    existed, kept, names = SEMANTIC.exists(), [], set()

    def forget(*forgotten):
        names.update(name.casefold() for name in forgotten)
        kept.extend(p for p in known_people(SEMANTIC) if p["name"].strip().casefold() in names)
        _remove_people(names)

    yield forget
    _remove_people(names)
    for person in kept:
        add_face_vectors(SEMANTIC, person["name"], person["vectors"])
    if not existed and not known_people(SEMANTIC):
        SEMANTIC.unlink(missing_ok=True)


def memory_files(leaving_out=()):
    """
    Every file in the app's memory/ but semantic memory itself, SQLite's own
    files beside it, and the files in `leaving_out`.
    """
    folder = SEMANTIC.parent
    return sorted(p for p in folder.rglob("*") if p.is_file() and not p.name.startswith(SEMANTIC.name)
                  and p not in leaving_out) if folder.is_dir() else []


def episode_file(path):
    """Where the real app keeps the episode of the picture at `path`."""
    return EPISODES / f"{hashlib.sha256(path.read_bytes()).hexdigest()}.json"


def vectors_of(name):
    """The face vectors the real app keeps under `name`, ignoring case; None if it doesn't know them."""
    found = [p for p in known_people(SEMANTIC) if p["name"].casefold() == name.casefold()]
    assert len(found) <= 1 and all(set(p) == {"name", "vectors"} for p in found)  # nothing but names and vectors
    return found[0]["vectors"] if found else None


# ---- Photos made for the test ----

def no_face(folder):
    from PIL import Image

    path = folder / "no-face.png"
    Image.new("RGB", (250, 250), (120, 160, 90)).save(path)
    return path


def two_faces(folder, first, second):
    """`first` and `second`, side by side."""
    from PIL import Image

    left, right = Image.open(first).convert("RGB"), Image.open(second).convert("RGB")
    both = Image.new("RGB", (left.width + right.width, max(left.height, right.height)))
    both.paste(left, (0, 0))
    both.paste(right, (left.width, 0))
    path = folder / "two-faces.jpg"
    both.save(path)
    return path


# ---- What the screen shows ----

def results(page):
    """The answer on each photo's tile, in order, "" for a photo without one."""
    return page.eval_on_selector_all(
        "#photos .tile", "els => els.map((t) => t.querySelector('.result')?.textContent ?? '')")


def photo_count(page):
    return page.locator("#photos .tile").count()


def remember(page, then, timeout=REMEMBER_SECONDS):
    """Click Remember and wait for the button that follows: Add another person or Try again."""
    page.get_by_role("button", name="Remember", exact=True).click()
    page.get_by_role("button", name=then).wait_for(timeout=timeout * 1000)


def add_known_person(page, name, paths):
    page.get_by_role("button", name="Add a known person").click()
    page.get_by_label("Name").fill(name)
    choose(page, "Choose Files", paths)


def describe(page, path):
    """Choose the picture at `path` and describe it, the only picture in a new chat."""
    choose(page, "Choose Files", [path])
    describe_chosen(page, 1, 1)


def feelings(page):
    """What the newest reply says about how its characters look, as shown."""
    return page.locator("#replies .reply").last.locator('[data-part="feelings"]').inner_text()


# ---- Core test: real ----

@real
def test_e1_add_anna_fail_on_ben_then_anna_is_named_and_added_to_again(forget_people, forget, page, heard, tmp_path):
    anna, nobody = PHOTOS[:4], no_face(tmp_path)
    both, (again,) = two_faces(tmp_path, anna[0], anna[1]), copies(tmp_path, anna[0], 1)
    p1 = anna[3]  # added to Anna only at the end, so until then she's named in it by matching
    forget_people("Anna", "Ben", *(person["name"] for person in known_people(SEMANTIC)))  # no one is known
    forget([p1])
    p1_episode = episode_file(p1)
    files_before = memory_files(leaving_out=[p1_episode])

    # No one taught: P1's reply names no one.
    describe(page, p1)
    assert not any("Anna" in words for words in reply_words(page, 0))

    # Voice on, Text off; Add a known person opens an empty screen.
    page.get_by_role("button", name="Voice").click()
    page.get_by_role("button", name="Text").click()
    page.get_by_role("button", name="Add a known person").click()
    assert page.get_by_role("heading", name="Add a known person").is_visible()
    assert page.get_by_label("Name").input_value() == "" and photo_count(page) == 0
    assert page.get_by_text("Paste or drop photos here").is_visible()

    # Anna: paste 1, drop 1, choose 4: the 6th, the copy, isn't added, and the box hides.
    page.get_by_label("Name").fill("Anna")
    paste(page, [anna[0]])
    drop(page, [anna[1]])
    choose(page, "Choose Files", [anna[2], nobody, both, again])
    assert photo_count(page) == 5
    assert not page.get_by_text("Paste or drop more photos here").is_visible()
    assert page.get_by_text("You can add up to 5 photos at a time.").is_visible()

    # Remember: each photo's answer, in order, shown with Text off; nothing asked to be said.
    remember(page, "Add another person")
    assert results(page) == ["✓ Used", "✓ Used", "✓ Used", "✕ No face found", "✕ More than one face"]
    assert page.get_by_role("status").filter(has_text="Anna").is_visible()
    assert heard == []
    vectors = vectors_of("Anna")
    assert len(vectors) == 3 and all(len(v) == 512 for v in vectors)
    assert memory_files(leaving_out=[p1_episode]) == files_before  # no photo saved

    # Ben, with only the photo with no face: nothing kept, and why.
    page.get_by_role("button", name="Add another person").click()
    assert page.get_by_label("Name").input_value() == "" and photo_count(page) == 0
    page.get_by_label("Name").fill("Ben")
    choose(page, "Choose Files", [nobody])
    remember(page, "Try again")
    assert results(page) == ["✕ No face found"]
    assert page.locator("#known-message.err").filter(has_text="Ben").is_visible()
    assert vectors_of("Ben") is None

    page.get_by_role("button", name="Back").click()
    assert page.locator("#chat").is_visible()

    # After a reload, P1 is described again, not recalled: Anna is named, and her episode keeps her face.
    page.reload()
    describe(page, p1)
    assert "Anna" in feelings(page)
    (character,) = [c for c in json.loads(p1_episode.read_text())["characters"] if c.get("name") == "Anna"]
    assert len(character["vector"]) == 512

    # "anna" is the same person: a 4th vector.
    add_known_person(page, "anna", [p1])
    remember(page, "Add another person")
    assert results(page) == ["✓ Used"]
    assert len(vectors_of("Anna")) == 4
    assert heard == [] and memory_files(leaving_out=[p1_episode]) == files_before


# ---- Edge cases: mocked ----

class HoldingServer(FakeServer):
    """
    FakeServer, which also answers /known-people with `known_reply`, and holds
    back its replies to the paths in `holding` until release(path).
    """

    def __init__(self, page):
        self.holding, self.held = set(), []
        self.known_reply = (200, {"photos": [{"used": True}]})
        super().__init__(page)

    def answer(self, route):
        path = route.request.url[len(self.ORIGIN):]
        if path in self.holding:
            self.held.append(route)
            return None
        if path == "/known-people":
            status, body = self.known_reply
            return route.fulfill(status=status, json=body)
        return super().answer(route)

    def release(self, path):
        """Answer the held requests for `path`, and any still to come, from now on."""
        self.holding.discard(path)
        held, self.held = self.held, []
        for route in held:
            self.answer(route)


@pytest.fixture
def server(browser):
    page = browser.new_context(viewport=VIEWPORT).new_page()
    yield HoldingServer(page)
    page.context.close()


def test_e3_add_a_known_person_is_greyed_while_describing_and_writing_ideas(server, tmp_path):
    page, expect = server.page, playwright.expect
    know = page.get_by_role("button", name="Add a known person")
    assert know.is_enabled()  # on the start screen

    server.holding.add("/analyze")
    choose(page, "Choose Files", [made_picture(tmp_path)])
    page.get_by_role("button", name="Describe images").click()
    expect(know).to_be_disabled()  # under the collection
    server.release("/analyze")
    expect(know).to_be_enabled()

    server.holding.add("/story/plan")
    page.get_by_role("button", name="Brainstorm story ideas").click()
    expect(know).to_be_disabled()
    server.release("/story/plan")
    page.get_by_role("button", name="Brainstorm again").wait_for()
    expect(know).to_be_enabled()


def test_e4_while_remembering_back_is_greyed_and_a_pasted_picture_isnt_added(server, tmp_path):
    page, expect = server.page, playwright.expect
    photo, pasted = copies(tmp_path, made_picture(tmp_path), 2)
    add_known_person(page, "Anna", [photo])
    server.holding.add("/known-people")
    page.get_by_role("button", name="Remember", exact=True).click()
    expect(page.get_by_role("button", name="Remembering…")).to_be_disabled()
    assert page.get_by_text("Remembering Anna…").is_visible()
    assert page.get_by_role("button", name="Back").is_disabled()
    screen = page.inner_html("#known")
    paste(page, [pasted])
    assert photo_count(page) == 1 and page.inner_html("#known") == screen
    server.release("/known-people")
    page.get_by_role("button", name="Add another person").wait_for()
    assert results(page) == ["✓ Used"]


def test_e5_a_server_error_shows_in_the_couldnt_remember_layout_keeping_the_name_and_photos(server, tmp_path):
    page = server.page
    server.known_reply = (500, {"error": SERVER_ERROR})
    add_known_person(page, "Anna", [made_picture(tmp_path)])
    remember(page, "Try again")
    assert page.locator("#known-message.err").filter(has_text=SERVER_ERROR).is_visible()
    assert page.get_by_label("Name").input_value() == "Anna"
    assert photo_count(page) == 1 and results(page) == [""]  # the error in place of the photos' answers
    assert page.get_by_text("Paste or drop more photos here").is_visible()
