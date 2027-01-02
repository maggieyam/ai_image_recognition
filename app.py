import json
import os
import re

from flask import Flask, Response, jsonify, render_template, request, stream_with_context

from brain.brain import FAILED, GENRES, MAX_IDEAS, MOODS, UNREADABLE, Brain, Busy
from effectors import mouth
from senses import ear, eye

# Bound on the description the page sends back, to keep prompts small.
MAX_DESCRIPTION = 2000  # detailed descriptions run to about 700 characters
# Characters in a typed message: about 250 tokens, so the prompt and reply fit
# the language model's 2048-token context.
MAX_MESSAGE = 1000
# Seconds in a phrase sent to /listen. A guard only: the page never sends one
# longer than about 3 s.
MAX_PHRASE = 5
MAX_SPOKEN = 1000  # characters said out loud per request; the page splits anything longer
# Seconds between the signs of life sent to a page that's listening for whether
# the app is speaking: sending one is how the app finds out the page has closed.
SIGN_OF_LIFE = 5
MAX_UPLOAD = 16 * 1024 * 1024  # bytes per request; the page never sends a bigger file
MAX_PICKED = 5  # pictures sent with a message, or photos of a known person taught, at a time, as the page lets you pick
MAX_NAME_LENGTH = 100  # characters in a known person's name
# A picture's id: the SHA-256 of its file, which the page works out when it's
# added. Only its form is checked (the server gets a shrunk copy), which also
# keeps it safe as a file name.
PICTURE_ID = re.compile(r"[0-9a-f]{64}")

app = Flask(__name__, template_folder="web")
app.config["MAX_CONTENT_LENGTH"] = MAX_UPLOAD
app.json.sort_keys = False  # keep story ideas in aspect order (genre, then characters)

# Everything the app makes of a picture; this file is only its web server.
# It speaks out loud through this machine's speaker, if it has one. VOICE
# picks the voice it speaks in, from brain/networks/voices.py, and
# LANGUAGE_MODEL the model that words things, from brain/networks/qwen.py.
brain = Brain(
    mouth=mouth.find(),
    voice=os.environ.get("VOICE"),
    language_model=os.environ.get("LANGUAGE_MODEL"),
)


@app.get("/")
def index():
    # The page only offers Text and Voice to choose from when there's a mouth to speak with.
    response = app.make_response(render_template(
        "index.html", speaks=brain.mouth is not None, max_spoken=MAX_SPOKEN, max_upload=MAX_UPLOAD,
        max_message=MAX_MESSAGE,
    ))
    # Always fetch the current page: a cached copy talks to the server in an
    # outdated way after an update.
    response.headers["Cache-Control"] = "no-store"
    return response


def _read_image():
    """(PIL image, None) from the uploaded "file", or (None, error response)."""
    upload = request.files.get("file")
    if not upload or not upload.filename:
        return None, (jsonify(error="Choose or paste an image first."), 400)
    try:
        return eye.see(upload.stream), None
    except eye.Unreadable:
        return None, (jsonify(error=UNREADABLE), 400)


def _read_picture_id(picture_id):
    if not isinstance(picture_id, str) or not PICTURE_ID.fullmatch(picture_id):
        return jsonify(error="That picture came without its id. Add it again."), 400
    return None


def _stimulus(image, picture_id):
    """A picture from the page, as the brain perceives it: it can't tell it's a picture by looking."""
    return {"image": image, "looking_at": "a picture the user showed you", "picture_id": picture_id}


def _read_mood(mood):
    if not isinstance(mood, str) or mood not in MOODS:
        return jsonify(error="Pick one of the listed moods."), 400
    return None


def _read_genre(genre):
    if genre is not None and genre not in GENRES:
        return jsonify(error="Pick one of the listed genres."), 400
    return None


def _read_description(description):
    if (
        not isinstance(description, str)
        or not description.strip()
        or len(description) > MAX_DESCRIPTION
    ):
        return jsonify(error="Describe an image first."), 400
    return None


def _read_idea(idea):
    """An idea from /story/plan, sent back: exactly its genre and characters, each as text."""
    if (
        not isinstance(idea, dict)
        or set(idea) != {"genre", "characters"}
        or not all(isinstance(part, str) for part in idea.values())
    ):
        return jsonify(error="A story idea needs a genre and characters. Brainstorm again."), 400
    return _read_genre(idea["genre"])


