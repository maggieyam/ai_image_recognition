import threading

import numpy as np

from brain.networks import parakeet


class FakeStream:
    def __init__(self, text):
        self.text, self.heard = text, None

    def accept_waveform(self, rate, samples):
        self.heard = (rate, samples)

    @property
    def result(self):
        return type("Result", (), {"text": self.text})()


class FakeRecognizer:
    """sherpa-onnx's OfflineRecognizer: a stream per phrase, decoded in one pass."""

    def __init__(self, text):
        self.text, self.streams, self.decoded = text, [], []

    def create_stream(self):
        self.streams.append(FakeStream(self.text))
        return self.streams[-1]

    def decode_stream(self, stream):
        self.decoded.append(stream)


def test_a_phrase_is_decoded_in_one_pass_and_its_words_come_back():
    recognizer = FakeRecognizer(" Describe my picture.")
    model = parakeet.Parakeet.__new__(parakeet.Parakeet)
    model.recognizer, model.lock = recognizer, threading.Lock()
    samples = np.zeros(16000, np.float32)
    assert model.transcribe(samples, 16000) == " Describe my picture."
    (stream,) = recognizer.streams
    assert recognizer.decoded == [stream] and stream.heard == (16000, samples)
