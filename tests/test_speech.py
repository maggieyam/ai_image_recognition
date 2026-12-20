import json

import pytest
from PIL import Image

from brain.imagination.story import GENRES
from brain.language.speech import SCHEMA, Speak, _parts
from brain.workspace import Workspace

REPLY = {
    "saw": "I saw a man taking a selfie.",
    "they_look": "The man looks angry.",
    "i_feel": "It makes me feel playful, he's pulling a face.",
    "story_offer": "I'd love to write a story. Which genre?",
}


def in_pieces(text, size=7):
    return [text[i:i + size] for i in range(0, len(text), size)]


class FakeQwen:
    """Streams the given reply as JSON text, a few characters at a time; records each call."""

    def __init__(self, reply, cut=None):
        self.text, self.calls = json.dumps(reply)[:cut], []

    def stream(self, messages, temperature, max_tokens, schema=None):
        self.calls.append({"messages": messages, "temperature": temperature, "schema": schema})
        yield from in_pieces(self.text)


LOOKING_AT = "a picture the user showed you"
DESCRIPTION = "A man with a beard takes a close-up selfie, smiling."
CAPTION = "A close-up selfie of a man's face."
MOODS = [("playful", 0.5), ("happy", 0.12)]
MAN = {"character": "a man with a beard", "emotion": "Anger", "box": [1, 2, 3, 4]}
PICTURE = Image.new("RGB", (90, 60))


def speak(voice, characters=(MAN,)):
    """The events of everything said about a picture with these characters."""
    workspace = Workspace(
        voice=voice, image=PICTURE, looking_at=LOOKING_AT, description=DESCRIPTION, caption=CAPTION,
        characters=list(characters), moods=MOODS,
    )
    return list(Speak().run(workspace))


def test_everything_is_said_in_one_qwen_call_given_the_facts_on_the_workspace():
    qwen = FakeQwen(REPLY)
    speak(qwen)
    (call,) = qwen.calls
    assert call["temperature"] == 0 and call["schema"]["required"] == SCHEMA["required"]
    facts = call["messages"][-1]["content"]
    assert all(fact in facts for fact in (LOOKING_AT, DESCRIPTION, "a man with a beard", "angry", "playful"))


def test_each_part_reaches_the_page_in_its_section_with_its_choices_after_it():
    events = speak(FakeQwen(REPLY))
    assert events[:7] == [
        {"saw": REPLY["saw"]},
        {"feelings": REPLY["they_look"]},
        {"status": "Letting it sink in…", "for": "i_feel"},
        {"i_feel": REPLY["i_feel"]},
        {"moods": [{"mood": "playful", "score": 0.5}, {"mood": "happy", "score": 0.12}]},
        {"status": "Thinking of a story…", "for": "story_intention"},
        {"story_intention": REPLY["story_offer"]},
    ]
    offered = events[7]["genres"]
    assert len(events) == 8 and len(set(offered)) == 3 and set(offered) <= set(GENRES)


def test_a_part_is_passed_on_as_soon_as_its_complete_not_when_the_reply_is():
    text = json.dumps({**REPLY, "saw": 'I saw a "selfie".'})
    pieces = iter(in_pieces(text, size=5))
    parts = _parts(pieces)
    assert next(parts) == ("saw", 'I saw a "selfie".')  # quotes inside a part don't end it
    assert "story_offer" in "".join(pieces)  # most of the reply hadn't been written yet


def test_plain_sentences_when_qwen_says_nothing():
    events = speak(FakeQwen(REPLY, cut=0))  # Qwen was busy
    said = {k: v for e in events for k, v in e.items() if k in ("saw", "feelings", "i_feel", "story_intention")}
    assert said == {
        "saw": "I saw a close-up selfie of a man's face.",
        "feelings": "A man with a beard looks angry.",
        "i_feel": "It makes me feel playful.",
        "story_intention": "I'd like to write you a story about it. Which genre would you like?",
    }
    assert any("moods" in e for e in events) and "genres" in events[-1]  # the choices still follow


def test_a_reply_thats_cut_off_is_finished_in_plain_sentences():
    cut = json.dumps(REPLY).index("he's pulling")  # Qwen ran out of time partway through how it feels
    events = speak(FakeQwen(REPLY, cut=cut))
    assert {"saw": REPLY["saw"]} in events and {"feelings": REPLY["they_look"]} in events
    assert {"i_feel": "It makes me feel playful."} in events
    assert {"story_intention": "I'd like to write you a story about it. Which genre would you like?"} in events


def test_how_the_characters_look_is_said_even_if_qwen_leaves_it_out():
    events = speak(FakeQwen({**REPLY, "they_look": ""}))
    assert {"feelings": "A man with a beard looks angry."} in events


def test_nothing_is_said_about_characters_when_there_are_none():
    events = speak(FakeQwen(REPLY), characters=())  # Qwen says how "the man" looks anyway
    assert not any("feelings" in e for e in events)
    assert [next(iter(e)) for e in events[:2]] == ["saw", "status"]  # the rest still follows


