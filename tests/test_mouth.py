import sys
import threading
import time
import types

import numpy as np
import pytest

from effectors import mouth
from effectors.mouth import PIECE, Mouth, Speaker

WAIT = 5  # seconds a test waits for the mouth's thread before giving up


class FakeSpeaker:
    """Notes what it's asked to play, and each sound lasts until let go or hushed."""

    def __init__(self):
        self.played, self.threads, self.stopped = [], set(), 0
        self.started, self.finish = threading.Semaphore(0), threading.Event()

    def play(self, samples, rate, going):
        self.played.append((samples, rate))
        self.threads.add(threading.current_thread())
        self.finish.clear()
        self.started.release()
        deadline = time.monotonic() + WAIT
        while going() and not self.finish.wait(0.005) and time.monotonic() < deadline:
            pass
        self.stopped += not going()

    def heard(self, sounds):
        """Wait until `sounds` more sounds have started playing."""
        for _ in range(sounds):
            assert self.started.acquire(timeout=WAIT), "the mouth didn't say it"


def test_it_says_things_in_order_one_after_another():
    speaker = FakeSpeaker()
    lips = Mouth(speaker)
    lips.say([("I saw", 22050), ("a cat.", 22050)])
    lips.say([("It looks happy.", 22050)])
    speaker.heard(1)
    assert speaker.played == [("I saw", 22050)]  # the next waits for this one to end
    for _ in range(2):
        speaker.finish.set()
        speaker.heard(1)
    assert speaker.played == [("I saw", 22050), ("a cat.", 22050), ("It looks happy.", 22050)]


def test_nobody_waits_for_the_sound_to_be_made():
    speaker, made = FakeSpeaker(), []

    def sounds():
        made.append(threading.current_thread())
        yield "I saw a cat.", 22050

    Mouth(speaker).say(sounds())  # returns before the sound exists
    speaker.heard(1)
    assert made and made[0] is not threading.current_thread()


def test_a_hush_stops_it_mid_word_and_drops_what_was_waiting():
    speaker = FakeSpeaker()
    lips = Mouth(speaker)
    lips.say([("I saw", 22050), ("a cat.", 22050)])
    lips.say([("It looks happy.", 22050)])
    speaker.heard(1)
    lips.hush()
    lips.say([("A new picture.", 22050)])
    speaker.heard(1)
    assert speaker.stopped == 1
    assert speaker.played == [("I saw", 22050), ("A new picture.", 22050)]
    assert speaker.threads == {lips.thread}  # never the one that hushed it


def test_whats_hushed_before_its_turn_is_never_made_into_sound():
    made = []

    def sounds():
        made.append("a cat.")
        yield "a cat.", 22050

    speaker = FakeSpeaker()
    lips = Mouth(speaker)
    lips.say([("I saw", 22050)])
    lips.say(sounds())
    speaker.heard(1)
    lips.hush()
    lips.say([("A new picture.", 22050)])
    speaker.heard(1)
    assert made == []


def test_closed_it_stops_mid_word_and_is_done_with_the_speaker():
    speaker = FakeSpeaker()
    lips = Mouth(speaker)
    lips.say([("I saw", 22050), ("a cat.", 22050)])
    speaker.heard(1)
    lips.close()
    assert not lips.thread.is_alive()
    assert speaker.stopped == 1 and speaker.played == [("I saw", 22050)]


class FakeStream:
    """A sounddevice OutputStream that notes what's done to it."""

    def __init__(self, **settings):
        self.settings, self.done, self.heard = settings, [], []

    def __enter__(self):
        self.done.append("start")
        return self

    def __exit__(self, *exc):
        self.done += ["stop", "close"]

    def write(self, samples):
        self.heard.extend(samples)

    def abort(self):
        self.done.append("abort")


class FakeSounddevice:
    """sounddevice, which only finds out which speaker the system has selected when PortAudio starts."""

    def __init__(self, selected="Speakers"):
        self.selected, self.streams = selected, []  # the system's speaker, and what's been played
        self.failing = False  # whether PortAudio fails to start
        self._initialized = 0
        self._initialize()

    def _initialize(self):
        if self.failing:
            raise RuntimeError("Error initializing PortAudio")
        self._initialized += 1
        self.default = self.selected

    def _terminate(self):
        if not self._initialized:
            raise RuntimeError("PortAudio not initialized")
        assert all(stream.done[-1] == "close" for stream in self.streams), "a sound was still playing"
        self._initialized -= 1

    def OutputStream(self, **settings):
        self.streams.append(FakeStream(**settings))
        self.streams[-1].speaker = self.default
        return self.streams[-1]


def play(samples, going):
    sounddevice = FakeSounddevice()
    Speaker(sounddevice).play(samples, 1000, going)
    (stream,) = sounddevice.streams
    return stream


def test_the_speaker_plays_every_sample_in_the_sounds_own_format():
    samples = np.arange(1234, dtype=np.int16)  # not a whole number of pieces
    stream = play(samples, going=lambda: True)
    assert stream.heard == samples.tolist()
    assert stream.settings == {"samplerate": 1000, "channels": 1, "dtype": np.int16}
    assert stream.done == ["start", "stop", "close"]


