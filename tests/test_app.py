import io
import json
import sys

import pytest
from PIL import Image

import brain.brain
from brain.brain import Busy


class FakeBrain:
    """Stands in for the brain, so the web server is tested without any model."""

    def __init__(self, mouth=None, voice=None, language_model=None):
        self.perceived, self.fails, self.busy = [], False, False
        self.mouth, self.voice, self.said_aloud, self.hushed = mouth, voice, [], 0
        self.language_model = language_model

    def perceive(self, **stimulus):
        self.perceived.append(stimulus)
        yield {"caption": "A grey cat.", "description": "The image shows a grey cat."}
        if self.fails:
            raise RuntimeError("a model crashed")
        yield {"saw": "I saw a grey cat."}

    def write_story(self, description, mood, idea):
        if self.busy:
            raise Busy
        return {"title": f"{mood} {idea['genre']}"}

    def say_aloud(self, text):
        if self.mouth:
            self.said_aloud.append(text)
        return bool(self.mouth)

    def talking(self):
        return bool(self.said_aloud) and not self.hushed

    def hush(self):
        self.hushed += 1


@pytest.fixture
def web(monkeypatch):
    """app.py, started with a FakeBrain in place of the real one."""
    monkeypatch.setattr(brain.brain, "Brain", FakeBrain)
    sys.modules.pop("app", None)
    import app

    yield app
    sys.modules.pop("app", None)


def picture():
    file = io.BytesIO()
    Image.new("RGB", (40, 30), "grey").save(file, "PNG")
    file.seek(0)
    return file


def analyze(web, file, name="cat.png"):
    response = web.app.test_client().post("/analyze", data={"file": (file, name)})
    lines = [json.loads(line) for line in response.get_data(as_text=True).splitlines() if line]
    return response, lines


def test_the_brain_gets_the_picture_and_the_page_gets_what_it_makes_of_it_then_done(web):
    response, lines = analyze(web, picture())
    assert response.status_code == 200 and response.mimetype == "application/x-ndjson"
    assert lines == [
        {"caption": "A grey cat.", "description": "The image shows a grey cat."},
        {"saw": "I saw a grey cat."},
        {"done": True},
    ]
    (stimulus,) = web.brain.perceived
    assert stimulus["image"].size == (40, 30) and stimulus["image"].mode == "RGB"
    assert stimulus["looking_at"]  # the page says what it is; the brain can't tell by looking


def test_a_file_that_isnt_a_picture_never_reaches_the_brain(web):
    response, lines = analyze(web, io.BytesIO(b"not a picture"), name="notes.txt")
    assert response.status_code == 400 and lines == [{"error": "That file isn't a readable image."}]
    assert web.brain.perceived == []


def test_a_failure_partway_ends_the_stream_with_an_error_not_done(web):
    web.brain.fails = True
    response, lines = analyze(web, picture())
    assert response.status_code == 200  # streaming had started
    assert "caption" in lines[0] and "error" in lines[-1] and {"done": True} not in lines


def test_the_page_is_told_when_the_brain_is_busy_with_another_story(web):
    web.brain.busy = True
    token = web.signer.dumps({"description": "A grey cat.", "mood": "cozy", "idea": {"genre": "comedy"}})
    busy = web.app.test_client().post("/story/write", json={"token": token})
    assert busy.status_code == 503 and "busy" in busy.get_json()["error"]


def test_served_to_others_the_app_has_no_mouth_unless_its_asked_to_speak(web):
    assert web.brain.mouth is None
    page = web.app.test_client().get("/").get_data(as_text=True)
    assert 'id="voice"' not in page and 'id="text"' not in page  # nothing to choose: it's all text
    assert web.app.test_client().get("/speaking").get_json() == {"speaking": False}
    spoke = web.app.test_client().post("/speak", json={"text": "I saw a grey cat."})
    assert spoke.get_json() == {"aloud": False}


def test_asked_to_speak_on_a_machine_with_a_speaker_the_page_offers_it(monkeypatch):
    from effectors import mouth

    monkeypatch.setenv("SPEAK_ALOUD", "1")
    monkeypatch.setenv("VOICE", "piper")
    monkeypatch.setattr(mouth, "find", lambda: "a mouth")
    monkeypatch.setattr(brain.brain, "Brain", FakeBrain)
    sys.modules.pop("app", None)
    import app

    try:
        assert app.brain.mouth == "a mouth" and app.brain.voice == "piper"  # the voice asked for with VOICE
        page = app.app.test_client().get("/").get_data(as_text=True)
        assert 'id="text" aria-pressed="true"' in page and 'id="voice" aria-pressed="false"' in page
        assert f"MAX_SPOKEN = {app.MAX_SPOKEN};" in page  # so it can split what's longer
    finally:
        sys.modules.pop("app", None)


def test_the_page_is_given_the_upload_limit_so_it_never_sends_a_bigger_file(web):
    page = web.app.test_client().get("/").get_data(as_text=True)
    assert f"MAX_UPLOAD = {16 * 1024 * 1024};" in page
    assert web.app.config["MAX_CONTENT_LENGTH"] == 16 * 1024 * 1024  # the server's own limit is the same


def test_a_file_over_the_upload_limit_is_refused_with_its_reason(web):
    big = io.BytesIO(b"x" * (16 * 1024 * 1024 + 1))
    response = web.app.test_client().post("/analyze", data={"file": (big, "junk.bin")})
    assert response.status_code == 413 and response.get_json() == {"error": "That file is too large (16MB max)."}
    assert web.brain.perceived == []


def test_a_minute_of_pictures_can_be_said_out_loud_but_not_more(web):
    # Each reply is said in up to 4 requests: 10 pictures a minute need 40, plus the ideas.
    web.brain.mouth = "a mouth"
    client = web.app.test_client()
    said = [client.post("/speak", json={"text": f"Line {n}."}).status_code for n in range(61)]
    assert said[:60] == [200] * 60 and said[60] == 429
    assert len(web.brain.said_aloud) == 60


def test_what_the_user_asks_to_hear_is_said_out_loud_and_a_hush_stops_it(web):
    web.brain.mouth = "a mouth"
    client = web.app.test_client()
    spoke = client.post("/speak", json={"text": " I saw a grey cat. "})
    assert spoke.get_json() == {"aloud": True} and web.brain.said_aloud == ["I saw a grey cat."]
    assert client.get("/speaking").get_json() == {"speaking": True}
    assert client.post("/hush").status_code == 204 and web.brain.hushed == 1
    assert client.get("/speaking").get_json() == {"speaking": False}


@pytest.mark.parametrize("text", [None, "", "   ", 7, "a" * 1001])
def test_nothing_or_too_much_is_never_said_out_loud(web, text):
    web.brain.mouth = "a mouth"
    spoke = web.app.test_client().post("/speak", json={"text": text})
    assert spoke.status_code == 400 and web.brain.said_aloud == []


def test_the_language_model_is_chosen_with_language_model(monkeypatch):
    monkeypatch.setenv("LANGUAGE_MODEL", "qwen-1.5b")
    monkeypatch.setattr(brain.brain, "Brain", FakeBrain)
    sys.modules.pop("app", None)
    import app

    try:
        assert app.brain.language_model == "qwen-1.5b"
    finally:
        sys.modules.pop("app", None)
