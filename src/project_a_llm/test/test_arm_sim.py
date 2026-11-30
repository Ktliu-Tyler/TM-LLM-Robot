"""Deterministic protocol, failure, stop and object-conservation tests."""
import copy
import pytest

from project_a_llm.arm_sim_core import ArmSimulator, ProtocolError


class Clock:
    value = 1000.0
    def __call__(self):
        return self.value


@pytest.fixture
def sim():
    clock = Clock()
    engine = ArmSimulator(clock=clock, wall=clock)
    engine.configure(dict(vision_sec=.1, motion_sec=.1, gripper_sec=.1))
    return engine, clock


def request(clock, command="handover", rid="job-1", **fields):
    data = dict(schema_version="1.0", request_id=rid, sent_at=clock(), command=command)
    if command in ("pick", "place", "handover"):
        data["object_id"] = "P01"
    if command in ("pick", "handover"):
        data["source_location"] = "A"
    if command in ("place", "handover"):
        data["target_location"] = "工作檯桌面"
    data.update(fields)
    return data


def advance(engine, clock, until=None):
    for _ in range(10000):
        if (until and until()) or not engine.active:
            return
        clock.value += .025
        engine.tick()
    raise AssertionError("Simulation did not finish")


def test_handover_order_and_final_location(sim):
    engine, clock = sim
    engine.submit(request(clock))
    advance(engine, clock)
    kinds = [e["event"] for e in engine.events]
    assert kinds.index("object_found") < kinds.index("pick_completed") < kinds.index("place_completed") < kinds.index("task_completed")
    assert engine.objects["P01"] == "工作檯桌面"
    assert engine.held_object is None
    assert engine.events[-1]["outcome"] == "SUCCEEDED"
    assert engine.events[-1]["physical_completion"] is False


def test_pick_then_place_and_home(sim):
    engine, clock = sim
    engine.submit(request(clock, "pick"))
    advance(engine, clock)
    assert engine.held_object == "P01"
    assert engine.objects["P01"] == "GRIPPER"
    assert engine.submit(request(clock, "home", "blocked"))["error"]["code"] == "GRIPPER_OCCUPIED"
    engine.submit(request(clock, "place", "place-1"))
    advance(engine, clock)
    engine.submit(request(clock, "home", "home-1"))
    advance(engine, clock)
    assert engine.phase == "IDLE"
    assert engine.tcp == [0.0, .28, .42]


@pytest.mark.parametrize("fault,code,location", [
    ("object_not_found", "OBJECT_NOT_FOUND", "A"),
    ("camera_timeout", "CAMERA_TIMEOUT", "A"),
    ("grasp_failed", "GRASP_FAILED", "A"),
    ("place_verification_failed", "PLACE_VERIFICATION_FAILED", "工作檯桌面"),
    ("singularity", "SINGULARITY", "A"),
    ("control_deviation", "CONTROL_DEVIATION", "A")])
def test_faults_report_truth_and_latch(sim, fault, code, location):
    engine, clock = sim
    engine.configure(dict(fault=fault))
    engine.submit(request(clock))
    advance(engine, clock)
    assert engine.mode == "FAULT"
    assert engine.events[-1]["error"]["code"] == code
    assert engine.objects["P01"] == location
    assert engine.config["fault"] == "none"
    assert engine.submit(request(clock, rid="blocked"))["error"]["code"] == "FAULT_LATCHED"
    engine.submit(request(clock, "reset_fault", "reset"), True)
    assert engine.mode == "IDLE"


def test_estop_freezes_motion_keeps_object_and_no_resume(sim):
    engine, clock = sim
    engine.submit(request(clock))
    advance(engine, clock, lambda: engine.phase == "MOVING_TO_TARGET")
    assert engine.held_object == "P01"
    position = engine.tcp.copy()
    engine.submit(request(clock, "emergency_stop", "stop", sent_at=0), True)
    clock.value += 5
    engine.tick()
    assert engine.tcp == position and engine.held_object == "P01"
    assert engine.mode == "ESTOP"
    assert engine.submit(request(clock, rid="blocked"))["error"]["code"] == "STOP_LATCHED"
    engine.submit(request(clock, "reset_stop", "reset"), True)
    assert engine.active is None and engine.held_object == "P01"
    engine.submit(request(clock, "place", "recover"))
    advance(engine, clock)
    assert engine.objects["P01"] == "工作檯桌面"


def test_duplicate_never_executes_twice_conflict_preserves_replay(sim):
    engine, clock = sim
    command = request(clock)
    engine.submit(command)
    engine.submit(command)
    advance(engine, clock)
    assert len([e for e in engine.events if e["event"] == "accepted"]) == 1
    bad = dict(command, object_id="E01")
    assert engine.submit(bad)["error"]["code"] == "ID_CONFLICT"
    invalid = dict(command, command="nonsense")
    engine.submit(invalid)
    replay = engine.submit(command)
    assert replay["replayed"] and replay["outcome"] == "SUCCEEDED"


def test_busy_cancel_target_timeout_and_wrong_source(sim):
    engine, clock = sim
    engine.submit(request(clock))
    assert engine.submit(request(clock, rid="busy"))["error"]["code"] == "BUSY"
    assert engine.submit(request(clock, "cancel", "bad-cancel", target_request_id="other"), True)["error"]["code"] == "NOT_ACTIVE"
    engine.submit(request(clock, "cancel", "cancel", target_request_id="job-1"), True)
    assert engine.last_request["outcome"] == "CANCELED"
    engine.configure(dict(vision_sec=2))
    engine.submit(request(clock, rid="timeout", timeout_sec=1))
    advance(engine, clock)
    assert engine.error["code"] == "TIMEOUT"
    engine.submit(request(clock, "reset_fault", "reset"), True)
    engine.submit(request(clock, rid="wrong-source", source_location="B"))
    advance(engine, clock)
    assert engine.error["code"] == "OBJECT_NOT_FOUND"


def test_validation_and_world_reset_rules(sim):
    engine, clock = sim
    for update in ({"sent_at": 0}, {"timeout_sec": float("nan")}, {"schema_version":"2"}, {"target_location":"XYZ"}, {"unexpected":True}):
        result = engine.submit(request(clock, rid=str(update), **update))
        assert result["event"] == "rejected"
    before = copy.deepcopy(engine.config)
    with pytest.raises(ProtocolError):
        engine.configure(dict(motion_sec=-1))
    assert before == engine.config
    engine.submit(request(clock))
    with pytest.raises(ProtocolError):
        engine.reset_world()


def test_can_place_in_occupied_zone_and_requires_grasp(sim):
    engine, clock = sim
    assert engine.submit(request(clock, "place", "place"))["error"]["code"] == "NOT_HOLDING_OBJECT"
    assert engine.submit(request(clock, target_location="B"))["event"] == "accepted"
    advance(engine, clock)
    assert engine.objects["P01"] == engine.objects["R01"] == "B"


def test_bad_payloads_do_not_destroy_original_job(sim):
    engine, clock = sim
    job = request(clock)
    engine.submit(job)
    for raw in (None, [], {"request_id": 42}, dict(job, source_location=[])):
        assert engine.submit(raw)["event"] == "rejected"
    assert engine.active["request_id"] == job["request_id"]
    advance(engine, clock)
    assert engine.submit(job)["outcome"] == "SUCCEEDED"
