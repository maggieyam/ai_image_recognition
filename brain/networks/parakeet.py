"""
Parakeet (nvidia/parakeet-tdt-0.6b-v3, CC BY 4.0): what was said in a phrase,
as text, read in one pass. On 50 LibriSpeech clips it got 3.14% of words wrong
(Whisper base: 5.74%), measured on an M5 Max.

It runs with sherpa-onnx on the CPU, like YuNet and SCRFD, so it never waits
for the GPU (gpu.LOCK): about 0.09 s a clip (median, clips of up to 15 s) on an
M5 Max. Its files, converted to ONNX and made 8-bit by sherpa-onnx's author
(about 670 MB), download to the Hugging Face cache, outside the repo.
"""
import threading

import sherpa_onnx
from huggingface_hub import hf_hub_download

MODEL_REPO = "csukuangfj/sherpa-onnx-nemo-parakeet-tdt-0.6b-v3-int8"
MODEL_REVISION = "1b9656b62082e659d631466eedad15e7fa75b2e0"  # pinned, so the model doesn't change under us


class Parakeet:
    def __init__(self):
        def file(name):
            return hf_hub_download(MODEL_REPO, name, revision=MODEL_REVISION)

        self.recognizer = sherpa_onnx.OfflineRecognizer.from_transducer(
            encoder=file("encoder.int8.onnx"),
            decoder=file("decoder.int8.onnx"),
            joiner=file("joiner.int8.onnx"),
            tokens=file("tokens.txt"),
            model_type="nemo_transducer",
            provider="cpu",
        )
        # One recognizer for every request, one phrase at a time: whether
        # sherpa-onnx is safe from two threads at once isn't checked.
        self.lock = threading.Lock()

    def transcribe(self, samples, rate):
        """What was said in `samples` (mono, from -1 to 1, `rate` a second), as text."""
        with self.lock:
            stream = self.recognizer.create_stream()
            stream.accept_waveform(rate, samples)
            self.recognizer.decode_stream(stream)
            return stream.result.text
