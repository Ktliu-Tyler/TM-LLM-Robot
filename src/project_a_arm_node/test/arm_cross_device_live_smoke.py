#!/usr/bin/env python3
"""Live two-domain ROS 2 smoke test for cross-device Arm API v1 & SQLite sync.

Simulates two isolated computers on the same LAN:
- Domain 96 (Robot PC): runs pure-ROS `robot_node` (`enable_lan_api:=false`, representing
  either `robot_node` or a teammate's TM5 ROS 2 node) + `lan_gateway`.
- Domain 97 (Main Control PC / WSL2): completely isolated DDS domain; runs `lan_client`
  connected via HTTP+SSE to Domain 96's `lan_gateway`, syncing `/project_a/workbench/state`
  SQLite `home_location` updates and testing `pick` / `place` / `handover` / `store` / `home`
  and `stop` (pause) / `resume` / `abort` (put back).
"""
import json
import os
import signal
import socket
import subprocess
import sys
import time
import urllib.error
import uuid

import rclpy
from rclpy.qos import DurabilityPolicy, QoSProfile
from std_msgs.msg import String

from project_a_arm_node.protocol import PREFIX, build_command, build_control
from project_a_arm_node.remote_cli import RemoteArmClient, main as cli_main
from project_a_arm_node.workbench_link import TOPIC as WORKBENCH_STATE_TOPIC

ROBOT_DOMAIN = "96"
MAIN_DOMAIN = "97"


def pick_free_port():
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def spawn_ros(domain_id, executable, *extra_args):
    env = os.environ.copy()
    env["ROS_DOMAIN_ID"] = str(domain_id)
    env["PYTHONUNBUFFERED"] = "1"
    cmd = ["ros2", "run", "project_a_arm_node", executable, "--ros-args", *extra_args]
    return subprocess.Popen(
        cmd,
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        start_new_session=True,
    )


def stop_proc(proc):
    if proc is None or proc.poll() is not None:
        return
    try:
        os.killpg(proc.pid, signal.SIGINT)
    except ProcessLookupError:
        return
    try:
        proc.wait(timeout=4)
    except subprocess.TimeoutExpired:
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        proc.wait(timeout=2)


def run_scenario_embedded_lan():
    """Scenario 1: Standalone robot_node with embedded LAN API tested via remote_cli."""
    port = pick_free_port()
    url = f"http://127.0.0.1:{port}"
    proc = spawn_ros(
        ROBOT_DOMAIN,
        "robot_node",
        "-p",
        "lan_host:=127.0.0.1",
        "-p",
        f"lan_port:={port}",
    )
    try:
        client = RemoteArmClient(url, timeout=1.0)
        deadline = time.monotonic() + 25.0
        while time.monotonic() < deadline:
            if proc.poll() is not None:
                output, _ = proc.communicate()
                raise RuntimeError(f"robot_node exited with {proc.returncode}:\n{output}")
            try:
                if client.health()["executor_online"]:
                    break
            except (urllib.error.URLError, OSError):
                pass
            time.sleep(0.2)
        else:
            raise RuntimeError("robot_node LAN API did not come online")

        assert cli_main(
            ["--url", url, "config", "--vision-sec", "0.05", "--motion-sec", "0.08", "--gripper-sec", "0.05"]
        ) == 0
        assert cli_main(
            ["--url", url, "pick", "--object", "P01", "--source", "A1"]
        ) == 0
        assert cli_main(
            ["--url", url, "place", "--object", "P01", "--target", "Workbrench"]
        ) == 0
        # Return P01 from Workbrench back to A1 via camera-driven `store`
        assert cli_main(["--url", url, "store"]) == 0
        # Handover P01 from A1 to Place_L
        assert cli_main(
            ["--url", url, "handover", "--object", "P01", "--source", "A1", "--target", "Place_L"]
        ) == 0
        assert cli_main(["--url", url, "home"]) == 0
        print("[PASS] Scenario 1: Standalone robot_node + remote_cli pick/place/store/handover/home")
    finally:
        stop_proc(proc)


