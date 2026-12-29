"""
Silero VAD (MIT): whether a phrase has speech in it, so noise isn't read as
words. Speech is at least 0.25 s at a likelihood of at least 0.5, Silero's
defaults in sherpa-onnx.

It runs with sherpa-onnx on the CPU, like Parakeet. Its file (about 1.8 MB)
downloads to the Hugging Face cache, outside the repo.
"""
import threading

import sherpa_onnx
from huggingface_hub import hf_hub_download

MODEL_REPO = "csukuangfj/vad"
MODEL_REVISION = "fba88cd2e921609e7675c3aaf51e0b9b295da4bc"  # pinned, so the model doesn't change under us
RATE = 16000  # samples a second, the rate Silero VAD reads


def config(model):
    """sherpa-onnx's settings for Silero VAD in the file `model`."""
    return sherpa_onnx.VadModelConfig(
        silero_vad=sherpa_onnx.SileroVadModelConfig(model=model, threshold=0.5, min_speech_duration=0.25),
        sample_rate=RATE,
        provider="cpu",
    )


class SileroVad:
    def __init__(self):
        model = hf_hub_download(MODEL_REPO, "silero_vad.onnx", revision=MODEL_REVISION)
        self.detector = sherpa_onnx.VoiceActivityDetector(config(model))
        # One detector for every request, so one phrase at a time.
        self.lock = threading.Lock()

    def has_speech(self, samples, rate):
        """Whether `samples` (mono, from -1 to 1, `rate` a second, which must be RATE) has speech in it."""
        assert rate == RATE, f"Silero VAD reads {RATE} samples a second"
        with self.lock:
            self.detector.reset()  # nothing left from the phrase before
            self.detector.accept_waveform(samples)
            self.detector.flush()
            return not self.detector.empty()
