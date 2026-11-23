"""Real ROS transport and installed mock entry point; deterministic model, no DB writes."""
import json
import subprocess
import time

import rclpy
from project_a_llm.chat_node import ChatNode


def main():
    rclpy.init(args=["--ros-args", "-p", "use_speaker_identity:=true"])
    node = ChatNode()
    seen = []

    class Model:
        def stream(self, messages, *args):
            seen.append(list(messages))
            return {"role": "assistant", "content": "收到"}

    node.model = Model()
    process = subprocess.Popen(["ros2", "run", "project_a_llm", "mock_speaker",
        "--ros-args", "-p", "user_id:=U_A", "-p", "azimuth_deg:=30.0"])
    try:
        deadline = time.monotonic() + 15
        while node.speaker_identity.snapshot()["user_id"] != "U_A":
            assert time.monotonic() < deadline, "No identity topic received"
            rclpy.spin_once(node, timeout_sec=0.1)
        sid = node.new_session("manual_ignored")

        def turn(text):
            node.submit(sid, text, False)
            deadline = time.monotonic() + 5
            while node.sessions[sid]["busy"]:
                assert time.monotonic() < deadline
                time.sleep(0.01)

        turn("A 的第一句")
        assert "U_A" in seen[-1][0]["content"]
        assert '"azimuth_deg": 30.0' in seen[-1][0]["content"]
        # Stop publisher before controlled switch/expiry checks.
        process.terminate()
        process.wait(timeout=5)
        node.speaker_identity.update(dict(user_id="U_B", location="left",
            azimuth_deg=45.0, timestamp=time.time(), source="mock"))
        turn("B 的第一句")
        assert len(seen[-1]) == 2, "Speaker A history leaked to B"
        node.speaker_identity.update(dict(user_id="U_A", location="front",
            azimuth_deg=0.0, timestamp=time.time(), source="mock"))
        turn("A 的第二句")
        assert len(seen[-1]) == 4
        node.speaker_identity.latest["timestamp"] -= 10
        turn("未知使用者")
        assert len(seen[-1]) == 2
        assert node.sessions[sid]["turns"][-1]["actor"] == ""
        print(json.dumps({"topic": "passed", "model_context": "passed",
                          "speaker_history_isolation": "passed", "expiry": "passed"}))
    finally:
        if process.poll() is None:
            process.terminate()
            process.wait(timeout=5)
        node.destroy_node()
        rclpy.shutdown()


if __name__ == "__main__":
    main()
