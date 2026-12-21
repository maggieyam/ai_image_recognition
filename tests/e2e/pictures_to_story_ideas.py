"""
End-to-end tests for choosing pictures, their replies and story ideas (#19,
tests designed in #25), in headless Chrome at 1280 px.

- E1 uses the real page, server and models, and watches what the page asks to
  say out loud (nothing comes out of the speaker).
- E7, E8 and E19 mock the server with Playwright's routes: the page is rendered
  from web/index.html, and /analyze, /story/*, /speak, /speaking and /hush
  answer from this file. They need no models and no pictures from data/.
- E6 (each screen matches its wireframe in #19) is a manual check.

Not part of the default `pytest` run (the file name doesn't start with
"test_"). Run the mocked ones anywhere, as CI does on every PR push:

    pytest tests/e2e -o python_files="*.py" -m "not real"

and E1 (marked real) on the Mac, with the app running:

    python app.py
    pytest tests/e2e/pictures_to_story_ideas.py -m real

Needs `pip install playwright` (it uses the installed Google Chrome). E1 needs
2 own or public-domain pictures in data/e2e/pictures-to-story-ideas/ (git-ignored: never
put them in the repo) and skips without them. Copies and the text file are made
in a temporary folder. E2E_URL changes the real app's address
(http://127.0.0.1:8000). E1 removes the episodes the app saves for its pictures
in memory/episodes/, so each run describes them with the models; an episode the
user already had for one of them is put back after.
"""
import ast
import base64
import hashlib
import json
import os
import shutil
from pathlib import Path

import pytest

from brain.memory.remember import EPISODES

pytest.importorskip("playwright.sync_api")  # skips this file without Playwright

REPO = Path(__file__).resolve().parents[2]
URL = os.environ.get("E2E_URL", "http://127.0.0.1:8000")
FOLDER = REPO / "data" / "e2e" / "pictures-to-story-ideas"
PICTURES = sorted(p for p in FOLDER.glob("*") if p.suffix.lower() in {".jpg", ".jpeg", ".png", ".webp"}) \
    if FOLDER.is_dir() else []


def real(test):
    """A test of the real app, with its models and pictures. CI leaves it out with -m "not real"."""
    return pytest.mark.real(pytest.mark.skipif(len(PICTURES) < 2, reason=f"needs 2 pictures in {FOLDER}")(test))


CANT_SEE = "I can't recognize this picture, so it won't inspire a story."
PICTURE_SECONDS = 180  # a real reply on a laptop takes about 15 s; more when the models are cold
IDEA_SECONDS = 300
VIEWPORT = {"width": 1280, "height": 800}


# ---- Browser (the browser itself is in conftest.py) ----

@pytest.fixture
def page(browser):
    """The real page, from the real app."""
    page = browser.new_context(viewport=VIEWPORT).new_page()
    page.goto(URL)
    yield page
    page.context.close()


@pytest.fixture
def heard(page):
    """What the real page asks to say out loud, in order. Nothing comes out of the speaker."""
    said = []

    def speak(route):
        said.append(json.loads(route.request.post_data)["text"])
        route.fulfill(json={"aloud": True})

    page.route("**/speak", speak)
    page.route("**/speaking", lambda route: route.fulfill(json={"speaking": False}))
    page.route("**/hush", lambda route: route.fulfill(status=204))
    return said


# ---- The real app's memory ----

@pytest.fixture
def forget():
    """
    forget(paths): the real app has no episode for these files while the test
    runs, so it describes them with its models. After the test, the episodes it
    saved for them are removed, and any the user had are put back. Other
    episodes are never touched.
    """
    kept, files = {}, set()

    def forget(paths):
        for path in paths:
            file = EPISODES / f"{hashlib.sha256(Path(path).read_bytes()).hexdigest()}.json"
            if file not in files and file.exists():
                kept[file] = file.read_bytes()
                file.unlink()
            files.add(file)

    yield forget
    for file in files:
        file.unlink(missing_ok=True)
    for file, episode in kept.items():
        file.write_bytes(episode)


# ---- The mocked server ----

