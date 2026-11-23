"""Admin HTTP -> real ROS parameters/topic, isolated DB/domain and log directory."""
import json
import os
from pathlib import Path
import signal
import sqlite3
import subprocess
import tempfile
import time
from urllib.error import HTTPError
from urllib.request import Request, ProxyHandler, build_opener


def main():
    root = Path(__file__).resolve().parents[3]
    with tempfile.TemporaryDirectory(prefix="admin-speaker-test-") as folder:
        database = Path(folder) / "workbench.sqlite3"
        with sqlite3.connect(f"file:{root / 'data/workbench.sqlite3'}?mode=ro", uri=True) as source:
            with sqlite3.connect(database) as target:
                source.backup(target)
        env = dict(os.environ, ROS_DOMAIN_ID="92", PROJECT_A_DB=str(database),
                   XDG_STATE_HOME=folder, PYTHONDONTWRITEBYTECODE="1")
        process = subprocess.Popen(["ros2", "run", "project_a_llm", "admin", "--ros-args",
            "-p", "port:=18865", "-p", "chat_port:=18867"], env=env, start_new_session=True)
        opener = build_opener(ProxyHandler({}))

        def api(path, data=None):
            request = Request("http://127.0.0.1:18865" + path,
                data=None if data is None else json.dumps(data).encode(),
                headers={"Content-Type": "application/json", "X-Workbench": "1"})
            with opener.open(request, timeout=15) as response:
                return json.load(response)

        def until(check):
            deadline = time.monotonic() + 30
            while time.monotonic() < deadline:
                try:
                    value = api("/api/state")
                    if check(value):
                        return value
                except OSError:
                    pass
                time.sleep(0.2)
            raise AssertionError("Admin state condition timed out")

        try:
            until(lambda s: "mock_speaker" in s["nodes"])
            api("/api/speaker", dict(user_id="U_A", location="左側", azimuth_deg=30.0))
            api("/api/control", dict(node="mock_speaker", action="start"))
            until(lambda s: s["speaker"]["observation"]["user_id"] == "U_A")
            api("/api/speaker", dict(user_id="U_B", location="右側", azimuth_deg=-45))
            state = until(lambda s: s["speaker"]["observation"]["user_id"] == "U_B")
            assert state["speaker"]["observation"]["azimuth_deg"] == -45.0
            assert state["speaker"]["observation"]["location"] == "右側"
            try:
                api("/api/speaker", dict(user_id="U_A", location="front", azimuth_deg=181))
                raise AssertionError("Invalid direction accepted")
            except HTTPError as error:
                assert error.code == 400
            assert api("/api/state")["speaker"]["config"]["user_id"] == "U_B"
            api("/api/control", dict(node="chat", action="start", use_speaker_identity=True))
            until(lambda s: s["nodes"]["chat"]["online"])
            result = subprocess.run(["ros2", "param", "get", "--no-daemon", "--spin-time", "2", "/workbench_chat", "use_speaker_identity"],
                                    env=env, capture_output=True, text=True, timeout=15, check=True)
            assert "True" in result.stdout, result.stdout
            api("/api/control", dict(node="chat", action="stop"))
            until(lambda s: not s["nodes"]["chat"]["online"])
            api("/api/control", dict(node="chat", action="start", use_speaker_identity=False))
            until(lambda s: s["nodes"]["chat"]["online"])
            result = subprocess.run(["ros2", "param", "get", "--no-daemon", "--spin-time", "2", "/workbench_chat", "use_speaker_identity"],
                                    env=env, capture_output=True, text=True, timeout=15, check=True)
            assert "False" in result.stdout, result.stdout
            api("/api/control", dict(node="mock_speaker", action="stop"))
            until(lambda s: s["speaker"]["observation"]["status"] == "unavailable")
            print("PASS: startup, atomic update, invalid input, Chat identity modes, stop/expiry")
        finally:
            os.killpg(process.pid, signal.SIGINT)
            try:
                process.wait(timeout=20)
            except subprocess.TimeoutExpired:
                os.killpg(process.pid, signal.SIGKILL)
                process.wait()


if __name__ == "__main__":
    main()
