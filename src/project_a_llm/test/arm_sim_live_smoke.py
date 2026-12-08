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

from project_a_llm.arm_sim_core import LOCATIONS, PREFIX
from project_a_llm.inventory import initialize
from project_a_llm.workbench_layout import DELIVERY_LOCATIONS
from workbench_interfaces.srv import Inventory


def main():
    tracking = os.getenv('PROJECT_A_TEST_ARM_TRACKING') == '1'
    root = Path(__file__).resolve().parents[3]
    os.environ["ROS_DOMAIN_ID"] = "94"
    with tempfile.TemporaryDirectory(prefix="arm-sim-test-") as folder:
        database = Path(folder) / "workbench.sqlite3"
        with sqlite3.connect(f"file:{root / 'data/workbench.sqlite3'}?mode=ro", uri=True) as source:
            with sqlite3.connect(database) as target:
                source.backup(target)
        with sqlite3.connect(database) as db:
            initialize(db)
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
        inventory = node.create_client(Inventory, "/project_a/workbench/inventory")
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

        def db_position():
            with sqlite3.connect(database) as db:
                return db.execute("SELECT location FROM objects WHERE object_id='P01'").fetchone()[0]

        def settled(location):
            until(lambda: states and states[-1]["state"] == "IDLE" and states[-1]["objects"]["P01"] == location)
            if tracking:
                until(lambda: db_position() == location)

        try:
            until(lambda: api(18965,"/api/state"))
            api(18965,"/api/control",dict(node="state", action="start", mode="arm_simulation" if tracking else "normal"))
            api(18965,"/api/control",dict(node="arm_sim", action="start", accept_legacy=True))
            until(lambda: api(18968,"/api/state"))
            until(lambda: command.get_subscription_count() and control.get_subscription_count() and legacy.get_subscription_count())
            until(lambda: states)
            assert api(18968, "/api/state")["locations"] == LOCATIONS
            assert states[-1]["locations"] == LOCATIONS
            assert inventory.wait_for_service(timeout_sec=10)

            def lookup(location=""):
                request = Inventory.Request(action="objects" if location else "status",
                                            location=location, text=f"查看{location}")
                future = inventory.call_async(request)
                until(future.done)
                reply = future.result()
                assert reply.ok, reply.error
                return json.loads(reply.result_json)

            status = lookup()
            assert {u["user_id"]: u["storage_zone"] for u in status["users"]} == {
                "U_A": "A", "U_B": "B"}
            assert set(LOCATIONS) == {slot["location"] for slot in status["locations"]}
            assert {obj["object_id"] for obj in lookup("A 區")["objects"]} == {"P01", "E01"}
            assert {obj["object_id"] for obj in lookup("B 區")["objects"]} == {"LEAD01", "CT01"}
            api(18968,"/api/world",dict(source="demo"))
            api(18968,"/api/config",dict(vision_sec=.1,motion_sec=.15,gripper_sec=.1))
            job = send("handover",object_id="P01",source_location="A1",target_location="Workbrench")
            result = until(lambda: terminal(job["request_id"]))
            assert result["outcome"]=="SUCCEEDED", result
            settled("Workbrench")
            kinds=[e["event"] for e in events if e["request_id"]==job["request_id"]]
            assert all(k in kinds for k in ("object_found","pick_completed","place_completed"))
            command.publish(String(data=json.dumps(job)))
            until(lambda: any(e.get("replayed") for e in events))
            api(18968,"/api/config",dict(motion_sec=.15, vision_sec=.1, gripper_sec=.1))
            store_job = send("store")
            assert until(lambda: terminal(store_job["request_id"]))["outcome"] == "SUCCEEDED"
            settled("A1")
            api(18968,"/api/config",dict(motion_sec=1))
            moving=send("handover",object_id="P01",source_location="A1",target_location="Workbrench")
            until(lambda: any(e["request_id"]==moving["request_id"] and e["phase"]=="MOVING_TO_TARGET" for e in events))
            pause_req=send("stop",control)
            until(lambda: any(e["request_id"]==pause_req["request_id"] and e["event"]=="control_completed" for e in events))
            until(lambda: states[-1]["state"]=="PAUSED" and states[-1]["held_object"]=="P01")
            position=states[-1]["tcp_position_m"]
            start=time.monotonic()
            until(lambda: time.monotonic()-start>.4)
            assert states[-1]["tcp_position_m"]==position
            abort_req=send("abort",control)
            until(lambda: any(e["request_id"]==abort_req["request_id"] and e["event"]=="control_completed" for e in events))
            aborted=until(lambda: terminal(moving["request_id"]))
            assert aborted["outcome"]=="ABORTED" and aborted["returned_to"]=="A1"
            settled("A1")
            api(18968,"/api/config",dict(motion_sec=.1))
            assert states[-1]["objects"]["E01"] == "A4"
            if tracking:
                assert {obj["object_id"] for obj in lookup("A 區")["objects"]} == {"P01", "E01"}
            legacy_id=str(uuid.uuid4())
            legacy_request = dict(utterance_id="legacy-demo",task_id=legacy_id,user_id="U_A",api="place_object",args=dict(object_id="P01",source_location="A1",target_location="Place_L"))
            legacy.publish(String(data=json.dumps(legacy_request)))
            assert until(lambda: terminal(legacy_id))["outcome"]=="SUCCEEDED"
            legacy.publish(String(data=json.dumps(dict(legacy_request, user_id="U_B"))))
            until(lambda: any(e["request_id"]==legacy_id and e.get("error", {}).get("code")=="ID_CONFLICT" for e in events if e.get("error")))
            legacy.publish(String(data=json.dumps(legacy_request)))
            until(lambda: any(e["request_id"]==legacy_id and e.get("replayed") and e.get("outcome")=="SUCCEEDED" for e in events))
            settled(DELIVERY_LOCATIONS[0])
            delivery_r = send("handover", object_id="E01", source_location="A4", target_location=DELIVERY_LOCATIONS[1])
            assert until(lambda: terminal(delivery_r["request_id"]))["outcome"] == "SUCCEEDED"
            until(lambda: states[-1]["state"] == "IDLE" and states[-1]["objects"]["E01"] == DELIVERY_LOCATIONS[1])
            if tracking:
                assert any(obj["object_id"] == "P01" for obj in lookup(DELIVERY_LOCATIONS[0])["objects"])
                assert any(obj["object_id"] == "E01" for obj in lookup(DELIVERY_LOCATIONS[1])["objects"])
            if tracking:
                assert any(obj["object_id"] == "P01" for obj in lookup("交付區")["objects"])
                print("PASS: both delivery zones update SQLite and appear in Inventory queries", flush=True)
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
