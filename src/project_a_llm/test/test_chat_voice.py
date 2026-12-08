"""Wake admission, task end, progress and playback cancellation checks."""
import json
import subprocess
import threading
from types import SimpleNamespace
import pytest
from project_a_llm.chat_voice import VoiceLoop, normalize_utterance, task_finished


def voice():
    node = SimpleNamespace(lock=threading.RLock(), voice_event=lambda *a, **k: None,
        sessions={"s": {"busy": False, "phase": "idle", "turns": [
            {"turn_id": "t", "final": "筆在 A", "content": "", "error": ""}]}})
    result = VoiceLoop(node)
    result.sid = "s"
    return result


@pytest.mark.parametrize("phase,accepted", [("waiting_wake", True), ("speaking_final", True),
    ("interruption_reply", False), ("progress_speech", False), ("notice", False),
    ("processing", False), ("recognizing", False)])
def test_wake_only_standby_or_final_playback(phase, accepted):
    v = voice()
    v.status.update(phase=phase, interruptible=phase == "speaking_final")
    assert v.on_wake() is accepted
    assert v.wake_event.is_set() is accepted


def test_noninterruptible_final_playback_rejects_wake():
    v = voice()
    v.status.update(phase="speaking_final", interruptible=False)
    assert not v.on_wake()
    assert not v.wake_event.is_set()


def test_name_prefix_and_task_end():
    assert normalize_utterance("Hey Computer，我的筆在哪？", "Computer") == "我的筆在哪？"
    assert normalize_utterance("Hey Jarvis，我的筆在哪？") == "我的筆在哪？"
    assert normalize_utterance("Jarvis") == ""
    assert task_finished("任務結束。")
    assert task_finished("好的，任務結束，謝謝。")
    assert not task_finished("任務結束是什麼意思？")


def test_slow_model_announces_once():
    v = voice()
    v.node.sessions["s"]["busy"] = True
    spoken = []
    v.speak = lambda text, *a, **k: spoken.append(text)
    threading.Timer(4.4, lambda: v.node.sessions["s"].update(busy=False)).start()
    assert v.wait_for_answer("t")["final"] == "筆在 A"
    assert spoken == ["我還在處理，請稍等一下。"]


def test_stop_drops_pending_speech():
    v = voice()
    v.stop_event.set()
    assert v.wait_for_answer("t") is None
    assert v.speak("不應播出") is False


def test_interrupt_kills_playback_process(monkeypatch):
    v = voice()
    killed = []
    def communicate(**kwargs):
        v.wake_event.set()
        raise subprocess.TimeoutExpired("paplay", 0.1)
    proc = SimpleNamespace(communicate=communicate, poll=lambda: None,
                           kill=lambda: killed.append(True), wait=lambda: 0)
    monkeypatch.setattr("project_a_llm.chat_voice.subprocess.Popen", lambda *a, **k: proc)
    assert v.run_process(["paplay", "test.wav"], interruptible=True) is False
    assert killed == [True]


def test_telemetry_does_not_overwrite_wake_phase():
    v = voice()
    v.status.update(active=True, phase="waiting_wake")
    v.telemetry(dict(phase="telemetry", rms=.02, confidence=None, kws_enabled=True))
    s = v.snapshot("s")
    assert s["phase"] == "waiting_wake"
    assert s["diagnostics"]["confidence"] is None
    assert s["diagnostics"]["age_seconds"] < 1
    assert v.on_wake()


@pytest.mark.parametrize("threshold,name", [(0,"Jarvis"),(1,"Jarvis"),(True,"Jarvis"),(.25,"小賈"),(.25,""),(.25,"a/b")])
def test_invalid_wake_settings_rejected(threshold, name):
    with pytest.raises(ValueError):
        voice().start("s", False, threshold, name)


def test_spoken_introduction_uses_wake_name_without_enabling_detection():
    v = voice()
    v.wake_name = "Computer"
    commands, synthesized, played = [], [], []
    v.command = lambda **data: commands.append(data)
    v.synthesize_segment = lambda text, wav, interruptible=False: (
        synthesized.append((text, interruptible)) or True)
    v.run_process = lambda cmd, data=None, interruptible=False, timeout=None: (
        played.append(interruptible) or True)

    assert v.speak("我是 Computer，你的智慧工作台助理。", "speaking_final", interruptible=True)
    assert synthesized == [("我是 Computer，你的智慧工作台助理。", False)]
    assert played == [False]
    assert all(not call["enabled"] for call in commands)
    synthesized.clear()
    played.clear()
    assert v.speak("請叫 Computer。", "speaking_final", interruptible=True)
    assert synthesized == [("請叫 助理。", True)]
    assert played == [True]


def test_pipelined_multi_clause_stops_on_interruption():
    v = voice()
    segments_played = []
    v.command = lambda **data: None
    v.synthesize_segment = lambda text, wav, interruptible=False: (wav.write_bytes(b"RIFF") or True)
    def fake_play(cmd, data=None, interruptible=False, timeout=None):
        segments_played.append(cmd[-1])
        return False  # Simulate wake-word interruption during first clause
    v.run_process = fake_play
    import os
    os.environ["PROJECT_A_TTS_SPLIT_CLAUSES"] = "1"
    try:
        long_reply = "好的員工A，已經把 A 區的筆和橡皮擦放到工作檯桌面了。還需要其他幫忙嗎？"
        assert v.speak(long_reply, "speaking_final", interruptible=True) is False
        assert len(segments_played) == 1
    finally:
        os.environ.pop("PROJECT_A_TTS_SPLIT_CLAUSES", None)
