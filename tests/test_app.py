import io
import json
import sys
import wave

import pytest
from PIL import Image

import brain.brain
from brain.brain import Busy


class FakeBrain:
    """Stands in for the brain, so the web server is tested without any model."""

    def __init__(self, mouth=None, voice=None, language_model=None):
        self.perceived, self.fails, self.busy, self.written = [], False, False, []
        self.mouth, self.voice, self.said_aloud, self.hushed = mouth, voice, [], 0
        self.language_model = language_model
        self.taught, self.memory_fails = [], False
        self.asked, self.chat_busy = [], False
        self.answered = {"reply": "I describe pictures: add one with the + button."}
        self.heard, self.words = [], "Describe my picture."

    def remember_person(self, name, images):
        if self.memory_fails:
            raise OSError("the memory file can't be read")
        self.taught.append((name, images))
        return [{"used": True} if image is not None else {"used": False, "why": "No face found"} for image in images]

    def perceive(self, **stimulus):
        self.perceived.append(stimulus)
        yield {"caption": "A grey cat.", "description": "The image shows a grey cat."}
        if self.fails:
            raise RuntimeError("a model crashed")
        yield {"saw": "I saw a grey cat."}

    def answer(self, text, pictures):
        if self.chat_busy:
            raise Busy
        self.asked.append((text, pictures))
        return self.answered

    def hear(self, samples, rate):
        self.heard.append((samples, rate))
        return self.words

    def plan_stories(self, image, description, mood, count, genre=None):
        ideas = [{"genre": genre or "comedy", "characters": f"friends {n}"} for n in range(2 * count)]
        return {"options": {}, "rejected": {}, "ideas": ideas[:count], "spares": ideas[count:]}

    def write_story(self, description, mood, idea):
        if self.busy:
            raise Busy
        self.written.append((description, mood, idea))
        return {"title": f"{mood} {idea['genre']}"}

    def say_aloud(self, text):
        if self.mouth:
            self.said_aloud.append(text)
        return bool(self.mouth)

    def talking_changes(self, every):
        yield from (False, True, None, False)

    def hush(self):
        self.hushed += 1


@pytest.fixture(autouse=True)
def no_speaker(monkeypatch):
    """The computer running the tests has no speaker, unless a test gives it one."""
    from effectors import mouth

    monkeypatch.setattr(mouth, "find", lambda: None)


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


# A picture's id, as the page gives it: the SHA-256 of its file.
PICTURE_ID = "9f86d081884c7d659a2feaa0c55ad015a3bf4f1b2b0b822cd15d6c15b0f00a08"


def analyze(web, file, name="cat.png", picture_id=PICTURE_ID):
    data = {"file": (file, name)} if picture_id is None else {"file": (file, name), "id": picture_id}
    response = web.app.test_client().post("/analyze", data=data)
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
    assert stimulus["picture_id"] == PICTURE_ID  # what the brain remembers it under


def test_a_file_that_isnt_a_picture_never_reaches_the_brain(web):
    response, lines = analyze(web, io.BytesIO(b"not a picture"), name="notes.txt")
    assert response.status_code == 400 and lines == [{"error": "That file isn't a readable image."}]
    assert web.brain.perceived == []


@pytest.mark.parametrize("picture_id", [
    None,  # missing
    "",
    "9f86d081884c7d659a2feaa0c55ad015",  # too short
    PICTURE_ID.upper(),
    PICTURE_ID[:-1] + "g",
    "../" + PICTURE_ID[3:],  # a path, not a file name
    PICTURE_ID + "\n",
])
def test_a_picture_without_a_well_formed_id_never_reaches_the_brain(web, picture_id):
    response, lines = analyze(web, picture(), picture_id=picture_id)
    assert response.status_code == 400 and len(lines) == 1 and lines[0]["error"]
    assert web.brain.perceived == []


def test_a_failure_partway_ends_the_stream_with_an_error_not_done(web):
    web.brain.fails = True
    response, lines = analyze(web, picture())
    assert response.status_code == 200  # streaming had started
    assert "caption" in lines[0] and "error" in lines[-1] and {"done": True} not in lines


IDEA = {"genre": "comedy", "characters": "two friends"}