def _app_constant(name):
    """A number app.py sets, e.g. MAX_UPLOAD = 16 * 1024 * 1024, read without loading the models."""
    for node in ast.parse((REPO / "app.py").read_text()).body:
        if isinstance(node, ast.Assign) and getattr(node.targets[0], "id", None) == name:
            return eval(compile(ast.Expression(node.value), "app.py", "eval"), {"__builtins__": {}})
    raise LookupError(name)


class FakeServer:
    """
    Answers the page's requests in place of app.py: the page as app.py renders
    it (with a speaker), a reply per picture, and story ideas, each story with
    its own title ("Story 1", "Story 2", ...).
    """

    ORIGIN = "http://127.0.0.1:9"  # never reached: every request is answered here

    def __init__(self, page):
        import jinja2

        self.page = page
        self.html = jinja2.Environment(loader=jinja2.FileSystemLoader(REPO / "web")).get_template("index.html").render(
            speaks=True, max_spoken=_app_constant("MAX_SPOKEN"), max_upload=_app_constant("MAX_UPLOAD"))
        self.replies = self.writes = 0
        self.failing = {}  # characters -> (status, error) for ideas that can't be written
        self.said = []     # what the page asked to say out loud
        page.route(f"{self.ORIGIN}/**", self.answer)
        page.goto(f"{self.ORIGIN}/")

    def answer(self, route):
        path = route.request.url[len(self.ORIGIN):]
        if path == "/":
            return route.fulfill(content_type="text/html", body=self.html)
        if path == "/analyze":
            return self.analyze(route)
        if path == "/story/plan":
            count = int(self._field(route, "count"))
            ideas = [{"idea": {"genre": "mystery", "characters": f"idea {n}"}} for n in range(count)]
            return route.fulfill(json={"options": {"genre": ["mystery"]}, "rejected": {}, "ideas": ideas, "spares": []})
        if path == "/story/write":
            characters = json.loads(route.request.post_data)["idea"]["characters"]
            if characters in self.failing:
                status, error = self.failing[characters]
                return route.fulfill(status=status, json={"error": error})
            self.writes += 1
            story = {"title": f"Story {self.writes}", "characters": [{"name": "Ines", "about": "a baker"}],
                     "premise": "P.", "want": "W.", "obstacle": "O.", "storyline": "S.", "first_line": "F."}
            return route.fulfill(json={"story": story})
        if path == "/speak":
            self.said.append(json.loads(route.request.post_data)["text"])
            return route.fulfill(json={"aloud": True})
        if path == "/speaking":
            return route.fulfill(json={"speaking": False})
        if path == "/hush":
            return route.fulfill(status=204)
        return route.fulfill(status=404, json={"error": "Not found."})

    @staticmethod
    def _field(route, name):
        body = (route.request.post_data_buffer or b"").decode("latin-1")
        return body.split(f'name="{name}"\r\n\r\n', 1)[1].split("\r\n", 1)[0]

    def analyze(self, route):
        self.replies += 1
        n = self.replies
        events = [
            {"caption": f"Picture {n}.", "description": f"The image shows picture {n}."},
            {"saw": f"I saw picture {n}."},
            {"characters": []},
            {"status": "Letting it sink in…", "for": "i_feel"},
            {"i_feel": f"It makes me feel peaceful about picture {n}."},
            {"moods": [{"mood": "peaceful", "score": 0.5}, {"mood": "cozy", "score": 0.3}]},
            {"story_intention": "I'd love to write you a story. Which genre would you like?"},
            {"genres": ["mystery", "comedy", "adventure"]},
            {"done": True},
        ]
        route.fulfill(content_type="application/x-ndjson", body="".join(json.dumps(e) + "\n" for e in events))


@pytest.fixture
def fake(browser):
    page = browser.new_context(viewport=VIEWPORT).new_page()
    server = FakeServer(page)
    yield server
    page.context.close()


def made_picture(folder, width=64):
    """A small picture, made for the test, `width` pixels wide."""
    from PIL import Image

    path = folder / f"made-{width}.png"
    Image.new("RGB", (width, 48), (40, 90, 200)).save(path)
    return path


def copies(folder, picture, count, name="copy"):
    """`count` copies of `picture`, each with its own name."""
    paths = []
    for n in range(count):
        path = folder / f"{name}-{n + 1}{picture.suffix}"
        shutil.copy(picture, path)
        paths.append(path)
    return paths


