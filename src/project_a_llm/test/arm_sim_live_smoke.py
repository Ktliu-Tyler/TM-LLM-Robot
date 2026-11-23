"""Real admin -> simulator lifecycle, ROS command/control/event/state; no hardware."""
import json
import os
from pathlib import Path
import signal
import sqlite3
import subprocess
import tempfile
import time
import uuid
from urllib.request import Request, ProxyHandler, build_opener

import rclpy
from rclpy.node import Node
from rclpy.qos import QoSProfile, DurabilityPolicy
from std_msgs.msg import String

from project_a_llm.arm_sim_core import PREFIX


def main():
    tracking = os.getenv('PROJECT_A_TEST_ARM_TRACKING') == '1'
    root = Path(__file__).resolve().parents[3]
    os.environ["ROS_DOMAIN_ID"] = "94"
    with tempfile.TemporaryDirectory(prefix="arm-sim-test-") as folder:
        database = Path(folder) / "workbench.sqlite3"
        with sqlite3.connect(f"file:{root / 'data/workbench.sqlite3'}?mode=ro", uri=True) as source:
            with sqlite3.connect(database) as target:
                source.backup(target)
        def dump():
            with sqlite3.connect(database) as connection:
                return list(connection.iterdump())
        before = dump()
        env = dict(os.environ, PROJECT_A_DB=str(database), XDG_STATE_HOME=folder, PYTHONDONTWRITEBYTECODE="1")
        process = subprocess.Popen(["ros2", "run", "project_a_llm", "admin", "--ros-args",
            "-p", "port:=18965", "-p", "chat_port:=18967", "-p", "arm_port:=18968"], env=env, start_new_session=True)
        opener = build_opener(ProxyHandler({}))
        def api(port, path, data=None):
            request = Request(f"http://127.0.0.1:{port}" + path,
                data=None if data is None else json.dumps(data).encode(),
                headers={"Content-Type":"application/json", "X-Workbench":"1", "X-Arm-Sim":"1"})
            with opener.open(request, timeout=10) as response:
                return json.load(response)
        rclpy.init()
        node = Node("arm_sim_test_client")
        events, states = [], []
        node.create_subscription(String, PREFIX+"/event", lambda m: events.append(json.loads(m.data)), 100)
        node.create_subscription(String, PREFIX+"/state", lambda m: states.append(json.loads(m.data)),
            QoSProfile(depth=1, durability=DurabilityPolicy.TRANSIENT_LOCAL))
        command = node.create_publisher(String, PREFIX+"/command", 10)
        control = node.create_publisher(String, PREFIX+"/control", 10)
        legacy = node.create_publisher(String, "/project_a/arm/command", 10)
        def until(check, seconds=30):
            end = time.monotonic()+seconds
            while time.monotonic()<end:
                rclpy.spin_once(node, timeout_sec=.05)
                try:
                    result = check()
                    if result:
                        return result
                except OSError:
                    pass
            raise AssertionError("Timed out waiting for simulator")
        def send(cmd, publisher=command, **fields):
            request = dict(schema_version="1.0", request_id=str(uuid.uuid4()), sent_at=time.time(), command=cmd, **fields)
            publisher.publish(String(data=json.dumps(request)))
            return request
        def terminal(rid):
            return next((e for e in reversed(events) if e["request_id"]==rid and e.get("event")=="task_completed"), None)
        try:
            until(lambda: api(18965,"/api/state"))
            api(18965,"/api/control",dict(node="state", action="start", mode="arm_simulation" if tracking else "normal"))
            api(18965,"/api/control",dict(node="arm_sim", action="start", accept_legacy=True))
            until(lambda: api(18968,"/api/state"))
            until(lambda: command.get_subscription_count() and control.get_subscription_count() and legacy.get_subscription_count())
            until(lambda: states)
            api(18968,"/api/world",dict(source="demo"))
            api(18968,"/api/config",dict(vision_sec=.1,motion_sec=.15,gripper_sec=.1))
            job = send("handover",object_id="P01",source_location="A1",target_location="工作檯桌面")
            result = until(lambda: terminal(job["request_id"]))
            assert result["outcome"]=="SUCCEEDED", result
            kinds=[e["event"] for e in events if e["request_id"]==job["request_id"]]
            assert all(k in kinds for k in ("object_found","pick_completed","place_completed"))
            command.publish(String(data=json.dumps(job)))
            until(lambda: any(e.get("replayed") for e in events))
            api(18968,"/api/config",dict(motion_sec=1))
            moving=send("handover",object_id="P01",source_location="工作檯桌面",target_location="A1")
            until(lambda: any(e["request_id"]==moving["request_id"] and e["phase"]=="LIFTING" for e in events))
            stop=send("emergency_stop",control)
            stopped=until(lambda: terminal(moving["request_id"]))
            assert stopped["outcome"]=="STOPPED" and stopped["held_object"]=="P01"
            if tracking:
                def db_position():
                    with sqlite3.connect(database) as db:
                        return db.execute("SELECT location FROM objects WHERE object_id='P01'").fetchone()[0]
                until(lambda: db_position()=='GRIPPER')
            until(lambda: states[-1]["state"]=="ESTOP")
            position=states[-1]["tcp_position_m"]
            start=time.monotonic()
            until(lambda: time.monotonic()-start>.4)
            assert states[-1]["tcp_position_m"]==position
            reset=send("reset_stop",control)
            until(lambda: any(e["request_id"]==reset["request_id"] and e["event"]=="control_completed" for e in events))
            api(18968,"/api/config",dict(motion_sec=.1))
            place=send("place",object_id="P01",target_location="A1")
            assert until(lambda: terminal(place["request_id"]))["outcome"]=="SUCCEEDED"
            legacy_id=str(uuid.uuid4())
            legacy_request = dict(utterance_id="legacy-demo",task_id=legacy_id,user_id="U_A",api="place_object",args=dict(object_id="P01",source_location="A1",target_location="交付區"))
            legacy.publish(String(data=json.dumps(legacy_request)))
            assert until(lambda: terminal(legacy_id))["outcome"]=="SUCCEEDED"
            legacy.publish(String(data=json.dumps(dict(legacy_request, user_id="U_B"))))
            until(lambda: any(e["request_id"]==legacy_id and e.get("error", {}).get("code")=="ID_CONFLICT" for e in events if e.get("error")))
            legacy.publish(String(data=json.dumps(legacy_request)))
            until(lambda: any(e["request_id"]==legacy_id and e.get("replayed") and e.get("outcome")=="SUCCEEDED" for e in events))
            if tracking:
                until(lambda: db_position()=='交付區')
                print('PASS tracked stop keeps GRIPPER, recovery place updates DB, duplicates preserve destination', flush=True)
            else:
                assert dump()==before, "Simulator modified database"
            api(18965,"/api/control",dict(node="arm_sim",action="stop"))
            until(lambda: not api(18965,"/api/state")["nodes"]["arm_sim"]["managed"])
            print("PASS: admin lifecycle, real ROS events/state, handover milestones, replay, estop freeze/recovery, legacy adapter, database mode verified")
        finally:
            node.destroy_node()
            rclpy.shutdown()
            if process.poll() is None:
                os.killpg(process.pid, signal.SIGINT)
                try:
                    process.wait(timeout=20)
                except subprocess.TimeoutExpired:
                    os.killpg(process.pid,signal.SIGKILL)
                    process.wait()


if __name__=="__main__":
    main()
