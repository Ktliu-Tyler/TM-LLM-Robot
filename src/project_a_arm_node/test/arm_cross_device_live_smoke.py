#!/usr/bin/env python3
"""Live two-domain ROS 2 smoke test for cross-device Arm API v1 control.

Simulates two isolated computers on the same LAN:
- Domain 96 (Robot PC): runs a pure-ROS robot executor (`enable_lan_api:=false`, representing
  either our standalone robot_node or a teammate's custom TM5 ROS 2 node) + `lan_gateway`.
- Domain 97 (Main Control PC / WSL2): completely isolated DDS domain; runs `lan_client`
  connected via HTTP+SSE to Domain 96's `lan_gateway`, plus a pure ROS 2 caller publishing
  `pick` / `place` / `handover` / `home` / `emergency_stop` on `/project_a/arm/v1/*`.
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
    )


def stop_proc(proc):
    if proc is None or proc.poll() is not None:
        return
    proc.send_signal(signal.SIGINT)
    try:
        proc.wait(timeout=4)
    except subprocess.TimeoutExpired:
        proc.kill()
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
            ["--url", url, "pick", "--object", "P01", "--source", "A"]
        ) == 0
        assert cli_main(
            ["--url", url, "place", "--object", "P01", "--target", "工作檯桌面"]
        ) == 0
        assert cli_main(
            ["--url", url, "handover", "--object", "P01", "--source", "工作檯桌面", "--target", "左交付區"]
        ) == 0
        assert cli_main(["--url", url, "home"]) == 0
        print("[PASS] Scenario 1: Standalone robot_node + remote_cli pick/place/handover/home")
    finally:
        stop_proc(proc)


def run_scenario_two_domain_bridge():
    """Scenario 2: Domain 97 ROS caller <-> lan_client ==HTTP/SSE==> lan_gateway <-> Domain 96 ROS robot."""
    port = pick_free_port()
    url = f"http://127.0.0.1:{port}"
    procs = []
    try:
        # Robot PC (Domain 96): pure ROS executor + lan_gateway (teammate custom ROS node topology)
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
        # Main Control PC (Domain 97): lan_client bridging to Domain 96 over HTTP/SSE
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

        def spin_until(predicate, timeout=15.0, desc="condition"):
            end = time.monotonic() + timeout
            while time.monotonic() < end:
                rclpy.spin_once(caller, timeout_sec=0.05)
                if predicate():
                    return
            raise RuntimeError(f"Timeout waiting for {desc}; state={latest_state}, events={len(events)}")

        # 1. Verify Domain 96 heartbeat crosses LAN bridge onto Domain 97
        spin_until(
            lambda: latest_state.get("state") == "IDLE" and cmd_pub.get_subscription_count() > 0,
            desc="cross-domain IDLE heartbeat",
        )
        assert latest_state.get("simulated") is True
        assert latest_state.get("physical_driver") is False

        # 2. Full handover across domains
        rid = "xdev-" + str(uuid.uuid4())
        handover_req = build_command(
            "handover",
            request_id=rid,
            object_id="CAL01",
            source_location="B",
            target_location="右交付區",
        )
        cmd_pub.publish(String(data=json.dumps(handover_req, ensure_ascii=False)))
        spin_until(
            lambda: any(e.get("request_id") == rid and e.get("terminal") for e in events),
            timeout=20.0,
            desc="cross-domain handover completion",
        )
        req_events = [e for e in events if e.get("request_id") == rid]
        names = [e["event"] for e in req_events]
        assert names[0] == "accepted", names
        assert "object_found" in names and "pick_completed" in names and "place_completed" in names
        assert req_events[-1]["outcome"] == "SUCCEEDED"
        assert req_events[-1]["physical_completion"] is False
        assert req_events[-1]["object_location"] == "右交付區"

        # Ensure no duplicate seq deliveries for the initial run
        seqs = [e["seq"] for e in req_events]
        assert len(seqs) == len(set(seqs)), f"Duplicate seq bridged: {seqs}"

        # 3. Replay identical request across domains -> must arrive with replayed=True
        before_len = len(events)
        cmd_pub.publish(String(data=json.dumps(handover_req, ensure_ascii=False)))
        spin_until(
            lambda: any(
                e.get("request_id") == rid and e.get("replayed") is True
                for e in events[before_len:]
            ),
            timeout=5.0,
            desc="cross-domain exact replay",
        )

        # 4. Emergency stop mid-pick -> reset_stop -> home
        pick_id = "xdev-pick-" + str(uuid.uuid4())
        cmd_pub.publish(
            String(
                data=json.dumps(
                    build_command("pick", request_id=pick_id, object_id="R01", source_location="B"),
                    ensure_ascii=False,
                )
            )
        )
        spin_until(
            lambda: any(e.get("request_id") == pick_id and e["event"] == "accepted" for e in events),
            timeout=5.0,
            desc="pick accepted",
        )
        estop_id = "xdev-estop-" + str(uuid.uuid4())
        ctrl_pub.publish(
            String(data=json.dumps(build_control("emergency_stop", request_id=estop_id)))
        )
        spin_until(
            lambda: any(e.get("request_id") == estop_id and e["event"] == "control_completed" for e in events)
            and latest_state.get("state") == "ESTOP",
            timeout=5.0,
            desc="ESTOP latched across domains",
        )

        rstop_id = "xdev-rstop-" + str(uuid.uuid4())
        ctrl_pub.publish(
            String(data=json.dumps(build_control("reset_stop", request_id=rstop_id)))
        )
        spin_until(lambda: latest_state.get("state") == "IDLE", timeout=5.0, desc="IDLE after reset_stop")

        if latest_state.get("held_object") == "R01":
            pl_id = "xdev-pl-" + str(uuid.uuid4())
            cmd_pub.publish(
                String(
                    data=json.dumps(
                        build_command("place", request_id=pl_id, object_id="R01", target_location="工作檯桌面"),
                        ensure_ascii=False,
                    )
                )
            )
            spin_until(
                lambda: any(e.get("request_id") == pl_id and e.get("terminal") for e in events),
                timeout=15.0,
                desc="recovery place",
            )

        home_id = "xdev-home-" + str(uuid.uuid4())
        cmd_pub.publish(String(data=json.dumps(build_command("home", request_id=home_id))))
        spin_until(
            lambda: any(
                e.get("request_id") == home_id and e.get("outcome") == "SUCCEEDED" for e in events
            ),
            timeout=15.0,
            desc="cross-domain home",
        )

        caller.destroy_node()
        rclpy.shutdown()
        print("[PASS] Scenario 2: Domain 97 <-> lan_client ==HTTP/SSE==> lan_gateway <-> Domain 96 ROS node")
    finally:
        if rclpy.ok():
            rclpy.try_shutdown()
        for p in reversed(procs):
            stop_proc(p)


def main():
    run_scenario_embedded_lan()
    run_scenario_two_domain_bridge()
    print("ALL CROSS-DEVICE ARM SMOKE TESTS PASSED.")


if __name__ == "__main__":
    sys.exit(main())