# ---- Ways in ----

def _files_js(paths):
    kinds = {".png": "image/png", ".webp": "image/webp", ".txt": "text/plain"}
    return [[base64.b64encode(Path(p).read_bytes()).decode(), Path(p).name,
             kinds.get(Path(p).suffix.lower(), "image/jpeg")] for p in paths]


_TRANSFER = """(files) => {
    const dt = new DataTransfer();
    for (const [b64, name, type] of files) {
        dt.items.add(new File([Uint8Array.from(atob(b64), (c) => c.charCodeAt(0))], name, { type }));
    }
    return dt;
}"""


def paste(page, paths):
    page.evaluate(f"""(files) => {{
        const dt = ({_TRANSFER})(files);
        document.dispatchEvent(new ClipboardEvent("paste", {{ clipboardData: dt, bubbles: true, cancelable: true }}));
    }}""", _files_js(paths))


def drop(page, paths):
    """Drop onto the paste area on the start screen, or anywhere on the page after."""
    page.evaluate(f"""(files) => {{
        const dt = ({_TRANSFER})(files);
        const box = document.getElementById("drop");
        const target = box.checkVisibility() ? box : document.body;
        target.dispatchEvent(new DragEvent("drop", {{ dataTransfer: dt, bubbles: true, cancelable: true }}));
    }}""", _files_js(paths))


def choose(page, button, paths):
    """Click `button` (its visible name) and choose `paths` in the file chooser."""
    with page.expect_file_chooser() as chooser:
        page.get_by_role("button", name=button, exact=True).click()
    chooser.value.set_files([str(p) for p in paths])


# ---- What the page shows ----

def tiles(page):
    """The pictures chosen on screen 2, by file name."""
    return page.eval_on_selector_all("#tiles [data-name], #tiles .name",
                                     "els => els.map((e) => e.dataset.name ?? e.textContent)")


def tile_widths(page):
    """The pictures chosen on screen 2, by width: pasted ones all have the same name."""
    page.wait_for_function("() => [...document.querySelectorAll('#tiles img')].every((i) => i.complete)")
    return page.eval_on_selector_all("#tiles img", "els => els.map((e) => e.naturalWidth)")


def names(page):
    """The file name shown for each reply's picture, in order."""
    return page.eval_on_selector_all("#replies .sent [data-name], #replies .sent .name",
                                     "els => els.map((e) => e.dataset.name ?? e.textContent)")


def with_choices(page):
    """For each reply, whether it shows mood and genre choices."""
    return page.eval_on_selector_all(
        "#replies .reply", "els => els.map((r) => r.querySelector('.choices').checkVisibility()"
        " && r.querySelectorAll('[data-mood]').length > 0 && r.querySelectorAll('[data-genre]').length > 0)")


def reply_words(page, n):
    """The words of reply `n` (from 0), as shown."""
    return [w for w in page.locator("#replies .reply").nth(n).locator(".say:not([hidden])").all_inner_texts() if w]


def errors(page, n):
    """The error lines in reply `n`'s first bubble."""
    return page.locator("#replies .reply").nth(n).locator(".bubble").first.locator(".err").all_inner_texts()


def describe_chosen(page, replies, count, timeout=PICTURE_SECONDS):
    """Click Describe images and wait until there are `replies` replies and describing is done."""
    page.get_by_role("button", name="Describe images").click()
    page.wait_for_function(
        f"() => document.querySelectorAll('#replies .reply').length === {replies}"
        " && !document.getElementById('add-pictures').disabled",
        timeout=timeout * 1000 * count)


def brainstorm(page, count=3, timeout=IDEA_SECONDS):
    page.get_by_label("Number of ideas").select_option(str(count))
    page.get_by_role("button", name="Brainstorm story ideas").click()
    page.get_by_role("button", name="Brainstorm again").wait_for(timeout=timeout * 1000 * count)


