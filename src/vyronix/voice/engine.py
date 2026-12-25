"""CPU-only voice engines. No microphone access or model fetching at import time."""

from collections import deque
from functools import cached_property
from pathlib import Path
from threading import Event
from typing import Any

import numpy as np
from scipy.signal import butter, resample_poly, sosfilt

from vyronix.voice.wake import wake_command

RATE = 16000
FRAME = 1280
FILTER = butter(4, [80, 7500], btype="bandpass", fs=RATE, output="sos")


class VoiceError(Exception):
    """A safe, actionable message for the dashboard."""


def unit(vector: np.ndarray) -> np.ndarray:
    v = np.asarray(vector, dtype=np.float32).reshape(-1)
    norm = np.linalg.norm(v)
    if v.size != 192 or not np.isfinite(norm) or norm < 1e-6:
        raise VoiceError("Invalid speaker embedding.")
    return v / norm


def centroid(samples: list[np.ndarray]) -> np.ndarray:
    if len(samples) != 5:
        raise VoiceError("Five samples required.")
    vectors = np.stack([unit(s) for s in samples])
    if len(np.unique(vectors, axis=0)) != 5:
        raise VoiceError("Repeated sample. Please speak each phrase separately.")
    ref = unit(vectors.mean(axis=0))
    if np.min(vectors @ ref) < 0.65:
        raise VoiceError("Inconsistent samples. Retry in a quieter room.")
    return ref


def is_wake(text: str) -> bool:
    return wake_command(text) == ""


