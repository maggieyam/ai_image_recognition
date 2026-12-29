import io
import wave

import numpy as np
import pytest

from senses import ear


def recording(samples, rate=16000, channels=1, width=2):
    file = io.BytesIO()
    with wave.open(file, "wb") as sound:
        sound.setnchannels(channels)
        sound.setsampwidth(width)
        sound.setframerate(rate)
        sound.writeframes(np.asarray(samples, dtype=f"<i{width}").tobytes())
    file.seek(0)
    return file


def test_a_16_khz_mono_16_bit_wav_is_heard_as_its_samples_from_minus_1_to_1():
    heard = ear.hear(recording([0, 16384, -32768, 32767]))
    assert heard.dtype == np.float32
    assert heard.tolist() == pytest.approx([0, 0.5, -1, 32767 / 32768])


@pytest.mark.parametrize("file", [
    io.BytesIO(b"not a recording"),
    io.BytesIO(b""),
    recording([0, 0], rate=44100),  # not 16 kHz
    recording([0, 0], channels=2),  # stereo
    recording([0, 0], width=4),  # 32-bit
])
def test_anything_but_a_16_khz_mono_16_bit_wav_is_unreadable(file):
    with pytest.raises(ear.Unreadable):
        ear.hear(file)
