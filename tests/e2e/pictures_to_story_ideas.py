"""
End-to-end tests for the chat, where typed messages are answered, with or
without pictures, what you say becomes your typed message and pictures are
described, in headless Chrome at 1280 px.

- The real test uses the real page, server and models, and watches what the
  page asks to say out loud and to stop (nothing comes out of the speaker).
- The mocked ones mock the server with Playwright's routes: the page is
  rendered from web/index.html, and /analyze, /story/*, /speak, /hush and
  /listen answer from this file. The routes can't fake a stream, so the page's
  EventSource is replaced with one that says what the test tells it to. The
  microphone is a tone the test switches on and off. They need no models and
  no pictures from data/.

Not part of the default `pytest` run (the file name doesn't start with
"test_"). Run the mocked ones anywhere, as CI does on every PR push:

    pytest tests/e2e -o python_files="*.py" -m "not real"

and the real one on the Mac, with the app running:

    python app.py
    pytest tests/e2e/pictures_to_story_ideas.py -m real

Needs `pip install playwright` (it uses the installed Google Chrome). The real
test needs 2 own or public-domain pictures in data/e2e/pictures-to-story-ideas/
(git-ignored: never put them in the repo) and skips without them. E2E_URL
changes the real app's address (http://127.0.0.1:8000). The real test removes
the episodes the app saves for its pictures in memory/episodes/, so each run
describes them with the models; an episode the user already had for one of
them is put back after.
"""
import ast
import base64
import hashlib
import json
import os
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


ANSWER_SECONDS = 120  # a real answer takes a few seconds; more when the language model is cold
PICTURE_SECONDS = 180  # a real reply on a laptop takes about 15 s; more when the models are cold
VIEWPORT = {"width": 1280, "height": 800}


# ---- Browser (the browser itself is in conftest.py) ----

@pytest.fixture
def page(browser):
    """The real page, from the real app."""
    page = browser.new_context(viewport=VIEWPORT).new_page()
    page.goto(URL)
    yield page
    page.context.close()


class Speaker:
    """What the real page asks the speaker to do: what to say, in order, and how many times to stop."""

    def __init__(self, page):
        self.said, self.hushes = [], 0
        page.route("**/speak", self.speak)
        page.route("**/hush", self.hush)

    def speak(self, route):
        self.said.append(json.loads(route.request.post_data)["text"])
        route.fulfill(json={"aloud": True})

    def hush(self, route):
        self.hushes += 1
        route.fulfill(status=204)


@pytest.fixture
def speaker(page):
    """The real page's speaker, faked: nothing comes out of it."""
    return Speaker(page)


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


# The app's /speaking stream: says whether the app is speaking as it's opened, and each time the test changes it.
SPEAKING = """window.speaking = { now: false, tell: () => {} };
window.EventSource = class {
    constructor() {
        speaking.tell = () => this.onmessage({ data: JSON.stringify(speaking.now) });
        setTimeout(speaking.tell);
    }
    close() { speaking.tell = () => {}; }
}"""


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
            speaks=True, max_spoken=_app_constant("MAX_SPOKEN"), max_upload=_app_constant("MAX_UPLOAD"),
            max_message=_app_constant("MAX_MESSAGE"))
        self.replies = self.writes = 0
        self.failing = {}  # characters -> (status, error) for ideas that can't be written
        self.said = []     # what the page asked to say out loud
        self.phrases = 0   # phrases the page sent to be turned into text
        self.noise = False  # whether those phrases are noise, with no words in them
        page.add_init_script(SPEAKING)
        page.route(f"{self.ORIGIN}/**", self.answer)
        page.goto(f"{self.ORIGIN}/")

    def speak(self, speaking):
        """The app starts or stops saying something out loud."""
        self.page.evaluate("(now) => { speaking.now = now; speaking.tell(); }", speaking)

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
        if path == "/listen":
            self.phrases += 1
            return route.fulfill(json={"text": "" if self.noise else f"Phrase {self.phrases}."})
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


# A microphone that hears only a tone, silent until its loudness is set.
MICROPHONE = """navigator.mediaDevices.getUserMedia = async () => {
    const context = new AudioContext(), tone = context.createOscillator(), out = context.createMediaStreamDestination();
    const loudness = context.createGain();
    loudness.gain.value = 0;
    tone.connect(loudness).connect(out);
    tone.start();
    window.microphone = { context, loudness: loudness.gain };
    return out.stream;
}"""


class Microphone:
    def __init__(self, page):
        self.page = page
        page.evaluate(MICROPHONE)

    def hear(self, sound, seconds):
        """Hear a sound, or silence, for `seconds` by the microphone's own clock."""
        until = self.page.evaluate("""([loudness, seconds]) => {
            microphone.loudness.value = loudness;
            return microphone.context.currentTime + seconds;
        }""", [0.5 if sound else 0, seconds])
        self.page.wait_for_function("(until) => microphone.context.currentTime >= until", arg=until)


@pytest.fixture
def microphone(fake):
    return Microphone(fake.page)


