"""Local one-to-one face checks. Camera frames live only during a capture."""

from __future__ import annotations

import time
from pathlib import Path
from threading import Event
from typing import Any


class FaceError(Exception):
    """User-facing camera or face verification error."""


def normalized(vector: Any) -> Any:
    import numpy as np

    values = np.asarray(vector, dtype=np.float32).reshape(-1)
    length = np.linalg.norm(values)
    if values.size != 128 or not np.isfinite(length) or length < 1e-6:
        raise FaceError("Invalid face sample. Face the camera in even light.")
    return values / length


class FaceCheck:
    def __init__(self, root: Path) -> None:
        self.path = root / "face_profile.bin"
        self.models = root / "models"
        self.detector: Any = None
        self.recognizer: Any = None

    def load_models(self) -> None:
        import cv2

        if self.recognizer is None:
            self.detector = cv2.FaceDetectorYN.create(
                str(self.models / "face_detection_yunet_2023mar.onnx"), "", (640, 480), 0.88
            )
            self.recognizer = cv2.FaceRecognizerSF.create(
                str(self.models / "face_recognition_sface_2021dec.onnx"), ""
            )

    def extract(self, frame: Any) -> Any:
        import cv2

        height, width = frame.shape[:2]
        self.detector.setInputSize((width, height))
        _, faces = self.detector.detect(frame)
        if faces is None or not len(faces):
            return None
        if len(faces) != 1:
            raise FaceError("Multiple faces detected. Only the enrolled user should be visible.")
        face = faces[0]
        if min(face[2:4]) < 90:
            return None
        aligned = self.recognizer.alignCrop(frame, face)
        gray = cv2.cvtColor(aligned, cv2.COLOR_BGR2GRAY)
        if not 35 < gray.mean() < 225 or cv2.Laplacian(gray, cv2.CV_64F).var() < 20:
            return None
        return normalized(self.recognizer.feature(aligned))

    def capture(self, stop: Event, count: int) -> list[Any]:
        import cv2

        self.load_models()
        samples = []
        camera = cv2.VideoCapture(0, cv2.CAP_DSHOW)
        try:
            if not camera.isOpened():
                raise FaceError("Camera unavailable. Check Windows permissions and other apps.")
            deadline = time.monotonic() + 10
            while time.monotonic() < deadline and not stop.is_set():
                ok, frame = camera.read()
                if not ok:
                    raise FaceError("Camera stopped responding. Check your camera settings.")
                sample = self.extract(frame)
                if sample is not None:
                    samples.append(sample)
                    if len(samples) == count:
                        return samples
                    stop.wait(0.25)
            raise FaceError("No clear face. Look at the camera in better light and try again.")
        finally:
            camera.release()

    def reference(self) -> Any:
        import numpy as np
        import win32crypt

        try:
            _, blob = win32crypt.CryptUnprotectData(self.path.read_bytes(), None, None, None, 1)
            return normalized(np.frombuffer(blob, dtype=np.float32))
        except Exception as exc:
            raise FaceError("Cannot read the enrolled face on this Windows account.") from exc

    def save(self, samples: list[Any]) -> None:
        import numpy as np
        import win32crypt

        if len(samples) != 5:
            raise FaceError("Five face samples required.")
        vectors = np.stack([normalized(s) for s in samples])
        if np.min(vectors @ vectors.T) < 0.5:
            raise FaceError("Face samples inconsistent. Retry with only your face visible.")
        reference = normalized(vectors.mean(axis=0))
        blob = win32crypt.CryptProtectData(reference.tobytes(), "VYRONIX face", None, None, None, 1)
        temp = self.path.with_suffix(".tmp")
        try:
            temp.write_bytes(blob)
            temp.replace(self.path)
        finally:
            temp.unlink(missing_ok=True)

    def verify(self, stop: Event) -> None:
        reference = self.reference()
        samples = self.capture(stop, 3)
        if len(samples) != 3 or any(float(reference @ normalized(s)) < 0.5 for s in samples):
            raise FaceError("Face did not match. No action taken.")
