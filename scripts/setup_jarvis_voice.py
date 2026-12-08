#!/usr/bin/env python3
"""Install the official offline wake-word and Kokoro v1.1 TTS models in the ASR venv."""
import os
from pathlib import Path
import subprocess
import tarfile
from urllib.request import urlretrieve

KWS_NAME = "sherpa-onnx-kws-zipformer-gigaspeech-3.3M-2024-01-01"
TTS_VARIANT = os.getenv("PROJECT_A_TTS_SETUP_MODEL", "kokoro-multi-lang-v1_1")


def safe_extract(archive: Path, root: Path) -> None:
    with tarfile.open(archive) as tar:
        for member in tar.getmembers():
            target = (root / member.name).resolve()
            if not target.is_relative_to(root.resolve()) or member.issym() or member.islnk():
                raise ValueError("Unsafe model archive member")
        tar.extractall(root)


def main():
    python = os.getenv(
        "PROJECT_A_ASR_PYTHON",
        "/home/ktliu/MakeNTU/emotion_robot_controller/voice_stt_remote/windows_desktop_server_bundle/.venv/bin/python",
    )
    subprocess.run([python, "-m", "pip", "install", "sherpa-onnx==2.0.1", "sentencepiece==0.2.3"], check=True)

    kws_root = Path.home() / ".cache/project_a/kws"
    kws_root.mkdir(parents=True, exist_ok=True)
    if not (kws_root / KWS_NAME / "tokens.txt").exists():
        archive = kws_root / (KWS_NAME + ".tar.bz2")
        urlretrieve(
            "https://github.com/k2-fsa/sherpa-onnx/releases/download/kws-models/" + KWS_NAME + ".tar.bz2",
            archive,
        )
        safe_extract(archive, kws_root)
        archive.unlink()
    print("Jarvis wake model ready:", kws_root / KWS_NAME)

    vad_root = Path.home() / ".cache/project_a/vad"
    vad_root.mkdir(parents=True, exist_ok=True)
    vad_model = vad_root / "silero_vad.onnx"
    if not vad_model.exists():
        urlretrieve(
            "https://github.com/k2-fsa/sherpa-onnx/releases/download/asr-models/silero_vad.onnx",
            vad_model,
        )
    print("Jarvis Silero VAD model ready:", vad_model)

    tts_root = Path.home() / ".cache/project_a/tts"
    tts_root.mkdir(parents=True, exist_ok=True)
    if not (tts_root / TTS_VARIANT / "voices.bin").exists():
        archive = tts_root / (TTS_VARIANT + ".tar.bz2")
        urlretrieve(
            "https://github.com/k2-fsa/sherpa-onnx/releases/download/tts-models/" + TTS_VARIANT + ".tar.bz2",
            archive,
        )
        safe_extract(archive, tts_root)
        archive.unlink()
    print("Jarvis Kokoro TTS model ready:", tts_root / TTS_VARIANT)


if __name__ == "__main__":
    main()
