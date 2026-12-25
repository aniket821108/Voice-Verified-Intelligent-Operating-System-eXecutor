from threading import Event

import pytest

np = pytest.importorskip("numpy")
pytest.importorskip("scipy")

from vyronix.voice.engine import FRAME, VoiceError, centroid, is_wake, segment, unit  # noqa: E402


def test_invalid_embeddings_and_duplicates():
    for value in [np.zeros(192), np.ones(191), np.full(192, np.nan)]:
        with pytest.raises(VoiceError):
            unit(value)
    with pytest.raises(VoiceError):
        centroid([np.ones(192)] * 5)
    with pytest.raises(VoiceError):
        centroid(list(np.eye(192)[:5]))


def test_second_check_rejects_duplicates_and_unrelated_speakers():
    from vyronix.voice.engine import combine_checks

    ref, x, y = np.eye(192)[:3]
    original = unit(0.72 * ref + 0.69 * x)
    assert combine_checks(ref, original, original, 0.65) is None
    assert combine_checks(ref, original, y, 0.65) is None
    assert combine_checks(ref, original, 0.72 * ref - 0.69 * x, 0.65) is None
    assert combine_checks(ref, original, 0.72 * ref + 0.69 * y, 0.65) > 0.78


def test_speech_quality_and_normalization(monkeypatch):
    vad = pytest.importorskip("faster_whisper.vad")
    from vyronix.voice.engine import RATE, speech_only

    with pytest.raises(VoiceError, match="No clear voice"):
        speech_only(np.zeros(RATE, np.float32))
    monkeypatch.setattr(
        vad,
        "get_speech_timestamps",
        lambda audio, **kw: [{"start": 0, "end": len(audio) - RATE // 2}],
    )
    for seconds, level in [(0.4, 0.1), (2, 1.0), (2, 0.0001)]:
        with pytest.raises(VoiceError):
            speech_only(np.full(int(RATE * seconds), level, np.float32))
    assert np.allclose(speech_only(np.full(RATE * 2, 0.02, np.float32)), 0.08)


def test_segmentation_and_wake():
    quiet = np.zeros(FRAME, dtype=np.float32)
    loud = quiet + 0.15
    frames = iter([quiet] * 6 + [loud] * 14 + [quiet] * 9)
    audio = segment(lambda: next(frames), Event())
    assert len(audio) == 26 * FRAME
    with pytest.raises(VoiceError):
        segment(lambda: quiet, Event())
    assert is_wake("Hey, Vyronix!")
    assert not is_wake("Hey Vyronix run this")
    stop = Event()
    stop.set()
    with pytest.raises(VoiceError):
        segment(lambda: loud, stop)


def test_wake_requires_recent_sound_and_high_confidence():
    class Detector:
        def predict(self, frame):
            return {"wake": 0.1 if frame.any() else 0.92}

    silence = np.zeros(FRAME, dtype=np.float32)
    with pytest.raises(VoiceError):
        segment(lambda: silence, Event(), Detector(), True)
    frames = iter([silence, silence + 0.1, silence])
    assert segment(lambda: next(frames), Event(), Detector(), True) is silence


def test_false_acceptance_confidence():
    pytest.importorskip("soundfile")
    from vyronix.voice.benchmark import upper

    assert upper(0, 298) > 0.01
    assert upper(0, 299) < 0.01
    assert upper(1, 299) > 0.01


def test_audio_device_retry_at_native_rate(monkeypatch, tmp_path):
    sd = pytest.importorskip("sounddevice")
    from vyronix.voice.engine import Engine

    attempts = []
    output = []

    class Device:
        def __init__(self, samplerate, **kwargs):
            attempts.append(samplerate)
            if samplerate != 48000:
                raise sd.PortAudioError("device rate unsupported")
            self.frames = 0

        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

        def read(self, size):
            assert size == FRAME * 3
            self.frames += 1
            return np.full((size, 1), 0.1 if self.frames <= 15 else 0, np.float32), False

        def write(self, chunk):
            output.append(len(chunk))

    class SilentFixture:
        def create(self, *args, **kwargs):
            return np.zeros(2400, np.float32), 24000

    monkeypatch.setattr(sd, "InputStream", Device)
    monkeypatch.setattr(sd, "OutputStream", Device)
    monkeypatch.setattr(sd, "query_devices", lambda kind: {"default_samplerate": 48000})
    engine = Engine(tmp_path)
    engine.synthesizer = SilentFixture()
    ready = Event()
    audio = engine.capture(Event(), ready=ready.set)
    assert ready.is_set() and len(audio) == 24 * FRAME
    engine.speak("test", Event())
    assert sum(output) == 4800
    assert attempts == [16000, 48000, 24000, 48000]