def watch_tabs(page):
    """From now on, record each idea tab's statuses, in order, in window.statuses."""
    page.evaluate("""() => {
        window.statuses = {};
        new MutationObserver((records) => {
            for (const r of records) {
                const tab = r.target.closest?.('[role=tab]');
                if (!tab || !r.target.classList.contains('status')) continue;
                const seen = (window.statuses[tab.textContent.split(/Waiting|Writing|Ready/)[0].trim()] ??= []);
                for (const node of [...r.removedNodes, ...r.addedNodes]) {
                    if (node.data && seen.at(-1) !== node.data) seen.push(node.data);
                }
            }
        }).observe(document.getElementById('tabs'), { childList: true, subtree: true });
    }""")


def said(heard):
    """What was said, as words, however it was cut up to be said."""
    return " ".join(heard).split()


# ---- Core test: real ----

@real
def test_e1_one_collection_start_to_end(forget, page, heard, tmp_path):
    again, added, fresh = copies(tmp_path, PICTURES[0], 3)
    notes = tmp_path / "notes.txt"
    notes.write_text("not a picture")
    forget([*PICTURES[:2], notes])  # the copies are PICTURES[0]'s bytes, so its id

    # Start: only the intro, the paste area and Choose Files.
    assert page.locator("#start").is_visible()
    assert not page.locator("#pick").is_visible() and not page.locator("#chat").is_visible()
    for words in ["Upload or paste one or more images and get a short description of each.",
                  "Paste or drop your pictures here"]:
        assert page.locator("#start").get_by_text(words).is_visible()
    assert page.get_by_role("button", name="Choose Files").is_visible()

    # Paste 1: one picture, and no collection to add to yet.
    paste(page, [PICTURES[0]])
    pasted = f"pasted.{PICTURES[0].suffix.lower().lstrip('.').replace('jpg', 'jpeg')}"  # as the page names it
    assert page.locator("#pick").is_visible() and tiles(page) == [pasted]
    assert not page.get_by_role("radio", name="Add to collection").is_visible()

    # Drop 1, remove 1, + Add more: 1 picture and a text file.
    drop(page, [PICTURES[1]])
    assert tiles(page) == [pasted, PICTURES[1].name]
    page.get_by_role("button", name="Remove picture 1").click()
    assert tiles(page) == [PICTURES[1].name]
    choose(page, "+ Add more", [again, notes])
    assert tiles(page) == [PICTURES[1].name, again.name, notes.name]

    # Describe: 2 replies in order, then the text file's error; choices on the last picture's reply.
    describe_chosen(page, 3, 3)
    assert names(page) == [PICTURES[1].name, again.name, notes.name]
    for n in (0, 1):
        assert errors(page, n) == [] and reply_words(page, n)
    error = errors(page, 2)
    assert error[0] == CANT_SEE and len(error) == 2 and error[1]  # with the server's reason
    assert with_choices(page) == [False, True, False]

    # Brainstorm 3: 3 tabs, each Waiting… → Writing… → Ready, beside the messages.
    watch_tabs(page)
    brainstorm(page, 3)
    assert page.get_by_role("tab").count() == 3
    assert page.evaluate("window.statuses") == {f"Idea {n}": ["Waiting…", "Writing…", "Ready"] for n in (1, 2, 3)}
    assert page.locator("#ideas").is_visible() and page.locator("#replies").is_visible()
    ideas = page.inner_text("#ideas")

    # Voice on, add 1 to the collection: only the new reply is said; it's last; the ideas stay.
    page.get_by_role("button", name="Voice").click()
    assert heard == []  # nothing from before
    choose(page, "+ Add pictures", [added])
    assert page.get_by_role("radio", name="Add to collection").is_checked()
    describe_chosen(page, 4, 1)
    assert names(page) == [PICTURES[1].name, again.name, notes.name, added.name]
    assert said(heard) == said(reply_words(page, 3))
    assert page.get_by_role("tab").count() == 3 and page.inner_text("#ideas") == ideas

    # Add 1 to a new collection: only the new reply, and no ideas.
    before = len(heard)
    choose(page, "+ Add pictures", [fresh])
    page.get_by_role("radio", name="Start a new collection").check()
    describe_chosen(page, 1, 1)
    assert names(page) == [fresh.name] and page.locator("#shelf .thumb").count() == 1
    assert said(heard[before:]) == said(reply_words(page, 0))
    assert not page.locator("#ideas").is_visible() and page.get_by_role("tab").count() == 0
    assert page.get_by_text("Say it again").count() == 0


