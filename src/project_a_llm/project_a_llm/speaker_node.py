"""Speak the Agent's replies using configurable Kokoro v1.1 neural TTS (with Windows fallback)."""
import base64
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import threading

import rclpy
from rclpy.node import Node
from std_msgs.msg import String

from project_a_llm.jarvis_tts import DEFAULT_TTS_SETTINGS, TtsSynthesizer, clean_spoken_text

WINDOWS_PLAY_WAV_SCRIPT = r"""
$ErrorActionPreference = 'Stop'
[Console]::InputEncoding = [Text.UTF8Encoding]::new($false)
$wavPath = [Console]::In.ReadToEnd().Trim()
$player = New-Object System.Media.SoundPlayer $wavPath
try { $player.PlaySync() } finally { $player.Dispose() }
"""


class Speaker(Node):
    def __init__(self):
        super().__init__("workbench_speaker")
        self.tts = TtsSynthesizer()
        threading.Thread(target=self.tts.warm_up, daemon=True).start()
        self.create_subscription(String, "/project_a/speech/command", self.play, 10)

    def _play_wav(self, wav_path: Path) -> None:
        if shutil.which("paplay"):
            cmd = ["paplay"]
            if os.getenv("PROJECT_A_TTS_SINK"):
                cmd += ["--device", os.environ["PROJECT_A_TTS_SINK"]]
            subprocess.run(cmd + [str(wav_path)], check=True, timeout=180)
            return
        win_path = subprocess.check_output(["wslpath", "-w", str(wav_path)], text=True).strip()
        cmd = [
            "powershell.exe", "-NoProfile", "-NonInteractive", "-EncodedCommand",
            base64.b64encode(WINDOWS_PLAY_WAV_SCRIPT.encode("utf-16-le")).decode("ascii"),
        ]
        subprocess.run(cmd, input=win_path.encode("utf-8"), check=True, timeout=180)

    def play(self, msg):
        try:
            event = json.loads(msg.data)
            if not isinstance(event, dict) or not isinstance(event.get("text"), str):
                raise ValueError("缺少語音文字")
            text = clean_spoken_text(event["text"])
            if not text:
                raise ValueError("語音文字為空")
            overrides = {k: event[k] for k in DEFAULT_TTS_SETTINGS if k in event}
            with tempfile.TemporaryDirectory(prefix="speaker-tts-") as tmpdir:
                wav = Path(tmpdir) / "speech.wav"
                info = self.tts.synthesize_to_file(text, wav, overrides or None)
                self._play_wav(wav)
            self.get_logger().info(
                f"播報完成 {event.get('utterance_id', '')} ({info['engine_used']})"
            )
        except (ValueError, OSError, subprocess.SubprocessError, RuntimeError) as error:
            self.get_logger().error(
                f"播報失敗：{error}"
                if not isinstance(error, subprocess.CalledProcessError)
                else f"語音播放程序退出碼 {error.returncode}"
            )


def main():
    rclpy.init()
    node = Speaker()
    try:
        rclpy.spin(node)
    except KeyboardInterrupt:
        pass
    finally:
        node.tts.close()
        node.destroy_node()
        rclpy.try_shutdown()
