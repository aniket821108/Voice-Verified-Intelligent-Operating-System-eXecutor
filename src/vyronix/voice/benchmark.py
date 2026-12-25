"""Offline evaluation against a local DPAPI profile, never issuing credentials."""

import argparse
import hashlib
from pathlib import Path

import numpy as np
import soundfile as sf
from scipy.stats import beta

from vyronix.config import get_settings
from vyronix.voice.engine import RATE, Engine, unit


def upper(errors: int, trials: int) -> float:
    """One-sided exact 95% binomial upper confidence bound."""
    if not 0 <= errors <= trials or not trials:
        raise ValueError("A nonempty set of trials is required.")
    return 1.0 if errors == trials else float(beta.ppf(0.95, errors + 1, trials - errors))


def evaluate(root: Path) -> None:
    import win32crypt

    cfg = get_settings()
    data = cfg.resolved_data_dir
    _, blob = win32crypt.CryptUnprotectData(
        (data / "voice_profile.bin").read_bytes(), None, None, None, 1
    )
    reference = unit(np.frombuffer(blob, dtype=np.float32))
    engine = Engine(data / "models")
    seen = set()
    print(f"Acceptance threshold {cfg.min_speaker_confidence:.3f}")
    for kind, label in [("owner", "FRR"), ("other", "FAR")]:
        paths = sorted((root / kind).rglob("*.wav"))
        if not paths:
            raise ValueError(f"No {kind} WAV files found.")
        errors = 0
        for path in paths:
            audio, rate = sf.read(path, dtype="float32")
            if rate != RATE or audio.ndim != 1 or not RATE <= audio.size <= 12 * RATE:
                raise ValueError(f"Expected mono 16 kHz, 1-12 seconds: {path.name}")
            digest = hashlib.sha256(audio.tobytes()).digest()
            if digest in seen:
                raise ValueError("Repeated audio found. Use independent test recordings.")
            seen.add(digest)
            match = float(engine.embed(audio) @ reference) >= cfg.min_speaker_confidence
            errors += int(match != (kind == "owner"))
        n = len(paths)
        print(f"{label}: {errors}/{n} = {errors / n:.2%}, 95% upper bound {upper(errors, n):.3%}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path, help="Folder containing owner/ and other/ WAV files")
    evaluate(parser.parse_args().root)