@app.post("/analyze")
def analyze():
    """
    What the app makes of a picture, streamed as JSON lines so the page can
    show each part as soon as it's ready: the caption and description, then
    what the app says, section by section, each once Qwen has written it
    ({"saw": "I saw ..."}, {"feelings": ...}, ...). Before a section, a status
    says what the app is doing ({"status": "Letting it sink in…", "for":
    "i_feel"}); the moods and genres to pick from follow their sentences.
    The last line is {"done": true}, or {"error": ...} if something failed.
    Takes the picture ("file") and its id ("id"), which the brain remembers
    its episode under.
    """
    image, error = _read_image()
    picture_id = request.form.get("id")
    error = error or _read_picture_id(picture_id)
    if error:
        return error

    def lines():
        # Once streaming has started, errors can't change the status code.
        try:
            # The brain remembers the picture under its id, before the reply is done.
            for event in brain.perceive(**_stimulus(image, picture_id)):
                yield json.dumps(event) + "\n"
            yield json.dumps({"done": True}) + "\n"
        except Exception:
            app.logger.exception("analyze failed")
            yield json.dumps({"error": FAILED}) + "\n"

    return Response(stream_with_context(lines()), mimetype="application/x-ndjson")


@app.post("/story/plan")
def story_plan():
    """
    Brainstorm and pick up to MAX_IDEAS story ideas, plus as many spares; the
    page then writes each. Takes the image and its description from
    /analyze: ideas start from the description and are checked against the
    image with CLIP.
    """
    image, error = _read_image()
    mood, description = request.form.get("mood"), request.form.get("description")
    genre = request.form.get("genre")
    error = error or _read_mood(mood) or _read_genre(genre) or _read_description(description)
    if error:
        return error
    count = request.form.get("count", str(MAX_IDEAS))
    if count not in {str(n) for n in range(1, MAX_IDEAS + 1)}:
        return jsonify(error=f"Ask for 1 to {MAX_IDEAS} ideas."), 400

    description = description.strip()
    plan = brain.plan_stories(image, description, mood, int(count), genre)
    if plan is None:
        return jsonify(error="Couldn't come up with ideas that fit this picture. Try again."), 503

    return jsonify(
        options=plan["options"],
        rejected=plan["rejected"],
        ideas=[{"idea": idea} for idea in plan["ideas"]],
        spares=[{"idea": idea} for idea in plan["spares"]],
    )


@app.post("/story/write")
def story_write():
    """
    Write the story seed for one idea from /story/plan, sent back with the
    description and mood it was planned from. 422 means this idea didn't
    work out, and the page tries a spare instead.
    """
    sent = request.get_json(silent=True)
    sent = sent if isinstance(sent, dict) else {}
    description, mood, idea = sent.get("description"), sent.get("mood"), sent.get("idea")
    error = _read_mood(mood) or _read_description(description) or _read_idea(idea)
    if error:
        return error

    seed = brain.write_story(description.strip(), mood, idea)
    if seed is None:
        return jsonify(error="Couldn't write this story."), 422
    return jsonify(story=seed)


@app.post("/chat")
def chat():
    """
    The app's answer to a message the user typed ("text") and up to
    MAX_PICKED pictures sent with it ("file" and "id", once for each, in
    order). Each message is answered on its own. A message that asks to
    describe the pictures gets {"replies": [[...], ...]}: for each, the events
    /analyze sends, in a list, which ends with {"error": ...} if it failed or
    can't be read. Any other gets {"reply": "..."}, which says what the app
    can do; 422 if the language model gives none. 503 if a story keeps the
    language model too long.
    """
    text = request.form.get("text", "").strip()
    uploads, ids = request.files.getlist("file"), request.form.getlist("id")
    if not text:
        return jsonify(error="Type a message first."), 400
    if len(text) > MAX_MESSAGE:
        return jsonify(error=f"A message can be up to {MAX_MESSAGE} characters."), 400
    if len(uploads) > MAX_PICKED:
        return jsonify(error=f"You can add up to {MAX_PICKED} pictures at a time."), 400
    if len(ids) < len(uploads):
        ids.append(None)  # a missing id, refused below
    for picture_id in ids:
        if error := _read_picture_id(picture_id):
            return error

    pictures = []
    for upload, picture_id in zip(uploads, ids):
        try:
            pictures.append(_stimulus(eye.see(upload.stream), picture_id))
        except eye.Unreadable:
            pictures.append(None)
    try:
        answer = brain.answer(text, pictures)
    except Busy:
        return jsonify(error="I'm busy writing a story. Try again in a minute."), 503
    if answer.get("reply") == "":
        return jsonify(error="I had no reply. Please try again."), 422
    return jsonify(answer)


