"""Persistent ASR + streaming keyword + Silero/adaptive VAD worker; stdin/stdout JSON protocol."""
import json
import os
from pathlib import Path
import subprocess
import sys
import threading
import time
from collections import deque

OUTPUT = threading.Lock()
PROTOCOL_OUT = sys.stdout


def emit(phase, **fields):
    with OUTPUT:
        print(json.dumps(dict(phase=phase, **fields), ensure_ascii=False), file=PROTOCOL_OUT, flush=True)


def _load_silero_vad():
    vad_file = Path(
        os.getenv("PROJECT_A_VAD_MODEL", str(Path.home() / ".cache/project_a/vad/silero_vad.onnx"))
    )
    if not vad_file.is_file():
        return None
    try:
        import sherpa_onnx
        cfg = sherpa_onnx.VadModelConfig(
            silero_vad=sherpa_onnx.SileroVadModelConfig(
                model=str(vad_file),
                threshold=0.32,
                min_silence_duration=0.4,
                min_speech_duration=0.15,
                window_size=512,
            ),
            sample_rate=16000,
            num_threads=1,
        )
        return sherpa_onnx.VoiceActivityDetector(cfg, buffer_size_in_seconds=20)
    except Exception:
        return None


class AudioInput:
    def __init__(self, np, spotter):
        self.np, self.spotter = np, spotter
        self.vad = _load_silero_vad()
        self.vad_lock = threading.Lock()
        self.condition = threading.Condition()
        self.kws_lock = threading.Lock()
        self.frames = deque(maxlen=400)
        self.seq = self.wake_seq = self.wake_at = 0
        self.enabled = False
        self.error = None
        self.last_telemetry = self.last_hit = 0
        self.hit_count = 0
        self.noise_rms = 0.0004
        self.explicit_rms = os.getenv("PROJECT_A_VOICE_RMS")
        source = os.getenv('PROJECT_A_VOICE_SOURCE', 'RDPSource')
        self.source = os.getenv('PROJECT_A_VOICE_SOURCE_LABEL', source)
        command = json.loads(os.getenv('PROJECT_A_VOICE_CAPTURE_COMMAND', 'null')) or [
            'parec', '--raw', '--latency-msec=100', '--format=s16le', '--channels=1', '--rate=16000', '--device', source]
        self.proc = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        threading.Thread(target=self.read, daemon=True).start()

    def effective_threshold(self) -> float:
        if self.explicit_rms is not None:
            return float(self.explicit_rms)
        # Adapt automatically down to -70 dBFS (0.0003) for quiet mics while staying 4.5x above noise floor.
        return round(max(0.0003, min(0.010, self.noise_rms * 4.5)), 6)

    def _is_speech_frame(self, samples, rms: float, threshold: float) -> bool:
        if self.vad is not None:
            with self.vad_lock:
                if rms >= threshold * 0.65:
                    gain = min(80.0, 0.08 / max(rms, 1e-5)) if rms < 0.05 else 1.0
                    boosted = self.np.clip(samples * gain, -1.0, 1.0)
                    self.vad.accept_waveform(boosted)
                    vad_hit = bool(self.vad.is_speech_detected())
                    while not self.vad.empty():
                        self.vad.pop()
                    if vad_hit:
                        return True
                else:
                    self.vad.accept_waveform(samples)
                    while not self.vad.empty():
                        self.vad.pop()
        return rms >= threshold

    def enable_wake(self, enabled):
        with self.kws_lock:
            self.enabled = enabled
            self.spotter.reset()

    def read(self):
        try:
            while True:
                raw = self.proc.stdout.read(3200)
                if len(raw) != 3200:
                    message = ''
                    try:
                        self.proc.wait(timeout=1)
                        message = self.proc.stderr.read(1024).decode('utf-8', errors='replace').strip()
                    except subprocess.TimeoutExpired:
                        pass
                    raise RuntimeError('麥克風串流中斷（' + self.source + '）' + (': ' + message if message else ''))
                samples = self.np.frombuffer(raw, dtype="<i2").astype(self.np.float32)/32768
                rms = float(self.np.sqrt(self.np.mean(samples*samples)))
                peak = float(self.np.max(self.np.abs(samples)))
                # Track ambient noise floor on quiet frames only
                if rms < max(0.003, self.noise_rms * 2.5):
                    self.noise_rms = 0.96 * self.noise_rms + 0.04 * max(rms, 1e-5)
                with self.condition:
                    self.seq += 1
                    self.frames.append((self.seq, raw, rms))
                    self.condition.notify_all()
                with self.kws_lock:
                    if self.enabled and self.spotter.accept(samples):
                        self.enabled = False
                        self.wake_at = time.monotonic()
                        # Do not feed the wake word itself back into Chinese ASR.
                        self.wake_seq = self.seq
                        self.last_hit = time.time()
                        self.hit_count += 1
                        emit("wake", keyword=self.spotter.keyword)
                    if time.monotonic()-self.last_telemetry >= 0.5:
                        self.last_telemetry = time.monotonic()
                        emit("telemetry", source=self.source, keyword=self.spotter.keyword,
                             rms=round(rms, 6), peak=round(peak, 6),
                             dbfs=round(20*float(self.np.log10(max(rms, 1e-6))), 1),
                             voice_rms_threshold=self.effective_threshold(),
                             wake_threshold=self.spotter.threshold, keyword_boost=1.5,
                             confidence=None, kws_enabled=self.enabled, audio_frames=self.seq,
                             decode_steps=self.spotter.decode_steps, hit_count=self.hit_count,
                             last_hit=self.last_hit, last_tokens=self.spotter.last_tokens)
        except Exception as error:
            self.error = str(error)
            emit("error", error=self.error)
            with self.condition:
                self.condition.notify_all()

    def capture(self, timeout=30, *, use_wake_buffer=True):
        np = self.np
        if self.vad is not None:
            with self.vad_lock:
                self.vad.reset()
        with self.condition:
            cursor = self.wake_seq if use_wake_buffer and time.monotonic()-self.wake_at < 2 else self.seq
            self.wake_at = 0
        chunks, pre = [], deque(maxlen=3)
        voiced = silence = 0
        max_rms = 0.0
        started = time.monotonic()
        emit("listening")
        while chunks or time.monotonic()-started < timeout:
            with self.condition:
                if self.error:
                    raise RuntimeError(self.error)
                frames = [(seq, raw, rms) for seq, raw, rms in self.frames if seq > cursor]
                if not frames:
                    self.condition.wait(0.15)
                    continue
            for seq, raw, rms in frames:
                cursor = seq
                if rms > max_rms:
                    max_rms = rms
                threshold = self.effective_threshold()
                samples = np.frombuffer(raw, dtype="<i2").astype(np.float32)/32768
                loud = self._is_speech_frame(samples, rms, threshold)
                if not chunks:
                    pre.append(raw)
                    if loud:
                        chunks.extend(pre)
                        voiced = 1
                        emit("recording")
                else:
                    chunks.append(raw)
                    voiced += int(loud)
                    silence = 0 if loud else silence+1
                    end_silence = int(os.getenv("PROJECT_A_SILENCE_FRAMES", "7")) if voiced >= 4 else 10
                    if silence >= end_silence or len(chunks) >= 150:
                        utterance = np.frombuffer(b"".join(chunks), dtype="<i2").astype(np.float32)/32768
                        if voiced < 2:
                            chunks.clear()
                            voiced = silence = 0
                            continue
                        # Auto-normalize quiet microphone speech before feeding Qwen3-ASR.
                        peak = float(np.max(np.abs(utterance)))
                        if 0.0003 <= peak < 0.35:
                            gain = min(100.0, 0.5 / peak)
                            utterance = np.clip(utterance * gain, -1.0, 1.0)
                        # Each frame is 100 ms. Exclude the silence used to end capture.
                        return utterance, time.time() - silence * 0.1, round(max_rms, 6)
        return None, None, round(max_rms, 6)

    def close(self):
        self.proc.terminate()
        try:
            self.proc.wait(timeout=2)
        except subprocess.TimeoutExpired:
            self.proc.kill()
            self.proc.wait()