def test_planned_ideas_come_as_plain_data_to_send_back(web):
    planned = web.app.test_client().post("/story/plan", data={
        "file": (picture(), "cat.png"), "description": "A grey cat.", "mood": "cozy", "count": "2"})
    assert planned.status_code == 200
    body = planned.get_json()
    assert body["ideas"] == [{"idea": {"genre": "comedy", "characters": f"friends {n}"}} for n in range(2)]
    assert body["spares"] == [{"idea": {"genre": "comedy", "characters": f"friends {n}"}} for n in range(2, 4)]


def test_an_idea_sent_back_is_written(web):
    wrote = web.app.test_client().post(
        "/story/write", json={"description": " A grey cat. ", "mood": "cozy", "idea": IDEA})
    assert wrote.status_code == 200 and wrote.get_json() == {"story": {"title": "cozy comedy"}}
    assert web.brain.written == [("A grey cat.", "cozy", IDEA)]


@pytest.mark.parametrize("sent", [
    {"description": "A grey cat.", "mood": "grumpy", "idea": IDEA},  # an unknown mood
    {"description": "A grey cat.", "mood": "cozy", "idea": {"characters": "two friends"}},  # no genre
    {"description": "a" * 2001, "mood": "cozy", "idea": IDEA},  # a description that's too long
    {"description": "   ", "mood": "cozy", "idea": IDEA},
    {"description": "A grey cat.", "mood": "cozy", "idea": {"genre": "cooking", "characters": "two friends"}},
    {"description": "A grey cat.", "mood": "cozy", "idea": {"genre": ["comedy"], "characters": "two friends"}},
    {"description": "A grey cat.", "mood": "cozy", "idea": {"genre": "comedy", "characters": ["two friends"]}},
    {"description": "A grey cat.", "mood": "cozy", "idea": {**IDEA, "premise": "an extra part"}},
    {"description": "A grey cat.", "mood": "cozy", "idea": "comedy"},
    {"description": "A grey cat.", "mood": "cozy"},
])
def test_an_idea_of_the_wrong_shape_is_refused_with_its_reason_and_nothing_is_written(web, sent):
    refused = web.app.test_client().post("/story/write", json=sent)
    assert refused.status_code == 400 and refused.get_json()["error"]
    assert web.brain.written == []


def test_the_page_is_told_when_the_brain_is_busy_with_another_story(web):
    web.brain.busy = True
    sent = {"description": "A grey cat.", "mood": "cozy", "idea": IDEA}
    busy = web.app.test_client().post("/story/write", json=sent)
    assert busy.status_code == 503 and "busy" in busy.get_json()["error"]


def chat(web, text, files=(), ids=()):
    data = {"file": [(file, f"picture-{n}.jpg") for n, file in enumerate(files)], "id": list(ids)}
    if text is not None:
        data["text"] = text
    return web.app.test_client().post("/chat", data=data)


def test_a_typed_message_is_answered_by_the_brain(web):
    answered = chat(web, " Can you write me a poem? ")
    assert answered.status_code == 200
    assert answered.get_json() == {"reply": "I describe pictures: add one with the + button."}
    assert web.brain.asked == [("Can you write me a poem?", [])]


OTHER_PICTURE_ID = PICTURE_ID[::-1]


def test_a_messages_pictures_reach_the_brain_in_order_and_each_ones_reply_comes_back(web):
    replies = [[{"saw": "I saw a cat."}, {"done": True}], [{"saw": "I saw a dog."}, {"done": True}]]
    web.brain.answered = {"replies": replies}
    answered = chat(web, "Describe these", [picture(), picture()], [PICTURE_ID, OTHER_PICTURE_ID])
    assert answered.status_code == 200 and answered.get_json() == web.brain.answered
    ((text, pictures),) = web.brain.asked
    assert text == "Describe these" and [p["picture_id"] for p in pictures] == [PICTURE_ID, OTHER_PICTURE_ID]
    assert all(p["image"].size == (40, 30) and p["looking_at"] for p in pictures)


def test_a_messages_picture_that_cant_be_read_keeps_its_place_and_the_others_go_on(web):
    answered = chat(web, "Describe these", [io.BytesIO(b"not a picture"), picture()], [PICTURE_ID, OTHER_PICTURE_ID])
    assert answered.status_code == 200
    ((_, (unreadable, readable)),) = web.brain.asked
    assert unreadable is None and readable["picture_id"] == OTHER_PICTURE_ID