# ---- Edge cases: mocked ----

@pytest.mark.parametrize("way", ["choose", "drop", "paste"])
def test_e7_six_at_once_keeps_the_first_5(fake, tmp_path, way):
    page, six = fake.page, [made_picture(tmp_path, width) for width in range(61, 67)]
    if way == "choose":
        choose(page, "Choose Files", six)
    else:
        {"drop": drop, "paste": paste}[way](page, six)
    assert tile_widths(page) == [61, 62, 63, 64, 65]
    assert page.get_by_text("You can add up to 5 pictures at a time.").is_visible()
    assert page.get_by_role("button", name="+ Add more").count() == 0


def test_e8_back(fake, tmp_path):
    page = fake.page
    first, second, third = copies(tmp_path, made_picture(tmp_path), 3)
    # The first time: back to the start screen.
    choose(page, "Choose Files", [first])
    page.get_by_role("button", name="Back").click()
    assert page.locator("#start").is_visible() and not page.locator("#pick").is_visible()
    # Later: back to the collection, unchanged.
    choose(page, "Choose Files", [first])
    describe_chosen(page, 1, 1)
    before = page.inner_html("#replies")
    choose(page, "+ Add pictures", [second, third])
    assert tiles(page) == [second.name, third.name]
    page.get_by_role("button", name="Back").click()
    assert page.locator("#chat").is_visible() and page.inner_html("#replies") == before
    assert page.locator("#shelf .thumb").count() == 1


def test_while_choosing_a_smaller_paste_box_shows(fake, tmp_path):
    page, title = fake.page, "Paste or drop your pictures here"
    start_box = page.locator("#start .drop", has=page.get_by_text(title)).bounding_box()
    choose(page, "Choose Files", [made_picture(tmp_path)])
    box = page.locator("#pick .drop", has=page.get_by_text(title))
    assert box.is_visible()
    assert box.get_by_text("Copy a picture and press Ctrl+V (Cmd+V on a Mac), or drag pictures onto this box.").is_visible()
    assert box.bounding_box()["height"] < start_box["height"]


def test_after_describing_a_smaller_paste_box_shows(fake, tmp_path):
    page, title = fake.page, "Paste or drop your pictures here"
    start_box = page.locator("#start .drop", has=page.get_by_text(title)).bounding_box()
    choose(page, "Choose Files", [made_picture(tmp_path)])
    describe_chosen(page, 1, 1)
    box = page.locator("#chat .drop", has=page.get_by_text(title))
    assert box.is_visible()
    assert box.get_by_text("Copy a picture and press Ctrl+V (Cmd+V on a Mac), or drag pictures onto this box.").is_visible()
    assert box.bounding_box()["height"] < start_box["height"]


def test_in_a_short_window_choosing_pictures_scrolls_from_the_first_picture_to_describe(fake, tmp_path):
    page = fake.page
    page.set_viewport_size({"width": 600, "height": 640})  # the tiles wrap two to a row
    choose(page, "Choose Files", copies(tmp_path, made_picture(tmp_path), 5))
    below_top_bar = page.locator(".top").bounding_box()["height"]
    first = page.locator("#tiles .tile").first
    ends = [page.get_by_role("button", name="Back"), page.get_by_role("button", name="Describe images")]

    def in_window(locator):
        box = locator.bounding_box()
        return box["y"] >= below_top_bar and box["y"] + box["height"] <= 640

    def scroll_until(dy, locators):
        """Scroll the wheel over the screen by `dy` until every one of `locators` is fully in the window."""
        page.mouse.move(300, 400)
        for _ in range(10):
            page.mouse.wheel(0, dy)
            page.evaluate("() => new Promise((done) => requestAnimationFrame(() => requestAnimationFrame(done)))")
            if all(in_window(locator) for locator in locators):
                return True
        return False

    assert scroll_until(400, ends), "Back and Describe images can't be scrolled into the window"
    assert scroll_until(-400, [first]), "the first picture can't be scrolled into the window"