def main():
    from contextlib import redirect_stdout
    emit("loading_asr")
    with redirect_stdout(sys.stderr):
        import numpy as np
        import torch
        from qwen_asr import Qwen3ASRModel
        device = os.getenv("PROJECT_A_ASR_DEVICE", "cuda:0" if torch.cuda.is_available() else "cpu")
        torch.set_num_threads(int(os.getenv("PROJECT_A_ASR_THREADS", "6")))
        model = Qwen3ASRModel.from_pretrained(
            os.getenv("PROJECT_A_ASR_MODEL", "Qwen/Qwen3-ASR-0.6B"), device_map=device,
            dtype=torch.bfloat16 if device.startswith("cuda") else torch.float32, max_new_tokens=256)
        # Pay lazy CUDA initialization before announcing readiness.
        model.transcribe(audio=(np.zeros(16000, dtype=np.float32), 16000), language="Chinese")
    audio_input = None
    emit("ready", device=device, model=os.getenv("PROJECT_A_ASR_MODEL", "Qwen/Qwen3-ASR-0.6B"))
    try:
        for line in sys.stdin:
            try:
                command = json.loads(line)
                if command.get("op") in ("wake", "listen") and not command.get("wav") and audio_input is None:
                    from chat_kws import JarvisSpotter
                    audio_input = AudioInput(np, JarvisSpotter())
                    emit("wake_ready")
                if command.get("op") == "wake":
                    audio_input.enable_wake(bool(command.get("enabled")))
                    continue
                if command.get("op") != "listen":
                    raise ValueError("未知音訊指令")
                audio = command.get("wav")
                speech_ended_at = None
                if not audio:
                    audio_input.enable_wake(False)
                    samples, speech_ended_at, max_rms = audio_input.capture(
                        float(command.get("timeout", 30)), use_wake_buffer=command.get("use_wake_buffer", True))
                    if samples is None:
                        emit("empty", max_rms=max_rms, threshold=audio_input.effective_threshold())
                        continue
                    audio = (samples, 16000)
                emit("recognizing")
                before = time.monotonic()
                with redirect_stdout(sys.stderr):
                    text = model.transcribe(audio=audio, language="Chinese")[0].text.strip()
                text = subprocess.run(["uconv", "-f", "UTF-8", "-t", "UTF-8", "-x",
                    "Simplified-Traditional"], input=text, text=True, capture_output=True, check=True).stdout
                emit("transcript" if text else "empty", text=text, speech_ended_at=speech_ended_at,
                     duration_ms=round((time.monotonic()-before)*1000))
            except Exception as error:
                emit("error", error=str(error))
    finally:
        if audio_input:
            audio_input.close()


if __name__ == "__main__":
    main()