def test_a_message_of_1000_characters_with_5_pictures_is_answered(web):
    answered = chat(web, "a" * 1000, [picture() for _ in range(5)], [PICTURE_ID] * 5)
    assert answered.status_code == 200
    ((text, pictures),) = web.brain.asked
    assert text == "a" * 1000 and len(pictures) == 5


@pytest.mark.parametrize("text", [None, "", "   ", "a" * 1001])
def test_an_empty_or_too_long_message_is_refused_with_its_reason_and_never_reaches_the_brain(web, text):
    refused = chat(web, text, [picture()], [PICTURE_ID])
    assert refused.status_code == 400 and refused.get_json()["error"]
    assert web.brain.asked == []


@pytest.mark.parametrize("pictures, ids", [
    (6, [PICTURE_ID] * 6),  # more than 5 pictures
    (2, [PICTURE_ID]),  # a missing id
    (1, ["../" + PICTURE_ID[3:]]),  # a malformed one
])
def test_a_message_with_too_many_pictures_or_a_bad_id_is_refused_and_never_reaches_the_brain(web, pictures, ids):
    refused = chat(web, "Describe these", [picture() for _ in range(pictures)], ids)
    assert refused.status_code == 400 and refused.get_json()["error"]
    assert web.brain.asked == []


def test_a_message_whose_pictures_are_over_the_upload_limit_together_is_refused_with_its_reason(web):
    half = [io.BytesIO(b"x" * (8 * 1024 * 1024)) for _ in range(2)]
    refused = chat(web, "Describe these", half, [PICTURE_ID, OTHER_PICTURE_ID])
    assert refused.status_code == 413 and refused.get_json() == {"error": "That file is too large (16MB max)."}
    assert web.brain.asked == []


def test_a_message_the_language_model_is_too_busy_for_is_told_so_not_as_the_story_writer(web):
    web.brain.chat_busy = True
    busy = chat(web, "Hello")
    assert busy.status_code == 503 and busy.get_json()["error"]
    assert "story writer" not in busy.get_json()["error"]


def test_a_message_the_language_model_gives_no_reply_to_is_an_error_not_an_empty_reply(web):
    web.brain.answered = {"reply": ""}
    failed = chat(web, "Hello")
    assert failed.status_code == 422 and failed.get_json()["error"]


def recording(seconds, rate=16000):
    file = io.BytesIO()
    with wave.open(file, "wb") as sound:
        sound.setnchannels(1)
        sound.setsampwidth(2)
        sound.setframerate(rate)
        sound.writeframes(b"\x00\x01" * round(seconds * rate))
    file.seek(0)
    return file


def listen(web, file):
    data = {} if file is None else {"audio": (file, "phrase.wav")}
    return web.app.test_client().post("/listen", data=data)


def test_a_phrase_spoken_comes_back_as_its_words(web):
    heard = listen(web, recording(2))
    assert heard.status_code == 200 and heard.get_json() == {"text": "Describe my picture."}
    ((samples, rate),) = web.brain.heard
    assert rate == 16000 and len(samples) == 2 * 16000


def test_a_phrase_of_5_seconds_is_heard(web):
    assert listen(web, recording(5)).status_code == 200 and len(web.brain.heard) == 1


@pytest.mark.parametrize("file", [
    None,  # no audio
    recording(0),  # a recording with no sound in it
    io.BytesIO(b"not a recording"),
    recording(1, rate=44100),  # not 16 kHz
    recording(5 + 1 / 16000),  # longer than 5 s
])
def test_no_audio_an_unreadable_wav_or_a_phrase_over_5_seconds_is_refused_and_never_reaches_the_brain(web, file):
    refused = listen(web, file)
    assert refused.status_code == 400 and refused.get_json()["error"]
    assert web.brain.heard == []


def test_a_phrase_with_no_words_in_it_comes_back_as_empty_text_not_an_error(web):
    web.brain.words = ""
    heard = listen(web, recording(1))
    assert heard.status_code == 200 and heard.get_json() == {"text": ""}


def test_a_speech_model_that_fails_is_an_error_not_empty_text(web, monkeypatch):
    def fail(samples, rate):
        raise RuntimeError("a model crashed")

    monkeypatch.setattr(web.brain, "hear", fail)
    failed = listen(web, recording(1))
    assert failed.status_code == 500 and failed.get_json()["error"]


