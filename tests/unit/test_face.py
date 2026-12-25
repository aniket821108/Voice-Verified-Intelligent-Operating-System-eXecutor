"""Face safety checks using fake hardware only."""

from threading import Event

import pytest

from vyronix.voice.face import FaceCheck, FaceError
from vyronix.voice.service import requested_mode


@pytest.mark.parametrize(
    ("text", "target"),
    [
        ("Switch on both mode.", "combined"),
        ("Switch to voice only mode.", "voice"),
        ("Turn on voice and face.", "combined"),
        ("Switch on to voice independently.", "voice"),
        ("Do not switch on both mode.", None),
        ("Switch to voice and open Paint", None),
    ],
)
def test_mode_phrases(text, target):
    assert requested_mode(text) == target


@pytest.mark.parametrize("problem", ["unavailable", "multiple", "stopped"])
def test_camera_failure_releases_device(tmp_path, monkeypatch, problem):
    cv2 = pytest.importorskip("cv2")
    np = pytest.importorskip("numpy")

    class Camera:
        released = False

        def isOpened(self):  # noqa: N802 - OpenCV interface
            return problem != "unavailable"

        def read(self):
            return True, np.zeros((480, 640, 3), dtype=np.uint8)

        def release(self):
            self.released = True

    class Detector:
        def setInputSize(self, size):  # noqa: N802 - OpenCV interface
            pass

        def detect(self, frame):
            return None, np.ones((2, 15))

    camera = Camera()
    monkeypatch.setattr(cv2, "VideoCapture", lambda *args: camera)
    check = FaceCheck(tmp_path)
    check.detector = Detector()
    monkeypatch.setattr(check, "load_models", lambda: None)
    stop = Event()
    if problem == "stopped":
        stop.set()
    with pytest.raises(FaceError):
        check.capture(stop, 3)
    assert camera.released


def test_inconsistent_enrollment_preserves_existing_profile(tmp_path):
    pytest.importorskip("win32crypt")
    np = pytest.importorskip("numpy")
    check = FaceCheck(tmp_path)
    a, b = np.eye(128, dtype=np.float32)[:2]
    check.save([a] * 5)
    with pytest.raises(FaceError):
        check.save([a] * 4 + [b])
    assert np.allclose(check.reference(), a)
