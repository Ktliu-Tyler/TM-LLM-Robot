"""Unit tests for Arm API v1 protocol, async robot executor, and LAN HTTP/SSE server."""
import threading
import time
import urllib.error
import urllib.request

import pytest

from project_a_arm_node.driver_base import ArmHardwareDriver, DryRunDriver
from project_a_arm_node.lan_http import LanEventHub, create_lan_http_server, is_allowed_lan_ip
from project_a_arm_node.protocol import ProtocolError, build_command, build_control, validate_message
from project_a_arm_node.remote_cli import RemoteArmClient, main as cli_main
from project_a_arm_node.robot_executor import ArmExecutor


class FastPhysicalMockDriver(ArmHardwareDriver):
    """Simulates a teammate's physical TM5 driver (`is_physical = True`)."""

    is_physical = True

    def __init__(self):
        self.calls = []

    def verify_source(self, object_id, source_location, ctx):
        self.calls.append(("verify_source", object_id, source_location))
        ctx.sleep(0.02)
        return {"method": "tm_vision", "confidence": 0.99, "frame_id": "tm_base"}

    def approach_source(self, object_id, source_location, evidence, ctx):
        self.calls.append(("approach_source", source_location))
        ctx.sleep(0.02)

    def descend_pick(self, object_id, source_location, evidence, ctx):
        self.calls.append(("descend_pick", source_location))
        ctx.sleep(0.02)

    def grasp(self, object_id, source_location, ctx):
        self.calls.append(("grasp", object_id))
        ctx.sleep(0.02)

    def verify_grasp(self, object_id, source_location, ctx):
        self.calls.append(("verify_grasp", object_id))
        ctx.sleep(0.02)

    def lift(self, object_id, source_location, ctx):
        self.calls.append(("lift", object_id))
        ctx.sleep(0.02)

    def move_to_target(self, object_id, target_location, ctx):
        self.calls.append(("move_to_target", target_location))
        ctx.sleep(0.02)

    def descend_place(self, object_id, target_location, ctx):
        self.calls.append(("descend_place", target_location))
        ctx.sleep(0.02)

    def release(self, object_id, target_location, ctx):
        self.calls.append(("release", object_id))
        ctx.sleep(0.02)

    def verify_place(self, object_id, target_location, ctx):
        self.calls.append(("verify_place", target_location))
        ctx.sleep(0.02)

    def retreat(self, object_id, target_location, ctx):
        self.calls.append(("retreat", target_location))
        ctx.sleep(0.02)

    def home(self, ctx):
        self.calls.append(("home",))
        ctx.sleep(0.02)