def run_scenario_two_domain_bridge():
    """Scenario 2: Domain 97 ROS caller + workbench_state <-> lan_client ==HTTP/SSE==> lan_gateway <-> Domain 96 ROS robot."""
    port = pick_free_port()
    url = f"http://127.0.0.1:{port}"
    procs = []
    try:
        procs.append(
            spawn_ros(ROBOT_DOMAIN, "robot_node", "-p", "enable_lan_api:=false")
        )
        procs.append(
            spawn_ros(
                ROBOT_DOMAIN,
                "lan_gateway",
                "-p",
                "lan_host:=127.0.0.1",
                "-p",
                f"lan_port:={port}",
                "-p",
                "auth_token:=team16-token",
            )
        )
        procs.append(
            spawn_ros(
                MAIN_DOMAIN,
                "lan_client",
                "-p",
                f"remote_url:={url}",
                "-p",
                "auth_token:=team16-token",
            )
        )

        os.environ["ROS_DOMAIN_ID"] = MAIN_DOMAIN
        rclpy.init()
        caller = rclpy.create_node("cross_device_smoke_caller")
        latest_state = {}
        events = []

        caller.create_subscription(
            String,
            PREFIX + "/state",
            lambda m: latest_state.update(json.loads(m.data)),
            QoSProfile(depth=1, durability=DurabilityPolicy.TRANSIENT_LOCAL),
        )
        caller.create_subscription(
            String,
            PREFIX + "/event",
            lambda m: events.append(json.loads(m.data)),
            100,
        )
        cmd_pub = caller.create_publisher(String, PREFIX + "/command", 10)
        ctrl_pub = caller.create_publisher(String, PREFIX + "/control", 10)
        wb_pub = caller.create_publisher(
            String,
            WORKBENCH_STATE_TOPIC,
            QoSProfile(depth=1, durability=DurabilityPolicy.TRANSIENT_LOCAL),
        )

        def spin_until(predicate, timeout=30.0, desc="condition"):
            end = time.monotonic() + timeout
            while time.monotonic() < end:
                for idx, p in enumerate(procs):
                    if p.poll() is not None:
                        out, _ = p.communicate()
                        raise RuntimeError(f"Subprocess #{idx} exited ({p.returncode}) waiting for {desc}:\n{out}")
                rclpy.spin_once(caller, timeout_sec=0.05)
                if predicate():
                    return
            logs = []
            for idx, p in enumerate(procs):
                stop_proc(p)
                out, _ = p.communicate()
                logs.append(f"--- proc #{idx} ---\n{out}")
            raise RuntimeError(
                f"Timeout waiting for {desc}; state={latest_state}, events={len(events)}\n" + "\n".join(logs)
            )

        # 1. Verify Domain 96 heartbeat crosses LAN bridge onto Domain 97
        spin_until(
            lambda: latest_state.get("state") == "IDLE" and cmd_pub.get_subscription_count() > 0,
            desc="cross-domain IDLE heartbeat",
        )

        # 2. Full handover across domains (B2 -> Workbrench)
        rid = "xdev-" + str(uuid.uuid4())
        handover_req = build_command(
            "handover",
            request_id=rid,
            object_id="LEAD01",
            source_location="B2",
            target_location="Workbrench",
        )
        cmd_pub.publish(String(data=json.dumps(handover_req, ensure_ascii=False)))
        spin_until(
            lambda: any(e.get("request_id") == rid and e.get("terminal") for e in events),
            timeout=20.0,
            desc="cross-domain handover completion",
        )
        req_events = [e for e in events if e.get("request_id") == rid]
        names = [e["event"] for e in req_events]
        assert "object_found" in names and "pick_completed" in names and "place_completed" in names
        assert req_events[-1]["outcome"] == "SUCCEEDED"
        assert req_events[-1]["object_location"] == "Workbrench"

        # 3. Publish dynamic SQLite `home_location` update on Domain 97 (LEAD01 home B2 -> B4)
        #    and verify `lan_client` syncs it over LAN to Domain 96 so `store` places LEAD01 in B4!
        wb_pub.publish(
            String(
                data=json.dumps(
                    {
                        "objects": [
                            {"object_id": "P01", "name": "筆", "owner": "U_A", "location": "A1", "home_location": "A1"},
                            {"object_id": "E01", "name": "橡皮擦", "owner": "U_A", "location": "A4", "home_location": "A4"},
                            {"object_id": "CT01", "name": "立可帶", "owner": "U_B", "location": "B1", "home_location": "B1"},
                            {"object_id": "LEAD01", "name": "筆芯盒", "owner": "U_B", "location": "Workbrench", "home_location": "B4"},
                        ]
                    },
                    ensure_ascii=False,
                )
            )
        )
        remote_client = RemoteArmClient(url, token="team16-token")
        spin_until(
            lambda: any(
                r.get("object_id") == "LEAD01" and r.get("home_location") == "B4"
                for r in remote_client.inventory().get("objects", [])
            ),
            timeout=10.0,
            desc="cross-domain SQLite home_location sync",
        )
        # Wait until previous handover task is settled to IDLE on heartbeat & local DDS sync propagates
        spin_until(
            lambda: latest_state.get("state") == "IDLE" and latest_state.get("active_request_id") is None,
            timeout=5.0,
            desc="IDLE settled before store",
        )
        time.sleep(0.25)

        store_id = "xdev-store-" + str(uuid.uuid4())
        cmd_pub.publish(String(data=json.dumps(build_command("store", request_id=store_id))))
        spin_until(
            lambda: any(e.get("request_id") == store_id and e.get("terminal") for e in events),
            timeout=25.0,
            desc="cross-domain store completion",
        )
        store_term = next(e for e in events if e.get("request_id") == store_id and e.get("terminal"))
        assert store_term.get("outcome") == "SUCCEEDED", f"store failed/rejected: {store_term}"
        assert store_term["store_result"]["stored_objects"] == [
            {"object_id": "LEAD01", "source_location": "Workbrench", "target_location": "B4"}
        ]

        # 4. Pause (`stop`) mid-handover -> `abort` ("放棄放回") across domains!
        ab_req_id = "xdev-pause-abort-" + str(uuid.uuid4())
        cmd_pub.publish(
            String(
                data=json.dumps(
                    build_command(
                        "handover",
                        request_id=ab_req_id,
                        object_id="CT01",
                        source_location="B1",
                        target_location="Place_R",
                    )
                )
            )
        )
        spin_until(
            lambda: latest_state.get("held_object") == "CT01",
            timeout=10.0,
            desc="CT01 held before stop",
        )
        stop_id = "xdev-stop-" + str(uuid.uuid4())
        ctrl_pub.publish(String(data=json.dumps(build_control("stop", request_id=stop_id))))
        spin_until(
            lambda: latest_state.get("state") == "PAUSED",
            timeout=5.0,
            desc="PAUSED state across domains",
        )
        abort_id = "xdev-abort-" + str(uuid.uuid4())
        ctrl_pub.publish(String(data=json.dumps(build_control("abort", request_id=abort_id))))
        spin_until(
            lambda: any(e.get("request_id") == ab_req_id and e.get("terminal") for e in events)
            and latest_state.get("state") == "IDLE",
            timeout=20.0,
            desc="ABORTED put-back completion",
        )
        ab_term = next(e for e in events if e.get("request_id") == ab_req_id and e.get("terminal"))
        assert ab_term["outcome"] == "ABORTED"
        assert ab_term["returned_to"] == "B1"

        caller.destroy_node()
        rclpy.shutdown()
        print("[PASS] Scenario 2: Cross-domain handover, dynamic SQLite home_location store, and stop->abort put-back")
    finally:
        if rclpy.ok():
            rclpy.try_shutdown()
        for p in reversed(procs):
            stop_proc(p)


def main():
    run_scenario_embedded_lan()
    run_scenario_two_domain_bridge()
    print("ALL CROSS-DEVICE ARM SMOKE TESTS PASSED.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