def press_talk(page, on):
    """Press Talk, and wait until the microphone is on or off."""
    talk = page.get_by_role("button", name="Talk", exact=True)
    talk.click()
    page.wait_for_function("(on) => document.getElementById('talk').ariaPressed === on", arg=str(on).lower())
    if on:
        page.wait_for_function("() => window.microphone")


def wait_for_message(page, text):
    page.wait_for_function("(text) => document.getElementById('message').value === text", arg=text)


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


def choose(page, control, paths):
    """Click `control` and choose `paths` in the file chooser."""
    with page.expect_file_chooser() as chooser:
        control.click()
    chooser.value.set_files([str(p) for p in paths])


# ---- What the page shows ----

def tiles(page):
    """The pictures in the message box, by file name."""
    return page.eval_on_selector_all("#tiles [data-name], #tiles .name",
                                     "els => els.map((e) => e.dataset.name ?? e.textContent)")


def names(page):
    """The file name shown for each reply's picture, in order."""
    return page.eval_on_selector_all("#replies .reply .sent [data-name], #replies .reply .sent .name",
                                     "els => els.map((e) => e.dataset.name ?? e.textContent)")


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


def send(page, text, paths, timeout):
    """Paste `paths`, type `text`, press Send and wait for the answer. Returns your sent message."""
    paste(page, paths)
    page.get_by_role("textbox", name="Message").fill(text)
    page.get_by_role("button", name="Send", exact=True).click()
    message = page.locator("#replies .mine").last
    assert message.inner_text().strip() == text
    assert message.get_by_role("img").count() == len(paths)
    assert tiles(page) == [] and page.get_by_role("textbox", name="Message").input_value() == ""
    page.wait_for_function("() => !document.getElementById('add-pictures').disabled", timeout=timeout * 1000)
    return message


def said(texts):
    """`texts` as words, however they were cut up to be said."""
    return " ".join(texts).split()


# ---- Core test: real ----

@real
def test_e1_pictures_are_described_in_order_when_asked_by_button_or_message_and_other_messages_get_one_app_reply(
    forget, page, speaker
):
    first, second = PICTURES[:2]
    forget([first, second])

    # Open: the app's one message, none of yours; +, Talk, More, Voice and Send, and no Text switch.
    app_messages, mine = page.locator("#replies > .bubble"), page.locator("#replies .mine")
    assert app_messages.count() == 1 and mine.count() == 0 and page.locator("#replies .sent").count() == 0
    for button in ("+", "Talk", "More", "Voice", "Send"):
        assert page.get_by_role("button", name=button, exact=True).is_visible()
    assert page.get_by_role("button", name="Text", exact=True).count() == 0
    describe = page.get_by_role("button", name="Describe images")
    assert not describe.is_visible()

    # Type a message and Send: it shows on the right, then 1 app reply on the left.
    page.get_by_role("textbox", name="Message").fill("Can you write me a poem?")
    page.get_by_role("button", name="Send", exact=True).click()
    assert mine.count() == 1 and mine.inner_text() == "Can you write me a poem?"
    page.wait_for_function("() => document.querySelectorAll('#replies > .bubble').length === 2",
                           timeout=ANSWER_SECONDS * 1000)
    answer = app_messages.nth(1)
    assert answer.locator(".err").count() == 0 and answer.inner_text().strip()
    message, reply = mine.bounding_box(), answer.bounding_box()
    assert message["x"] + message["width"] > reply["x"] + reply["width"] and reply["x"] < message["x"]
    assert reply["y"] > message["y"]

    # + ▸ Add pictures, choose P1; paste P2: both in the message box, and Describe images shows.
    page.get_by_role("button", name="+", exact=True).click()
    choose(page, page.get_by_role("menuitem", name="Add pictures"), [first])
    paste(page, [second])
    pasted = f"pasted.{second.suffix.lower().lstrip('.').replace('jpg', 'jpeg')}"  # as the page names it
    assert tiles(page) == [first.name, pasted]
    assert describe.is_visible()

    # Voice: the button reads Stop.
    page.get_by_role("button", name="Voice", exact=True).click()
    stop = page.get_by_role("button", name="Stop", exact=True)
    assert stop.is_visible() and stop.inner_text().strip() == "Stop"

    # Describe images: a reply for each picture, in order; their words show, and are what's said.
    describe_chosen(page, 2, 2)
    assert names(page) == [first.name, pasted]
    for n in (0, 1):
        assert errors(page, n) == [] and reply_words(page, n)
    assert said(speaker.said) == said(reply_words(page, 0) + reply_words(page, 1))
    assert tiles(page) == [] and not describe.is_visible()

    # Stop: the button reads Voice, and speaking stops.
    hushes = speaker.hushes
    with page.expect_response("**/hush"):
        stop.click()
    assert page.get_by_role("button", name="Voice", exact=True).is_visible()
    assert speaker.hushes == hushes + 1

    # Send both pictures with a message asking to describe them: one sent message, then the same replies, in order.
    replies = page.locator("#replies .reply")
    sent_before, app_messages_before = mine.count(), app_messages.count()
    described = send(page, "Describe the image", [first, second], 2 * PICTURE_SECONDS)
    assert mine.count() == sent_before + 1 and app_messages.count() == app_messages_before
    assert replies.count() == 4
    for n in (0, 1):
        assert errors(page, n + 2) == [] and reply_words(page, n + 2) == reply_words(page, n)
        assert replies.nth(n + 2).bounding_box()["y"] > described.bounding_box()["y"]

    # Send a picture with a message asking for something else: one sent message, then one app reply, no picture's.
    send(page, "What's the capital of France?", [first], PICTURE_SECONDS)
    assert mine.count() == sent_before + 2
    assert app_messages.count() == app_messages_before + 1 and replies.count() == 4
    assert app_messages.last.locator(".err").count() == 0 and app_messages.last.inner_text().strip()