ANNA = {"character": "a woman in a white dress", "name": "Anna", "emotion": "Happiness", "box": [5, 6, 7, 8]}


def test_qwen_is_told_a_known_character_by_name_and_where_they_are_and_anyone_else_by_their_caption():
    qwen = FakeQwen(REPLY)
    speak(qwen, characters=(ANNA, MAN))
    facts = qwen.calls[0]["messages"][-1]["content"]
    assert "Characters and how they look: Anna, the woman on the left (happy); a man with a beard (angry)\n" in facts


def test_qwen_is_told_who_it_knows_with_where_they_are_and_how_they_look_before_how_it_feels():
    qwen = FakeQwen(REPLY)
    speak(qwen, characters=(MAN, ANNA, {**ANNA, "name": "Ben", "character": "a boy", "emotion": "Sadness"}))
    facts = qwen.calls[0]["messages"][-1]["content"]
    assert facts.endswith(
        'People you know (call each one by name, never "a man" or "the man"):\n'
        "- Anna\n  - who: the woman on the left in what your eyes saw\n  - feeling: happy\n"
        "- Ben\n  - who: the boy on the left in what your eyes saw\n  - feeling: sad\n"
        "How it made you feel: playful"
    )


def test_the_worked_examples_tell_qwen_who_it_knows_only_where_it_knows_someone():
    qwen = FakeQwen(REPLY)
    speak(qwen)
    known_example, nobody_example, facts = (m["content"] for m in qwen.calls[0]["messages"] if m["role"] == "user")
    assert "People you know (" in known_example and "- Mia\n" in known_example
    assert "People you know" not in nobody_example and "People you know" not in facts


@pytest.mark.parametrize("box, place", [
    ([0, 0, 20, 10], "on the left"), ([35, 0, 55, 10], "in the middle"), ([70, 0, 90, 10], "on the right"),
])
def test_where_a_known_character_is_told_comes_from_where_their_face_is_across_the_picture(box, place):
    qwen = FakeQwen(REPLY)
    speak(qwen, characters=({**ANNA, "box": box},))
    assert f"Anna, the woman {place} (happy)" in qwen.calls[0]["messages"][-1]["content"]


def test_a_known_character_whose_caption_doesnt_say_who_they_are_is_told_as_a_person():
    qwen = FakeQwen(REPLY)
    speak(qwen, characters=({**ANNA, "character": "a close up of a smiling face"},))
    assert "Anna, the person on the left (happy)" in qwen.calls[0]["messages"][-1]["content"]


def test_how_the_characters_look_cant_be_left_empty_when_some_were_found_but_can_when_none_were():
    found, none = FakeQwen(REPLY), FakeQwen(REPLY)
    speak(found)
    speak(none, characters=())
    assert found.calls[0]["schema"]["properties"]["they_look"]["minLength"] == 1
    assert none.calls[0]["schema"] == SCHEMA


def test_what_was_seen_is_said_as_qwen_words_it_when_it_names_each_known_character():
    saw = "I saw Anna in a white dress, and a man with a beard taking a selfie."
    events = speak(FakeQwen({**REPLY, "saw": saw}), characters=(ANNA, MAN))
    assert events[0] == {"saw": saw}


def test_if_what_was_seen_leaves_out_a_known_name_a_plain_sentence_naming_them_is_said_instead():
    events = speak(FakeQwen({**REPLY, "saw": "I saw a woman and a man taking a selfie."}), characters=(ANNA, MAN))
    assert events[0] == {"saw": "I saw Anna and a man with a beard."}


def test_how_a_known_character_looks_is_said_as_qwen_words_it_when_it_names_them():
    they_look = "Anna looks happy, and the man looks angry."
    events = speak(FakeQwen({**REPLY, "they_look": they_look}), characters=(ANNA, MAN))
    assert {"feelings": they_look} in events


def test_if_qwen_leaves_out_a_known_name_the_plain_sentences_are_said_instead():
    events = speak(FakeQwen({**REPLY, "they_look": "The woman looks happy, and the man looks angry."}),
                   characters=(ANNA, MAN))
    assert {"feelings": "Anna looks happy. A man with a beard looks angry."} in events


def test_a_known_name_inside_a_longer_word_doesnt_count_as_said():
    al = {**ANNA, "name": "Al"}
    events = speak(FakeQwen({**REPLY, "they_look": "Also, the man looks angry."}), characters=(al, MAN))
    assert {"feelings": "Al looks happy. A man with a beard looks angry."} in events


def test_a_known_name_with_a_possessive_counts_as_said():
    they_look = "Anna's face looks happy, and the man looks angry."
    events = speak(FakeQwen({**REPLY, "they_look": they_look}), characters=(ANNA, MAN))
    assert {"feelings": they_look} in events


def test_plain_sentences_call_a_known_character_by_name():
    events = speak(FakeQwen(REPLY, cut=0), characters=(ANNA, MAN))  # Qwen was busy
    assert {"saw": "I saw Anna and a man with a beard."} in events
    assert {"feelings": "Anna looks happy. A man with a beard looks angry."} in events