def wait_until(pred, timeout=5.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if pred():
            return
        time.sleep(0.02)
    raise AssertionError("Condition timed out")


def make_fast_executor(**kwargs):
    events = []
    drv = DryRunDriver()
    drv.configure({"vision_sec": 0.03, "motion_sec": 0.04, "gripper_sec": 0.03})
    ex = ArmExecutor(driver=drv, publish_event=events.append, **kwargs)
    return ex, drv, events


def test_protocol_validation():
    cmd = build_command("handover", object_id="P01", source_location="A", target_location="工作檯桌面")
    assert cmd["command"] == "handover"
    with pytest.raises(ProtocolError) as e1:
        validate_message({**cmd, "extra": 1})
    assert e1.value.code == "INVALID_REQUEST"

    with pytest.raises(ProtocolError) as e2:
        validate_message({**cmd, "schema_version": "2.0"})
    assert e2.value.code == "UNSUPPORTED_VERSION"

    with pytest.raises(ProtocolError) as e3:
        validate_message({"schema_version": "1.0", "request_id": "x", "command": "fly", "sent_at": time.time()})
    assert e3.value.code == "INVALID_COMMAND"

    ctrl = build_control("cancel", target_request_id="req-1")
    assert ctrl["target_request_id"] == "req-1"


def test_lan_ip_allowlist():
    assert is_allowed_lan_ip("127.0.0.1") is True
    assert is_allowed_lan_ip("::1") is True
    assert is_allowed_lan_ip("192.168.1.42") is True
    assert is_allowed_lan_ip("172.24.16.1") is True
    assert is_allowed_lan_ip("100.90.12.3") is True  # Tailscale / ZeroTier CGNAT
    assert is_allowed_lan_ip("8.8.8.8") is False
    assert is_allowed_lan_ip("8.8.8.8", allow_public=True) is True


def test_handover_full_milestone_order_and_replay():
    ex, _, events = make_fast_executor(simulated=False)
    req = build_command(
        "handover",
        request_id="h-001",
        object_id="P01",
        source_location="A",
        target_location="右交付區",
    )
    ack = ex.submit(req)
    assert ack["event"] == "accepted"
    wait_until(lambda: any(e["event"] == "task_completed" for e in events))

    kinds = [e["event"] for e in events]
    assert kinds[0] == "accepted"
    assert "object_found" in kinds
    assert "pick_completed" in kinds
    assert "place_completed" in kinds
    assert kinds[-1] == "task_completed"
    assert kinds.index("object_found") < kinds.index("pick_completed") < kinds.index("place_completed")

    final = events[-1]
    assert final["outcome"] == "SUCCEEDED"
    assert final["object_location"] == "右交付區"
    assert final["held_object"] is None
    assert final["physical_completion"] is False  # DryRunDriver is not physical

    # Exact replay returns terminal event with replayed=True and unchanged seq
    replay = ex.submit(req)
    assert replay["replayed"] is True
    assert replay["seq"] == final["seq"]
    assert replay["outcome"] == "SUCCEEDED"

    # ID conflict does not clobber original replay
    conflict = ex.submit({**req, "target_location": "左交付區"})
    assert conflict["event"] == "rejected"
    assert conflict["error"]["code"] == "ID_CONFLICT"
    replay2 = ex.submit(req)
    assert replay2["replayed"] is True
    assert replay2["outcome"] == "SUCCEEDED"


def test_physical_driver_sets_physical_completion_true():
    events = []
    drv = FastPhysicalMockDriver()
    ex = ArmExecutor(driver=drv, publish_event=events.append, simulated=False)
    req = build_command("handover", object_id="CAL01", source_location="B", target_location="工作檯桌面")
    ex.submit(req)
    wait_until(lambda: any(e["event"] == "task_completed" for e in events))
    final = events[-1]
    assert final["outcome"] == "SUCCEEDED"
    assert final["simulated"] is False
    assert final["physical_completion"] is True
    assert drv.calls[0] == ("verify_source", "CAL01", "B")
    assert drv.calls[-1] == ("retreat", "工作檯桌面")


def test_split_pick_place_home_and_gripper_guards():
    ex, _, events = make_fast_executor()
    ex.submit(build_command("pick", request_id="p1", object_id="E01", source_location="A"))
    wait_until(lambda: ex.snapshot()["state"] == "IDLE" and ex.snapshot()["held_object"] == "E01")

    # Cannot pick or home while holding an object
    rej_home = ex.submit(build_command("home", request_id="h-bad"))
    assert rej_home["event"] == "rejected"
    assert rej_home["error"]["code"] == "GRIPPER_OCCUPIED"

    # Cannot place a different object
    rej_place = ex.submit(build_command("place", request_id="pl-bad", object_id="P01", target_location="B"))
    assert rej_place["error"]["code"] == "NOT_HOLDING_OBJECT"

    ex.submit(build_command("place", request_id="pl-ok", object_id="E01", target_location="左交付區"))
    wait_until(lambda: ex.snapshot()["state"] == "IDLE" and ex.snapshot()["held_object"] is None)

    ex.submit(build_command("home", request_id="h-ok"))
    wait_until(lambda: any(e.get("request_id") == "h-ok" and e["event"] == "task_completed" for e in events))
    assert ex.snapshot()["state"] == "IDLE"


def test_emergency_stop_preserves_held_object_and_recovers():
    events = []
    drv = DryRunDriver()
    drv.configure({"vision_sec": 0.02, "motion_sec": 0.4, "gripper_sec": 0.02})
    ex = ArmExecutor(driver=drv, publish_event=events.append)

    ex.submit(build_command("handover", request_id="m-stop", object_id="R01", source_location="B", target_location="前交付區"))
    # Wait until object is grasped
    wait_until(lambda: ex.snapshot()["held_object"] == "R01")

    stop_ev = ex.submit(build_control("emergency_stop", request_id="estop-1"), control=True)
    assert stop_ev["event"] == "control_completed"
    assert ex.snapshot()["state"] == "ESTOP"
    assert ex.snapshot()["held_object"] == "R01"

    stopped_task = next(e for e in events if e.get("request_id") == "m-stop" and e["event"] == "task_completed")
    assert stopped_task["outcome"] == "STOPPED"
    assert stopped_task["held_object"] == "R01"

    # Reset stop keeps object in gripper until placed
    ex.submit(build_control("reset_stop", request_id="rstop-1"), control=True)
    assert ex.snapshot()["state"] == "IDLE"
    assert ex.snapshot()["held_object"] == "R01"

    drv.configure({"motion_sec": 0.04})
    ex.submit(build_command("place", request_id="recover-pl", object_id="R01", target_location="前交付區"))
    wait_until(lambda: ex.snapshot()["state"] == "IDLE" and ex.snapshot()["held_object"] is None)


def test_fault_injection_and_reset_fault():
    ex, drv, events = make_fast_executor()
    drv.configure({"fault": "object_not_found"})
    ex.submit(build_command("pick", request_id="f-1", object_id="P01", source_location="A"))
    wait_until(lambda: ex.snapshot()["state"] == "FAULT")
    term = next(e for e in events if e.get("request_id") == "f-1" and e["event"] == "task_completed")
    assert term["outcome"] == "FAILED"
    assert term["error"]["code"] == "OBJECT_NOT_FOUND"

    ex.submit(build_control("reset_fault", request_id="rf-1"), control=True)
    assert ex.snapshot()["state"] == "IDLE"


def test_workbench_retrieve_requires_exact_accepted_plan():
    from project_a_arm_node.workbench_link import WorkbenchLink

    snapshots = []
    mirror = WorkbenchLink(snapshots.append, allow_motion=True)
    mirror.replace({"objects": [{
        "object_id": "E01", "name": "橡皮擦", "owner": "U_A",
        "location": "工作檯桌面", "home_location": "A2",
    }]}, None)
    state = {"state": "IDLE", "boot_id": "boot", "simulated": False}
    request = {
        "schema_version": "1.0", "command": "retrieve", "request_id": "return-1",
        "object_id": "E01", "user_id": "U_A", "timeout_sec": 60, "sent_at": time.time(),
    }
    mirror.reserve(request, state)
    plan = dict(request, command="handover", source_location="工作檯桌面", target_location="A2")
    assert mirror.authorize("boot", plan) == (False, "PENDING")
    assert not mirror.authorize("boot", dict(plan, target_location="B4"))[0]
    mirror.observe_event({"event": "accepted", "boot_id": "boot", "request_id": "return-1", "request": plan})
    assert not mirror.authorize("other-boot", plan)[0]
    assert mirror.authorize("boot", plan) == (True, "")
    mirror.observe_event({
        "event": "task_completed", "boot_id": "boot", "request_id": "return-1",
        "terminal": True, "outcome": "SUCCEEDED", "physical_completion": True, "object_location": "A2",
    })
    assert mirror.query("E01")[0]["location"] == "A2"
    assert not mirror.authorize("boot", plan)[0]
    assert len(snapshots) == 2


def test_lan_http_sse_and_remote_cli():
    hub = LanEventHub()
    drv = DryRunDriver()
    drv.configure({"vision_sec": 0.03, "motion_sec": 0.04, "gripper_sec": 0.03})
    ex = ArmExecutor(driver=drv, publish_event=hub.record_event, simulated=False)
    hub.record_state(ex.snapshot())

    def submit_fn(raw, control=False):
        ev = ex.submit(raw, control=control)
        hub.record_state(ex.snapshot())
        return (409 if ev["event"] == "rejected" else 202), ev

    server = create_lan_http_server(
        host="127.0.0.1",
        port=0,
        hub=hub,
        submit_fn=submit_fn,
        mode_label="unit_test",
        auth_token="secret123",
    )
    port = server.server_address[1]
    url = f"http://127.0.0.1:{port}"
    threading.Thread(target=server.serve_forever, daemon=True).start()

    try:
        # The static login page is reachable. Live state and events need the token.
        with urllib.request.urlopen(url + "/", timeout=2.0) as panel:
            assert panel.status == 200
            assert b"X-Arm-Token" in panel.read()
        with pytest.raises(urllib.error.HTTPError) as stream_unauth:
            urllib.request.urlopen(url + "/api/arm/v1/stream", timeout=2.0)
        assert stream_unauth.value.code == 401

        # Missing token -> 401
        with pytest.raises(urllib.error.HTTPError) as unauth:
            RemoteArmClient(url).health()
        assert unauth.value.code == 401

        # Missing X-Project-A-Arm header on POST -> 403
        bad_req = urllib.request.Request(
            url + "/api/arm/v1/command",
            data=b"{}",
            headers={"X-Arm-Token": "secret123", "Content-Type": "application/json"},
            method="POST",
        )
        with pytest.raises(urllib.error.HTTPError) as forbidden:
            urllib.request.urlopen(bad_req, timeout=2.0)
        assert forbidden.value.code == 403

        # CLI end-to-end handover + SSE wait
        rc_status = cli_main(["--url", url, "--token", "secret123", "--json", "status"])
        assert rc_status == 0

        rc_move = cli_main(
            [
                "--url",
                url,
                "--token",
                "secret123",
                "handover",
                "--object",
                "P01",
                "--source",
                "A",
                "--target",
                "工作檯桌面",
            ]
        )
        assert rc_move == 0
    finally:
        hub.close()
        server.shutdown()
        server.server_close()
