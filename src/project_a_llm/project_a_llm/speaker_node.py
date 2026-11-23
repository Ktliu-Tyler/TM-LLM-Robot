"""Speak the Agent's Chinese replies through the Windows default output."""
import base64
import json
import subprocess

import rclpy
from rclpy.node import Node
from std_msgs.msg import String


# Only the fixed script is executable. Reply text is UTF-8 on standard input.
SCRIPT = """
$ErrorActionPreference = 'Stop'
[Console]::InputEncoding = [Text.UTF8Encoding]::new($false)
$text = [Console]::In.ReadToEnd()
Add-Type -AssemblyName System.Speech
$voice = New-Object System.Speech.Synthesis.SpeechSynthesizer
try {
    $voices = $voice.GetInstalledVoices() | Where-Object Enabled
    $chinese = $voices | Where-Object { $_.VoiceInfo.Culture.Name -eq 'zh-TW' }
    if (-not $chinese) {
        $chinese = $voices | Where-Object { $_.VoiceInfo.Culture.TwoLetterISOLanguageName -eq 'zh' }
    }
    if (-not $chinese) { throw 'Install a Windows Chinese speech voice first.' }
    $voice.SelectVoice(@($chinese)[0].VoiceInfo.Name)
    $voice.SetOutputToDefaultAudioDevice()
    $voice.Speak($text)
} finally { $voice.Dispose() }
"""
COMMAND = ["powershell.exe", "-NoProfile", "-NonInteractive", "-EncodedCommand",
           base64.b64encode(SCRIPT.encode("utf-16-le")).decode("ascii")]


class Speaker(Node):
    def __init__(self):
        super().__init__("workbench_speaker")
        self.create_subscription(String, "/project_a/speech/command", self.play, 10)

    def play(self, msg):
        try:
            event = json.loads(msg.data)
            if not isinstance(event, dict) or not isinstance(event.get("text"), str):
                raise ValueError("缺少語音文字")
            text = event["text"].strip()
            if not text:
                raise ValueError("語音文字為空")
            subprocess.run(COMMAND, input=text.encode(), check=True)
            self.get_logger().info(f"播報完成 {event.get('utterance_id', '')}")
        except (ValueError, OSError, subprocess.CalledProcessError) as error:
            self.get_logger().error(f"播報失敗：{error}" if not isinstance(
                error, subprocess.CalledProcessError) else f"Windows 語音程序退出碼 {error.returncode}")


def main():
    rclpy.init()
    node = Speaker()
    try:
        rclpy.spin(node)
    except KeyboardInterrupt:
        pass
    finally:
        node.destroy_node()
        rclpy.try_shutdown()
