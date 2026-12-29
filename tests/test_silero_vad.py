import threading

import numpy as np

from brain.networks import silero_vad


class FakeDetector:
    """sherpa-onnx's VoiceActivityDetector: queues a segment for each stretch of speech it finds."""

    def __init__(self, speech):
        self.speech, self.calls = speech, []

    def reset(self):
        self.calls.append("reset")

    def accept_waveform(self, samples):
        self.calls.append(("accept", samples))

    def flush(self):
        self.calls.append("flush")

    def empty(self):
        return not self.speech


def vad_with(detector):
    vad = silero_vad.SileroVad.__new__(silero_vad.SileroVad)
    vad.detector, vad.lock = detector, threading.Lock()
    return vad


def test_a_phrase_with_speech_is_found_after_clearing_the_detector_and_reading_it_to_the_end():
    detector = FakeDetector(speech=True)
    samples = np.zeros(16000, np.float32)
    assert vad_with(detector).has_speech(samples, 16000) is True
    assert detector.calls == ["reset", ("accept", samples), "flush"]


def test_a_phrase_of_noise_has_no_speech():
    assert vad_with(FakeDetector(speech=False)).has_speech(np.zeros(16000, np.float32), 16000) is False


def test_speech_is_at_least_a_quarter_second_at_a_likelihood_of_at_least_one_half():
    config = silero_vad.config("silero_vad.onnx")
    assert config.silero_vad.min_speech_duration == 0.25 and config.silero_vad.threshold == 0.5
    assert config.sample_rate == 16000 and config.provider == "cpu"