def test_in_a_short_window_the_start_screen_scrolls_from_its_first_line_to_add_a_known_person(fake):
    page = fake.page
    page.set_viewport_size({"width": 1280, "height": 450})
    below_top_bar = page.locator(".top").bounding_box()["height"]
    first = page.locator("#start > *").first
    last = page.get_by_role("button", name="Add a known person")

    def in_window(locator):
        box = locator.bounding_box()
        return box["y"] >= below_top_bar and box["y"] + box["height"] <= 450

    def scroll_until(dy, locator):
        """Scroll the wheel over the screen by `dy` until `locator` is fully in the window."""
        page.mouse.move(640, 300)
        for _ in range(10):
            page.mouse.wheel(0, dy)
            page.evaluate("() => new Promise((done) => requestAnimationFrame(() => requestAnimationFrame(done)))")
            if in_window(locator):
                return True
        return False

    assert in_window(first), "the start screen's first line is not below the top bar"
    assert scroll_until(400, last), "Add a known person can't be scrolled into the window"
    assert scroll_until(-400, first), "the start screen's first line can't be scrolled into the window"


def test_the_start_screen_shows_the_app_name_once_in_the_top_bar(fake):
    page = fake.page
    assert page.get_by_text("Image Recognizer", exact=True).count() == 1
    assert page.locator(".top").get_by_text("Image Recognizer", exact=True).is_visible()


def test_e19_brainstorm_again_after_adding_a_picture_replaces_the_ideas(fake, tmp_path):
    page = fake.page
    first, second = copies(tmp_path, made_picture(tmp_path), 2)
    choose(page, "Choose Files", [first])
    describe_chosen(page, 1, 1)
    brainstorm(page, 3)
    assert page.get_by_role("tab").count() == 3
    choose(page, "+ Add pictures", [second])
    describe_chosen(page, 2, 1)
    assert page.get_by_role("tab").count() == 3  # adding keeps the ideas
    brainstorm(page, 2)
    assert [t.split()[:2] for t in page.get_by_role("tab").all_inner_texts()] == [["Idea", "1"], ["Idea", "2"]]
    assert page.locator("#panels h2").all_text_contents() == ["Story 4", "Story 5"]  # only the new ideas


# ---- Checks for the fix list (not in #25) ----

def test_an_idea_that_fails_to_write_keeps_its_tab_with_the_error_and_says_it(fake, tmp_path):
    # As on master: a failed idea's error stays in its place, and Voice says it.
    page, busy = fake.page, "Busy writing another story. Please try again in a moment."
    fake.failing = {"idea 1": (503, busy)}  # idea 2
    page.get_by_role("button", name="Voice").click()
    choose(page, "Choose Files", [made_picture(tmp_path)])
    describe_chosen(page, 1, 1)
    brainstorm(page, 3)
    tabs = page.get_by_role("tab")
    assert [" ".join(t.split()) for t in tabs.all_inner_texts()] == ["Idea 1 Ready", "Idea 2 Failed", "Idea 3 Ready"]
    tabs.nth(1).click()
    panel = page.get_by_role("tabpanel")
    assert panel.locator(".err").all_inner_texts() == [busy]
    assert panel.locator(".tag").inner_text() == "mystery · idea 1"  # what the idea was
    assert busy in fake.said


def test_a_file_name_with_quotes_stays_a_name(fake, tmp_path):
    # A name can't add attributes to the picture: not on screen 2, in the reply, or on the shelf.
    page, name = fake.page, 'x" onload="window.hit=1" y=\'z\' <b>&amp;.png'
    picture = tmp_path / "quoted.png"
    shutil.copy(made_picture(tmp_path), picture)
    page.evaluate(f"""(files) => {{
        const dt = ({_TRANSFER})(files);
        document.getElementById("drop").dispatchEvent(new DragEvent("drop", {{ dataTransfer: dt, bubbles: true, cancelable: true }}));
    }}""", [[_files_js([picture])[0][0], name, "image/png"]])
    assert tiles(page) == [name]
    describe_chosen(page, 1, 1)
    assert names(page) == [name]
    shown = page.eval_on_selector_all(
        "img[data-name]", "els => els.map((e) => [e.dataset.name, e.getAttributeNames().sort().join(' ')])")
    assert len(shown) >= 2 and all(s == [name, "alt data-name src"] for s in shown), shown
    assert page.evaluate("() => window.hit") is None