# ---- Mocked ----

def test_the_start_screen_shows_the_app_name_once_in_the_top_bar(fake):
    page = fake.page
    assert page.get_by_text("Image Recognizer", exact=True).count() == 1
    assert page.locator(".top").get_by_text("Image Recognizer", exact=True).is_visible()


def test_what_the_app_says_out_loud_isnt_typed_into_the_message_and_what_you_say_after_it_is(fake, microphone):
    page = fake.page
    fake.speak(True)
    press_talk(page, on=True)
    microphone.hear(True, 1)
    microphone.hear(False, 1)  # longer than the pause that ends a phrase
    assert fake.phrases == 0
    assert page.get_by_role("textbox", name="Message").input_value() == ""
    assert page.locator("#replies .err").count() == 0

    fake.speak(False)
    microphone.hear(True, 1)
    microphone.hear(False, 1)
    wait_for_message(page, "Phrase 1.")


def test_a_short_word_said_right_after_the_app_stops_speaking_is_typed(fake, microphone):
    page = fake.page
    fake.speak(True)
    press_talk(page, on=True)
    microphone.hear(False, 1)
    fake.speak(False)
    microphone.hear(True, 0.3)
    microphone.hear(False, 1)  # longer than the pause that ends a phrase
    wait_for_message(page, "Phrase 1.")


def test_the_last_of_the_apps_words_heard_just_after_it_stops_speaking_isnt_typed(fake, microphone):
    page = fake.page
    fake.speak(True)
    press_talk(page, on=True)
    microphone.hear(True, 1)
    page.evaluate("""() => {
        microphone.loudness.setValueAtTime(0, microphone.context.currentTime + 0.05);
        speaking.now = false;
        speaking.tell();
    }""")
    microphone.hear(False, 1)  # longer than the pause that ends a phrase
    assert fake.phrases == 0


def test_what_you_say_just_before_the_app_starts_speaking_is_typed_while_it_speaks(fake, microphone):
    page = fake.page
    press_talk(page, on=True)
    microphone.hear(True, 1)
    fake.speak(True)
    microphone.hear(True, 1)
    wait_for_message(page, "Phrase 1.")


def test_what_you_say_after_the_app_hasnt_answered_for_10_seconds_is_typed(fake, microphone):
    page, unanswered = fake.page, []
    press_talk(page, on=True)
    microphone.hear(False, 1)
    page.route("**/*", lambda route: unanswered.append(route))
    microphone.hear(False, 10)
    page.unroute("**/*")
    for route in unanswered:
        fake.answer(route)
    microphone.hear(True, 1)
    microphone.hear(False, 1)  # longer than the pause that ends a phrase
    wait_for_message(page, "Phrase 1.")


def test_the_app_is_asked_nothing_while_talk_is_on_and_you_say_nothing(fake, microphone):
    page, asked = fake.page, []
    press_talk(page, on=True)
    page.on("request", lambda request: asked.append(request.url))
    microphone.hear(False, 2)
    assert asked == []


def test_pressing_talk_again_types_the_phrase_still_being_said(fake, microphone):
    page = fake.page
    press_talk(page, on=True)
    microphone.hear(True, 1)
    press_talk(page, on=False)
    wait_for_message(page, "Phrase 1.")


def test_noise_is_ignored_without_an_error_and_clear_speech_after_it_is_typed(fake, microphone):
    page = fake.page
    fake.noise = True
    press_talk(page, on=True)
    with page.expect_response("**/listen"):
        microphone.hear(True, 1)
        microphone.hear(False, 1)  # longer than the pause that ends a phrase
    fake.noise = False
    microphone.hear(True, 1)
    microphone.hear(False, 1)
    wait_for_message(page, "Phrase 2.")
    assert page.locator("#replies .err").count() == 0


@pytest.mark.parametrize("failure", ["the server can't be reached", "the speech model fails"])
def test_a_phrase_that_cant_be_turned_into_text_shows_an_error(fake, microphone, failure):
    page = fake.page
    page.route("**/listen", lambda route: route.abort() if failure == "the server can't be reached"
               else route.fulfill(status=500, json={"error": "Something went wrong on the server."}))
    press_talk(page, on=True)
    microphone.hear(True, 1)
    microphone.hear(False, 1)  # longer than the pause that ends a phrase
    page.locator("#replies .err", has_text="I couldn't turn what you said into text.").wait_for()
    assert page.get_by_role("textbox", name="Message").input_value() == ""