@app.post("/listen")
def listen():
    """
    What the user said in one phrase ("audio": a 16 kHz mono 16-bit WAV, up
    to MAX_PHRASE seconds), as text: {"text": "..."}. The page adds it to the
    message being typed. {"text": ""} if no words were heard in it, such as
    noise.
    """
    upload = request.files.get("audio")
    if not upload:
        return jsonify(error="There's no recording to listen to."), 400
    try:
        samples = ear.hear(upload.stream)
    except ear.Unreadable:
        return jsonify(error="That recording isn't a 16 kHz mono 16-bit WAV."), 400
    if not len(samples):
        return jsonify(error="There's no recording to listen to."), 400
    if len(samples) > MAX_PHRASE * ear.RATE:
        return jsonify(error=f"A phrase can be up to {MAX_PHRASE} seconds."), 400
    return jsonify(text=brain.hear(samples, ear.RATE))


@app.post("/known-people")
def known_people():
    """
    Teach the brain a person: their name ("name") and 1 to MAX_PICKED photos
    of their face ("file", once for each), in one request. Answers how each
    photo went, in the order sent: {"photos": [{"used": true}, {"used": false,
    "why": "No face found"}, ...]}; nothing is kept if no photo is used. A file
    that isn't a readable image has no face found.
    """
    name = request.form.get("name", "").strip()
    uploads = [upload for upload in request.files.getlist("file") if upload.filename]
    if not name:
        return jsonify(error="Type their name first."), 400
    if len(name) > MAX_NAME_LENGTH:
        return jsonify(error=f"A name can be up to {MAX_NAME_LENGTH} characters."), 400
    if not uploads:
        return jsonify(error="Add a photo of their face first."), 400
    if len(uploads) > MAX_PICKED:
        return jsonify(error=f"You can add up to {MAX_PICKED} photos at a time."), 400

    images = []
    for upload in uploads:
        try:
            images.append(eye.see(upload.stream))
        except eye.Unreadable:
            images.append(None)
    return jsonify(photos=brain.remember_person(name, images))


@app.post("/speak")
def speak():
    """
    The user would like to hear this out loud: a hint, which the brain takes
    if it has a mouth. The sound comes out of the speaker of the machine the
    app runs on, not the user's device, after anything still being said.
    Answers at once, {"aloud": false} if there's no mouth.
    """
    text = (request.get_json(silent=True) or {}).get("text")
    if not isinstance(text, str) or not text.strip() or len(text) > MAX_SPOKEN:
        return jsonify(error="There's nothing to say out loud."), 400
    return jsonify(aloud=brain.say_aloud(text.strip()))


@app.get("/speaking")
def speaking():
    """
    Tells the page whether something is being said out loud, as server-sent
    events: "true" or "false" now, then each time that changes, until the page
    stops listening. With no mouth, a 204, which tells it not to ask again.
    """
    if brain.mouth is None:
        return "", 204

    def events():
        for talking in brain.talking_changes(SIGN_OF_LIFE):
            # A line starting with ":" is a comment, which the page never sees.
            yield ":\n\n" if talking is None else f"data: {json.dumps(talking)}\n\n"

    return Response(events(), mimetype="text/event-stream")


@app.post("/hush")
def hush():
    """Stop speaking out loud, mid-word, and drop what was still to be said."""
    brain.hush()
    return "", 204


@app.errorhandler(413)
def too_big(_):
    return jsonify(error="That file is too large (16MB max)."), 413


@app.errorhandler(Busy)
def writer_busy(_):
    return jsonify(error="The story writer is busy with another request. Try again in a minute."), 503


@app.errorhandler(500)
def server_error(_):
    return jsonify(error=FAILED), 500


if __name__ == "__main__":
    app.run(host="127.0.0.1", port=int(os.environ.get("PORT", 8000)))