def test_the_speaker_stops_within_a_piece_of_a_hush_and_still_closes():
    answers = iter([True, True, False])
    stream = play(np.zeros(1000, dtype=np.float32), going=lambda: next(answers))
    assert len(stream.heard) == 2 * int(1000 * PIECE)
    assert stream.done == ["start", "abort", "stop", "close"]


def quiet(lips):
    """Wait until the mouth says it's no longer talking."""
    deadline = time.monotonic() + WAIT
    while lips.talking() and time.monotonic() < deadline:
        time.sleep(0.01)
    return not lips.talking()


def test_each_sound_comes_from_the_speaker_selected_in_the_system_when_it_starts():
    sounddevice = FakeSounddevice(selected="AirPods")
    speaker, samples = Speaker(sounddevice), np.zeros(100, dtype=np.int16)
    speaker.play(samples, 1000, going=lambda: True)
    sounddevice.selected = "Mac Studio Speakers"
    speaker.play(samples, 1000, going=lambda: True)
    assert [stream.speaker for stream in sounddevice.streams] == ["AirPods", "Mac Studio Speakers"]


def test_it_speaks_again_after_portaudio_couldnt_start():
    sounddevice, samples = FakeSounddevice(), np.zeros(100, dtype=np.int16)
    lips = Mouth(Speaker(sounddevice))
    sounddevice.failing = True
    lips.say([(samples, 1000)])
    assert quiet(lips) and not sounddevice.streams
    sounddevice.failing = False
    lips.say([(samples, 1000)])
    assert quiet(lips) and len(sounddevice.streams) == 1


def test_its_talking_until_the_last_thing_has_been_said():
    speaker = FakeSpeaker()
    lips = Mouth(speaker)
    assert not lips.talking()
    lips.say([("I saw a cat.", 22050)])
    lips.say([("It looks happy.", 22050)])
    assert lips.talking()  # even before there's any sound
    speaker.heard(1)
    speaker.finish.set()
    speaker.heard(1)
    assert lips.talking()
    speaker.finish.set()
    assert quiet(lips)


def test_it_tells_whoever_listens_whether_its_talking_and_each_time_that_changes():
    speaker = FakeSpeaker()
    lips = Mouth(speaker)
    changes = lips.talking_changes(WAIT)
    assert next(changes) is False
    lips.say([("I saw a cat.", 22050)])
    assert next(changes) is True
    speaker.heard(1)
    speaker.finish.set()
    assert next(changes) is False
    lips.say([("It looks happy.", 22050)])
    assert next(changes) is True
    lips.hush()
    assert next(changes) is False


def test_it_says_nothing_changed_after_a_while_so_a_listener_thats_gone_is_noticed():
    changes = Mouth(FakeSpeaker()).talking_changes(0.01)
    assert [next(changes) for _ in range(3)] == [False, None, None]


def test_a_hush_ends_its_talking_at_once_without_miscounting_what_comes_next():
    speaker = FakeSpeaker()
    lips = Mouth(speaker)
    lips.say([("I saw", 22050)])
    lips.say([("a cat.", 22050)])
    speaker.heard(1)
    lips.hush()
    assert not lips.talking()
    lips.say([("A new picture.", 22050)])
    speaker.heard(1)  # so what was hushed has been dropped by now
    assert lips.talking()
    speaker.finish.set()
    assert quiet(lips)


def test_its_not_still_talking_after_something_that_couldnt_be_said():
    def broken():
        raise RuntimeError("the voice failed")
        yield

    lips = Mouth(FakeSpeaker())
    lips.say(broken())
    assert quiet(lips)


def test_something_that_cant_be_said_doesnt_silence_what_follows():
    def broken():
        raise RuntimeError("the voice failed")
        yield

    speaker = FakeSpeaker()
    lips = Mouth(speaker)
    lips.say(broken())
    lips.say([("It looks happy.", 22050)])
    speaker.heard(1)
    assert speaker.played == [("It looks happy.", 22050)]


def test_a_machine_that_cant_play_sound_has_no_mouth(monkeypatch):
    monkeypatch.setitem(sys.modules, "sounddevice", None)  # not installed, or no PortAudio
    assert mouth.find() is None


def test_a_machine_with_no_speaker_has_no_mouth(monkeypatch):
    class PortAudioError(Exception):
        pass

    def query_devices(kind):
        raise PortAudioError("Error querying device -1")

    fake = types.SimpleNamespace(PortAudioError=PortAudioError, query_devices=query_devices)
    monkeypatch.setitem(sys.modules, "sounddevice", fake)
    assert mouth.find() is None


def test_a_machine_with_a_speaker_has_a_mouth_that_plays_through_it(monkeypatch):
    fake = types.SimpleNamespace(PortAudioError=Exception, query_devices=lambda kind: {"name": "Speakers"})
    monkeypatch.setitem(sys.modules, "sounddevice", fake)
    closing = []
    monkeypatch.setattr(mouth.atexit, "register", closing.append)
    found = mouth.find()
    assert found.speaker.sounddevice is fake
    assert closing == [found.close]  # as the app quits
