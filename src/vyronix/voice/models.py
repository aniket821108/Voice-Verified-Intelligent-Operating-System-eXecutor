"""Download model files explicitly. Runtime inference stays offline."""

import hashlib
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import httpx

from vyronix.config import get_settings

WHISPER = (
    "https://huggingface.co/Systran/faster-whisper-base.en/resolve/"
    "3d3d5dee26484f91867d81cb899cfcf72b96be6c/"
)
ECAPA = (
    "https://huggingface.co/speechbrain/spkrec-ecapa-voxceleb/resolve/"
    "0f99f2d0ebe89ac095bcc5903c4dd8f72b367286/"
)
WAKE = "https://github.com/dscripka/openWakeWord/releases/download/v0.5.1/"
KOKORO = "https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0/"
ZOO = "https://media.githubusercontent.com/media/opencv/opencv_zoo/main/models/"
MINILM = (
    "https://huggingface.co/sentence-transformers/all-MiniLM-L6-v2/resolve/"
    "1110a243fdf4706b3f48f1d95db1a4f5529b4d41/"
)
FILES = {
    "minilm/tokenizer.json": MINILM,
    "minilm/model_quint8_avx2.onnx": MINILM + "onnx/",
    "face_detection_yunet_2023mar.onnx": ZOO + "face_detection_yunet/",
    "face_recognition_sface_2021dec.onnx": ZOO + "face_recognition_sface/",
    "embedding_model.ckpt": ECAPA,
    "whisper/model.bin": WHISPER,
    "whisper/config.json": WHISPER,
    "whisper/tokenizer.json": WHISPER,
    "whisper/vocabulary.txt": WHISPER,
    "kokoro-v1.0.int8.onnx": KOKORO,
    "voices-v1.0.bin": KOKORO,
    "embedding_model.onnx": WAKE,
    "melspectrogram.onnx": WAKE,
    "hey_jarvis_v0.1.onnx": WAKE,
}


HASHES = {
    "minilm/tokenizer.json": "be50c3628f2bf5bb5e3a7f17b1f74611b2561a3a27eeab05e5aa30f411572037",
    "minilm/model_quint8_avx2.onnx": (
        "b941bf19f1f1283680f449fa6a7336bb5600bdcd5f84d10ddc5cd72218a0fd21"
    ),
    "face_detection_yunet_2023mar.onnx": (
        "8f2383e4dd3cfbb4553ea8718107fc0423210dc964f9f4280604804ed2552fa4"
    ),
    "face_recognition_sface_2021dec.onnx": (
        "0ba9fbfa01b5270c96627c4ef784da859931e02f04419c829e83484087c34e79"
    ),
    "embedding_model.ckpt": "0575cb64845e6b9a10db9bcb74d5ac32b326b8dc90352671d345e2ee3d0126a2",
    "embedding_model.onnx": "70d164290c1d095d1d4ee149bc5e00543250a7316b59f31d056cff7bd3075c1f",
    "hey_jarvis_v0.1.onnx": "94a13cfe60075b132f6a472e7e462e8123ee70861bc3fb58434a73712ee0d2cb",
    "kokoro-v1.0.int8.onnx": "6e742170d309016e5891a994e1ce1559c702a2ccd0075e67ef7157974f6406cb",
    "melspectrogram.onnx": "ba2b0e0f8b7b875369a2c89cb13360ff53bac436f2895cced9f479fa65eb176f",
    "voices-v1.0.bin": "bca610b8308e8d99f32e6fe4197e7ec01679264efed0cac9140fe9c29f1fbf7d",
    "whisper/config.json": "f3bc3821e9fc76a27bae538e11ae5b677dcdd352b4600429ce7951d398569aeb",
    "whisper/model.bin": "2a166925539a16005f14ff328359f9b9adb9dc4fb631bb3b227526862e93e2ef",
    "whisper/tokenizer.json": "929c5252409436dce1b38a75d1abbcb5e132d170d8e324e4e04ed915fa2d22df",
    "whisper/vocabulary.txt": "ff77588746d3a2595d32ab5b69ffd7b95ce2441ac57533cb66fc3eb575a115cf",
}


def valid(path: Path, name: str) -> bool:
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest() == HASHES[name]


def download(name: str) -> None:
    path = get_settings().resolved_data_dir / "models" / name
    if path.is_file() and valid(path, name):
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    partial = Path(str(path) + ".part")
    with httpx.stream("GET", FILES[name] + path.name, follow_redirects=True, timeout=90) as r:
        if r.status_code != 200:
            raise RuntimeError(f"Failed to download {name} (HTTP {r.status_code})")
        with partial.open("wb") as f:
            for chunk in r.iter_bytes():
                f.write(chunk)
    if not valid(partial, name):
        raise RuntimeError(f"Checksum mismatch for {name}")
    partial.replace(path)
    print("Installed", name, flush=True)


if __name__ == "__main__":
    with ThreadPoolExecutor(max_workers=4) as pool:
        list(pool.map(download, FILES))
