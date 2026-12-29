"""The ear: a recorded phrase as sound the brain can listen to."""
import wave

import numpy as np

RATE = 16000  # samples a second, as the page records them


class Unreadable(Exception):
    """The file isn't a 16 kHz mono 16-bit WAV."""


def hear(file):
    """The sound in `file` (a path or an open file), a 16 kHz mono 16-bit WAV, as samples from -1 to 1."""
    try:
        with wave.open(file, "rb") as sound:
            if (sound.getframerate(), sound.getnchannels(), sound.getsampwidth()) != (RATE, 1, 2):
                raise Unreadable
            frames = sound.readframes(sound.getnframes())
    except (wave.Error, EOFError, OSError) as error:
        raise Unreadable from error
    return np.frombuffer(frames[: len(frames) // 2 * 2], "<i2").astype(np.float32) / 32768
