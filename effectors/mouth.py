"""
The mouth: sound out of this machine's speaker. It's handed sound to make
(the brain makes it from words: brain/networks/piper.py) and knows nothing of
language.

Saying something takes as long as it sounds, so nobody waits for the mouth:
what's to be said queues up and is said in order, on a thread of its own.

Only that thread touches the speaker. PortAudio, which plays the sound, isn't
safe to use on one sound from two threads: when a hush stopped it as the thread
playing it closed it, PortAudio reported err='-50' on a Mac, and could have used
memory it had already freed. So a hush only leaves word, and the thread stops.
"""
import atexit
import logging
import queue
import threading

log = logging.getLogger(__name__)

PIECE = 0.05  # seconds of sound played at a time, between checks for a hush
CLOSE_SECONDS = 2  # how long the app, as it quits, waits for the mouth to stop


def find():
    """This machine's mouth, or None if it has no speaker to say anything through."""
    try:
        # Needs the PortAudio library, which a server often doesn't have.
        import sounddevice
    except (ImportError, OSError):
        return None
    try:
        sounddevice.query_devices(kind="output")
    except (sounddevice.PortAudioError, ValueError):  # no output device
        return None
    mouth = Mouth(Speaker(sounddevice))
    # Exit handlers run last one first, so this is before sounddevice's, which
    # shuts PortAudio down: it mustn't while the mouth is still using it.
    atexit.register(mouth.close)
    return mouth


class Speaker:
    """This machine's speaker, played through sounddevice."""

    def __init__(self, sounddevice):
        self.sounddevice = sounddevice

    def play(self, samples, rate, going):
        """
        Play a sound (mono) to its end, or until going() is false. All of it,
        from opening to closing, is done on the thread that calls this.
        """
        self._find_selected()
        piece = max(1, int(rate * PIECE))
        # Leaving the "with" plays what's been written to its end (unless aborted), and closes.
        with self.sounddevice.OutputStream(samplerate=rate, channels=1, dtype=samples.dtype) as stream:
            for start in range(0, len(samples), piece):
                if not going():
                    stream.abort()  # at once, without playing what's been written
                    return
                stream.write(samples[start : start + piece])

    def _find_selected(self):
        """
        Use the speaker that's selected in the system's settings now. PortAudio
        only looks that up as it starts, so it's restarted: never while a sound
        is playing, as that would cut it off.
        """
        if self.sounddevice._initialized:  # it isn't if it couldn't start last time
            self.sounddevice._terminate()
        self.sounddevice._initialize()


class Mouth:
    def __init__(self, speaker):
        """speaker: what plays the sound, with Speaker's play()."""
        self.speaker = speaker
        self.waiting = queue.Queue()
        # Goes up at each hush: anything queued before it is never said.
        self.hushes = 0
        self.unsaid = 0  # things being said or waiting to be, since the last hush
        # Held to change the two counts above, and notified each time they change.
        self.lock = threading.Condition()
        self.thread = threading.Thread(target=self._speak, daemon=True)
        self.thread.start()

    def say(self, sounds):
        """
        Say `sounds` after what's already waiting, and return at once.
        sounds: (samples, rate) one after another; a generator is only run
        when its turn comes, so the sound can be made while the last is said.
        """
        with self.lock:
            self.unsaid += 1
            self.lock.notify_all()
            self.waiting.put((self.hushes, sounds))

    def talking(self):
        """Whether it's saying something, or about to."""
        return self.unsaid > 0

    def talking_changes(self, every):
        """
        Whether it's talking: as it is now, then each time that changes, for
        as long as anyone listens. None after `every` seconds without a change.
        """
        told = None
        while True:
            with self.lock:
                changed = self.lock.wait_for(lambda: self.talking() != told, every)
                if changed:
                    told = self.talking()
            yield told if changed else None

    def hush(self):
        """Stop mid-word, and drop everything still waiting to be said. Doesn't wait for the sound to stop."""
        with self.lock:
            self.hushes += 1
            self.unsaid = 0
            self.lock.notify_all()

    def close(self):
        """Hush for good, and wait until the speaker is no longer in use."""
        self.hush()
        self.waiting.put(None)
        self.thread.join(CLOSE_SECONDS)

    def _speak(self):
        while (item := self.waiting.get()) is not None:
            self._say(*item)

    def _say(self, hushes, sounds):
        def going():
            return hushes == self.hushes  # no hush since it was queued

        try:
            # Checked before each sound is made too: making one takes a while.
            sounds = iter(sounds)
            while going() and (sound := next(sounds, None)) is not None:
                samples, rate = sound
                if going():
                    self.speaker.play(samples, rate, going)
        except Exception:  # one thing that can't be said doesn't silence the rest
            log.exception("couldn't say something out loud")
        finally:
            with self.lock:
                if going():  # otherwise a hush has already taken it off the count
                    self.unsaid -= 1
                    self.lock.notify_all()