def test_without_a_speaker_the_app_has_no_mouth_and_everything_is_in_text(web):
    assert web.brain.mouth is None
    page = web.app.test_client().get("/").get_data(as_text=True)
    assert 'id="voice"' not in page and 'id="text"' not in page  # nothing to choose: it's all text
    assert web.app.test_client().get("/speaking").status_code == 204  # so the page doesn't ask again
    spoke = web.app.test_client().post("/speak", json={"text": "I saw a grey cat."})
    assert spoke.get_json() == {"aloud": False}


def test_on_a_machine_with_a_speaker_the_page_offers_it(monkeypatch):
    from effectors import mouth

    monkeypatch.setenv("VOICE", "piper")
    monkeypatch.setattr(mouth, "find", lambda: "a mouth")
    monkeypatch.setattr(brain.brain, "Brain", FakeBrain)
    sys.modules.pop("app", None)
    import app

    try:
        assert app.brain.mouth == "a mouth" and app.brain.voice == "piper"  # the voice asked for with VOICE
        page = app.app.test_client().get("/").get_data(as_text=True)
        assert 'id="voice"' in page and 'id="text"' not in page  # Voice only: the words always show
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


def test_requests_are_never_refused_for_coming_too_often(web):
    web.brain.mouth = "a mouth"
    client = web.app.test_client()
    said = [client.post("/speak", json={"text": f"Line {n}."}).status_code for n in range(61)]
    described = [analyze(web, picture())[0].status_code for _ in range(11)]
    assert said == [200] * 61 and described == [200] * 11
    assert len(web.brain.said_aloud) == 61 and len(web.brain.perceived) == 11


def test_what_the_user_asks_to_hear_is_said_out_loud_and_a_hush_stops_it(web):
    web.brain.mouth = "a mouth"
    client = web.app.test_client()
    spoke = client.post("/speak", json={"text": " I saw a grey cat. "})
    assert spoke.get_json() == {"aloud": True} and web.brain.said_aloud == ["I saw a grey cat."]
    assert client.post("/hush").status_code == 204 and web.brain.hushed == 1


def test_the_page_is_told_when_the_app_starts_and_stops_speaking(web):
    web.brain.mouth = "a mouth"
    told = web.app.test_client().get("/speaking")
    assert told.mimetype == "text/event-stream"
    # The line with no change in it is a comment, which the page never sees.
    assert told.get_data(as_text=True) == "data: false\n\ndata: true\n\n:\n\ndata: false\n\n"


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


def teach(web, name, files):
    data = {"file": [(file, f"photo-{n}.png") for n, file in enumerate(files)]}
    if name is not None:
        data["name"] = name
    return web.app.test_client().post("/known-people", data=data)


def test_a_known_person_is_taught_with_every_photo_in_order_and_the_page_hears_how_each_went(web):
    taught = teach(web, "  Anna ", [picture(), io.BytesIO(b"not a picture"), picture()])
    assert taught.status_code == 200
    assert taught.get_json() == {"photos": [{"used": True}, {"used": False, "why": "No face found"}, {"used": True}]}
    ((name, images),) = web.brain.taught
    assert name == "Anna"  # trimmed
    assert [image.size if image is not None else None for image in images] == [(40, 30), None, (40, 30)]  # None: unreadable


@pytest.mark.parametrize("name, photos", [
    (None, 1), ("", 1), ("   ", 1),  # no name
    ("a" * 101, 1),  # a name over 100 characters
    ("Anna", 0), ("Anna", 6),  # no photo, or more than 5
])
def test_a_known_person_without_a_name_or_with_no_photos_or_too_many_is_refused_with_its_reason(web, name, photos):
    refused = teach(web, name, [picture() for _ in range(photos)])
    assert refused.status_code == 400 and refused.get_json()["error"]
    assert web.brain.taught == []


def test_a_name_of_100_characters_and_5_photos_are_taught(web):
    assert teach(web, "a" * 100, [picture() for _ in range(5)]).status_code == 200
    assert len(web.brain.taught[0][1]) == 5


def test_a_memory_that_fails_tells_the_page_with_an_error(web):
    web.brain.memory_fails = True
    failed = teach(web, "Anna", [picture()])
    assert failed.status_code == 500
    assert failed.get_json() == {"error": "Something went wrong on the server. Please try again."}