def speech_only(audio: np.ndarray) -> np.ndarray:
    """Give enrollment and verification the same speech boundaries and signal level."""
    from faster_whisper.vad import get_speech_timestamps

    if audio.ndim != 1 or not audio.size or not np.isfinite(audio).all():
        raise VoiceError("Invalid microphone signal. Check your input device.")
    # Let the detector see a complete end-of-speech even for tightly cut clips.
    audio = np.pad(audio, (0, RATE // 2))
    regions = get_speech_timestamps(
        audio, min_speech_duration_ms=150, min_silence_duration_ms=350, speech_pad_ms=64
    )
    if not regions:
        raise VoiceError("No clear voice detected. Check your microphone and background noise.")
    speech = np.concatenate([audio[r["start"] : r["end"]] for r in regions])
    if len(speech) < RATE:
        raise VoiceError("Too little speech. Use a full sentence lasting three to five seconds.")
    if np.mean(np.abs(speech) >= 0.995) > 0.005:
        raise VoiceError("Audio is distorted. Move a little farther from the microphone.")
    rms = float(np.sqrt(np.mean(speech**2)))
    if rms < 0.002:
        raise VoiceError("Voice too quiet. Move closer or raise the microphone level.")
    return speech * min(0.08 / rms, 0.95 / float(np.abs(speech).max()))


def combine_checks(
    ref: np.ndarray, first: np.ndarray, second: np.ndarray, minimum: float
) -> float | None:
    """Pool two distinct, consistent samples. Never rescue a rejected sample."""
    a, b = unit(first), unit(second)
    similarity = float(a @ b)
    if similarity >= 0.99999 or similarity < 0.50:
        return None
    if min(float(ref @ a), float(ref @ b)) < minimum:
        return None
    return float(np.clip(ref @ unit(a + b), -1, 1))


class Engine:
    def __init__(self, root: Path) -> None:
        self.root = root

    @cached_property
    def speaker(self) -> tuple[Any, Any, Any]:
        import torch
        from speechbrain.lobes.features import Fbank
        from speechbrain.lobes.models.ECAPA_TDNN import ECAPA_TDNN
        from speechbrain.processing.features import InputNormalization

        torch.set_num_threads(min(4, torch.get_num_threads()))
        net = ECAPA_TDNN(
            input_size=80,
            channels=[1024, 1024, 1024, 1024, 3072],
            kernel_sizes=[5, 3, 3, 3, 1],
            dilations=[1, 2, 3, 4, 1],
            attention_channels=128,
            lin_neurons=192,
        )
        net.load_state_dict(
            torch.load(self.root / "embedding_model.ckpt", map_location="cpu", weights_only=True)
        )
        return (
            Fbank(n_mels=80),
            InputNormalization(norm_type="sentence", std_norm=False),
            net.eval(),
        )

    def embed(self, audio: np.ndarray) -> np.ndarray:
        import torch

        features, normalize, net = self.speaker
        filtered = sosfilt(FILTER, speech_only(audio)).astype("float32")
        with torch.inference_mode():
            values = features(torch.from_numpy(filtered).unsqueeze(0))
            return unit(net(normalize(values, torch.ones(1))).numpy())

    @cached_property
    def whisper(self) -> Any:
        from faster_whisper import WhisperModel

        return WhisperModel(
            str(self.root / "whisper"),
            device="cpu",
            compute_type="int8",
            local_files_only=True,
            cpu_threads=4,
        )

    def transcribe(self, audio: np.ndarray, *, wake: bool = False) -> str:
        segments, _ = self.whisper.transcribe(
            audio,
            language="en",
            beam_size=2,
            condition_on_previous_text=False,
            hotwords="Vyronix, Vyronex, Notepad" if wake else None,
        )
        return " ".join(s.text.strip() for s in segments).strip()

    @cached_property
    def detector(self) -> Any:
        from openwakeword.model import Model

        return Model(
            wakeword_models=[str(self.root / "hey_jarvis_v0.1.onnx")],
            inference_framework="onnx",
            melspec_model_path=str(self.root / "melspectrogram.onnx"),
            embedding_model_path=str(self.root / "embedding_model.onnx"),
        )

    @cached_property
    def synthesizer(self) -> Any:
        from kokoro_onnx import Kokoro

        return Kokoro(str(self.root / "kokoro-v1.0.int8.onnx"), str(self.root / "voices-v1.0.bin"))

    def speak(self, text: str, stop: Event) -> None:
        import sounddevice as sd

        samples, rate = self.synthesizer.create(text, voice="af_heart", lang="en-us")
        for attempt in range(2):
            if stop.is_set():
                return
            try:
                output_rate = (
                    rate
                    if not attempt
                    else int(sd.query_devices(kind="output")["default_samplerate"])
                )
                data = samples if output_rate == rate else resample_poly(samples, output_rate, rate)
                with sd.OutputStream(samplerate=output_rate, channels=1, dtype="float32") as stream:
                    for offset in range(0, len(data), 2048):
                        if stop.is_set():
                            stream.abort()
                            return
                        stream.write(
                            np.ascontiguousarray(data[offset : offset + 2048], dtype=np.float32)
                        )
                return
            except sd.PortAudioError:
                if attempt:
                    raise
                stop.wait(0.25)

    def capture(self, stop: Event, *, wake: str = "", ready: Any = None) -> np.ndarray:
        import sounddevice as sd

        detector = self.detector if wake == "jarvis" else None
        if detector:
            detector.reset()
        for attempt in range(2):
            if stop.is_set():
                raise VoiceError("Stopped.")
            try:
                rate = (
                    RATE
                    if not attempt
                    else int(sd.query_devices(kind="input")["default_samplerate"])
                )
                size = round(rate * FRAME / RATE)
                with sd.InputStream(
                    samplerate=rate, channels=1, dtype="float32", blocksize=size
                ) as mic:
                    if ready:
                        ready()

                    def read(size: int = size, rate: int = rate) -> np.ndarray:
                        data, overflow = mic.read(size)
                        if overflow:
                            raise VoiceError("Microphone overflow. Please retry.")
                        mono = data[:, 0].copy()
                        return mono if rate == RATE else resample_poly(mono, FRAME, size)

                    return segment(read, stop, detector, bool(wake))
            except sd.PortAudioError as exc:
                if attempt:
                    raise VoiceError(
                        "Cannot read the microphone. Check Windows microphone access, "
                        "the default input device and other apps using it."
                    ) from exc
                stop.wait(0.25)
        raise VoiceError("Microphone unavailable.")


def segment(read: Any, stop: Event, detector: Any = None, wake: bool = False) -> np.ndarray:
    lead = deque(maxlen=4)
    frames = []
    silent = voiced = 0
    recent_activity = deque(maxlen=5)
    floor = 0.002
    short_speech = False
    for _ in range(375 if wake else 188):
        if stop.is_set():
            raise VoiceError("Stopped.")
        frame = read()
        energy = float(np.sqrt(np.mean(frame**2)))
        active = energy > max(0.005, floor * 2.5)
        if not active and not frames:
            floor = 0.95 * floor + 0.05 * energy
        if detector is not None:
            # The wake model can peak a few frames after the last syllable.
            recent_activity.append(active)
            scores = detector.predict((np.clip(frame, -1, 1) * 32767).astype(np.int16))
            if any(recent_activity) and max(scores.values(), default=0) > 0.85:
                return frame
            continue
        if not frames:
            lead.append(frame)
            if not active:
                continue
            frames.extend(lead)
        else:
            frames.append(frame)
        voiced += int(active)
        silent = 0 if active else silent + 1
        if silent >= 9 or len(frames) >= 150:
            if voiced >= (4 if wake else 10):
                return np.concatenate(frames)
            short_speech |= voiced >= 3
            frames.clear()
            lead.clear()
            silent = voiced = 0
    if short_speech:
        raise VoiceError("Speech was too short or quiet. Try a full sentence closer to the mic.")
    raise VoiceError("No clear speech detected. Check the microphone and retry.")
