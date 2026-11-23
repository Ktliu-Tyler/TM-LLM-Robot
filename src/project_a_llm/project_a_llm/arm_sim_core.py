"""Deterministic, non-hardware arm protocol/state machine. Caller serializes access."""
import copy
import json
import math
import time
import uuid
from collections import OrderedDict, deque

PREFIX = "/project_a/arm/v1"
LOCATIONS = {"A1": [-0.42, 0.22, 0.04], "A2": [-0.22, 0.42, 0.04],
             "B1": [0.22, 0.42, 0.04], "B2": [0.42, 0.22, 0.04],
             "工作檯桌面": [-0.28, -0.28, 0.04], "交付區": [0.28, -0.28, 0.04]}
HOME = [0.0, 0.28, 0.42]
FAULTS = ("none", "object_not_found", "camera_timeout", "grasp_failed",
          "place_verification_failed", "singularity", "control_deviation")


class ProtocolError(ValueError):
    def __init__(self, code, message):
        self.code = code
        super().__init__(message)


def finite(value, low, high, name):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or not low <= value <= high:
        raise ProtocolError("INVALID_REQUEST", f"{name} must be {low}..{high}")
    return float(value)


def validate(data, control=False):
    if not isinstance(data, dict):
        raise ProtocolError("INVALID_REQUEST", "JSON object required")
    fields = {"schema_version", "request_id", "command", "sent_at"}
    fields |= {"target_request_id"} if control else {"object_id", "source_location", "target_location", "timeout_sec", "user_id"}
    if set(data) - fields:
        raise ProtocolError("INVALID_REQUEST", "Unknown fields")
    if data.get("schema_version") != "1.0":
        raise ProtocolError("UNSUPPORTED_VERSION", "schema_version must be 1.0")
    for key in ("request_id", "command"):
        if not isinstance(data.get(key), str) or not data[key].strip() or len(data[key]) > 128:
            raise ProtocolError("INVALID_REQUEST", "Invalid " + key)
    finite(data.get("sent_at"), 0, 1e12, "sent_at")
    commands = ("emergency_stop", "reset_stop", "cancel", "reset_fault") if control else ("pick", "place", "handover", "home")
    if data["command"] not in commands:
        raise ProtocolError("INVALID_COMMAND", "Unsupported command")
    required = {"pick": ("object_id", "source_location"), "place": ("object_id", "target_location"),
                "handover": ("object_id", "source_location", "target_location"), "home": (),
                "cancel": ("target_request_id",)}.get(data["command"], ())
    for key in required:
        if not isinstance(data.get(key), str) or not data[key].strip() or len(data[key]) > 128:
            raise ProtocolError("INVALID_REQUEST", "Missing/invalid " + key)
    for key in ("object_id", "source_location", "target_location", "target_request_id"):
        if key in data and key not in required:
            raise ProtocolError("INVALID_REQUEST", "Unexpected " + key)
    if not control:
        finite(data.get("timeout_sec", 60), 1, 300, "timeout_sec")
        if not isinstance(data.get("user_id", ""), str) or len(data.get("user_id", "")) > 64:
            raise ProtocolError("INVALID_REQUEST", "Invalid user_id")
    return copy.deepcopy(data)


class ArmSimulator:
    def __init__(self, publish=None, clock=time.monotonic, wall=time.time):
        self.clock, self.wall = clock, wall
        self.publish = publish or (lambda event: None)
        self.boot_id = str(uuid.uuid4())
        self.seq = 0
        self.events = deque(maxlen=300)
        self.requests = OrderedDict()
        self.mode, self.phase = "IDLE", "IDLE"
        self.active = None
        self.held_object = None
        self.tcp = HOME.copy()
        self.gripper = "OPEN"
        self.error = None
        self.plan = []
        self.step_index = 0
        self.config = dict(vision_sec=1.5, motion_sec=1.8, gripper_sec=0.7, fault="none")
        self.objects = {"P01": "A1", "E01": "A2", "R01": "B1"}
        self.world_source = "demo"
        self.world_used = False
        self.last_request = None

    def event(self, kind, request_id, **fields):
        self.seq += 1
        value = dict(schema_version="1.0", boot_id=self.boot_id, seq=self.seq,
                     timestamp=self.wall(), simulated=True, request_id=request_id,
                     event=kind, state=self.mode, phase=self.phase, **fields)
        self.events.append(value)
        if request_id in self.requests:
            self.requests[request_id]["last_event"] = value
        self.publish(copy.deepcopy(value))
        return value

    def reject(self, request_id, code, message):
        return self.event("rejected", request_id, error=dict(code=code, message=message), terminal=True)

    def submit(self, raw, control=False):
        rid = raw.get("request_id", "") if isinstance(raw, dict) else ""
        if not isinstance(rid, str):
            rid = ""
        original = self.requests.get(rid, {}).get("last_event")
        try:
            data = validate(raw, control)
            fingerprint = json.dumps([control, data], sort_keys=True, ensure_ascii=False)
            if rid in self.requests:
                record = self.requests[rid]
                if record["fingerprint"] != fingerprint:
                    # A conflict must not replace the original request's replay record.
                    previous = record.get("last_event")
                    answer = self.reject(rid, "ID_CONFLICT", "ID already used with different content")
                    record["last_event"] = previous
                    return answer
                replay = copy.deepcopy(record["last_event"])
                replay["replayed"] = True
                self.publish(replay)
                return replay
            # Emergency stop is always honored even if the sender clock is stale.
            if data["command"] != "emergency_stop" and not -2 <= self.wall() - data["sent_at"] <= 10:
                raise ProtocolError("STALE_REQUEST", "sent_at outside -2..10 second window")
            if len(self.requests) >= 1024:
                victim = next((key for key in self.requests if not self.active or key != self.active["request_id"]), None)
                if victim:
                    del self.requests[victim]
            self.requests[rid] = dict(fingerprint=fingerprint)
            if control:
                return self.control(data)
            return self.start(data)
        except ProtocolError as error:
            answer = self.reject(rid, error.code, str(error))
            if original is not None:
                self.requests[rid]["last_event"] = original
            return answer

    def control(self, data):
        rid, cmd = data["request_id"], data["command"]
        if cmd == "emergency_stop":
            self.mode = "ESTOP"
            self.error = dict(code="EMERGENCY_STOP", message="Software stop latched")
            if self.active:
                self.finish("STOPPED", self.error)
            self.phase = "ESTOP"
        elif cmd == "reset_stop":
            if self.mode != "ESTOP":
                raise ProtocolError("INVALID_STATE", "Arm is not stopped")
            self.mode, self.phase, self.error = "IDLE", "IDLE", None
        elif cmd == "reset_fault":
            if self.mode != "FAULT":
                raise ProtocolError("INVALID_STATE", "Arm is not faulted")
            self.mode, self.phase, self.error = "IDLE", "IDLE", None
        elif cmd == "cancel":
            if not self.active or data["target_request_id"] != self.active["request_id"]:
                raise ProtocolError("NOT_ACTIVE", "Target is not the active request")
            self.mode = "IDLE"
            self.finish("CANCELED", dict(code="CANCELED", message="Canceled by operator"))
            self.phase = "IDLE"
        return self.event("control_completed", rid, command=cmd, terminal=True,
                          held_object=self.held_object)

    def start(self, data):
        if self.mode != "IDLE":
            raise ProtocolError("BUSY" if self.mode == "BUSY" else "STOP_LATCHED" if self.mode == "ESTOP" else "FAULT_LATCHED", "Arm is not ready")
        cmd, obj = data["command"], data.get("object_id")
        for key in ("source_location", "target_location"):
            if key in data and data[key] not in LOCATIONS:
                raise ProtocolError("UNKNOWN_LOCATION", data[key])
        if cmd in ("pick", "handover", "home") and self.held_object:
            raise ProtocolError("GRIPPER_OCCUPIED", "Place held object before this command")
        if cmd == "place" and self.held_object != obj:
            raise ProtocolError("NOT_HOLDING_OBJECT", "Requested object is not held")
        if cmd == "handover" and data["source_location"] == data["target_location"]:
            raise ProtocolError("INVALID_REQUEST", "Source and target must differ")
        target = data.get("target_location")
        if target in ("A1", "A2", "B1", "B2") and any(k != obj and v == target for k, v in self.objects.items()):
            raise ProtocolError("TARGET_OCCUPIED", "Target slot is occupied")
        self.active = data
        self.world_used = True
        self.error = None
        self.mode = "BUSY"
        self.started_at = self.clock()
        self.task_config = self.config.copy()
        self.config["fault"] = "none"
        self.plan = []
        v, m, g = (self.task_config[key] for key in ("vision_sec", "motion_sec", "gripper_sec"))
        def add(phase, seconds, target=None):
            self.plan.append((phase, seconds, target))
        def above(location):
            p = LOCATIONS[location].copy()
            p[2] = 0.30
            return p
        if cmd in ("pick", "handover"):
            source = data["source_location"]
            add("VERIFYING_SOURCE", v)
            add("APPROACHING_SOURCE", m, above(source))
            add("DESCENDING_PICK", m * 0.6, LOCATIONS[source])
            add("GRASPING", g)
            add("VERIFYING_GRASP", v * 0.5)
            add("LIFTING", m * 0.6, above(source))
        if cmd in ("place", "handover"):
            add("MOVING_TO_TARGET", m, above(target))
            add("DESCENDING_PLACE", m * 0.6, LOCATIONS[target])
            add("RELEASING", g)
            add("VERIFYING_PLACE", v)
            add("RETREATING", m * 0.6, above(target))
        if cmd == "home":
            add("HOMING", m * 1.5, HOME)
        self.step_index = 0
        accepted = self.event("accepted", data["request_id"], command=cmd, request=dict(data), terminal=False)
        self.begin_step()
        return accepted

    def begin_step(self):
        self.phase = self.plan[self.step_index][0]
        self.step_started = self.clock()
        self.step_origin = self.tcp.copy()
        self.event("phase_changed", self.active["request_id"], terminal=False,
                   progress=round(self.step_index / len(self.plan), 3))

    def fail(self, code, message):
        self.error = dict(code=code, message=message)
        self.mode = "FAULT"
        self.finish("FAILED", self.error)
        self.phase = "FAULT"

    def tick(self):
        if not self.active:
            return
        if self.clock() - self.started_at >= self.active.get("timeout_sec", 60):
            self.fail("TIMEOUT", "Execution deadline exceeded")
            return
        phase, duration, target = self.plan[self.step_index]
        t = min(1.0, (self.clock() - self.step_started) / duration)
        fault = self.task_config["fault"]
        if target and t >= 0.35 and fault in ("singularity", "control_deviation"):
            self.fail("SINGULARITY" if fault == "singularity" else "CONTROL_DEVIATION", "Injected motion fault; trajectory frozen")
            return
        if target:
            smooth = t * t * (3 - 2 * t)
            self.tcp = [a + (b - a) * smooth for a, b in zip(self.step_origin, target)]
        if t < 1:
            return
        data = self.active
        rid, obj = data["request_id"], data.get("object_id")
        if phase == "VERIFYING_SOURCE":
            if fault == "camera_timeout":
                self.fail("CAMERA_TIMEOUT", "Simulated camera timed out")
                return
            if fault == "object_not_found" or self.objects.get(obj) != data["source_location"]:
                self.fail("OBJECT_NOT_FOUND", "Object not observed at requested source")
                return
            self.event("object_found", rid, object_id=obj, location=data["source_location"],
                       evidence=dict(method="simulated_camera", confidence=1.0, frame_id="workbench", position_m=LOCATIONS[data["source_location"]]), terminal=False)
        elif phase == "GRASPING":
            self.gripper = "CLOSED"
            if fault != "grasp_failed":
                self.held_object = obj
                self.objects[obj] = "GRIPPER"
        elif phase == "VERIFYING_GRASP":
            if fault == "grasp_failed":
                self.gripper = "OPEN"
                self.fail("GRASP_FAILED", "Simulated grasp sensor reports empty")
                return
            self.held_object = obj
            self.objects[obj] = "GRIPPER"
        elif phase == "LIFTING":
            self.event("pick_completed", rid, object_id=obj, source_location=data["source_location"], held_object=obj, terminal=False)
        elif phase == "RELEASING":
            self.objects[obj] = data["target_location"]
            self.held_object = None
            self.gripper = "OPEN"
        elif phase == "VERIFYING_PLACE":
            if fault == "place_verification_failed":
                self.fail("PLACE_VERIFICATION_FAILED", "Released object; destination not confirmed by camera")
                return
            self.event("place_completed", rid, object_id=obj, target_location=data["target_location"], verified=True, terminal=False)
        self.step_index += 1
        if self.step_index >= len(self.plan):
            self.mode = "IDLE"
            self.finish("SUCCEEDED")
            self.phase = "IDLE"
        else:
            self.begin_step()

    def finish(self, outcome, error=None):
        data = self.active
        self.event("task_completed", data["request_id"], outcome=outcome, terminal=True,
                   command=data["command"], object_id=data.get("object_id"),
                   object_location=self.objects.get(data.get("object_id")),
                   held_object=self.held_object, error=error, physical_completion=False)
        self.last_request = dict(request_id=data["request_id"], outcome=outcome, error=error)
        self.active = None
        self.plan = []

    def configure(self, data):
        if self.active:
            raise ProtocolError("BUSY", "Change delays only while idle")
        if not isinstance(data, dict) or set(data) - set(self.config):
            raise ProtocolError("INVALID_REQUEST", "Unknown simulation configuration")
        values = self.config.copy()
        for key in ("vision_sec", "motion_sec", "gripper_sec"):
            if key in data:
                values[key] = finite(data[key], 0.1, 10, key)
        if "fault" in data:
            if data["fault"] not in FAULTS:
                raise ProtocolError("INVALID_REQUEST", "Unknown injected fault")
            values["fault"] = data["fault"]
        self.config = values
        return copy.deepcopy(values)

    def reset_world(self, objects=None):
        if self.active or self.mode != "IDLE" or self.held_object:
            raise ProtocolError("INVALID_STATE", "Reset requires idle, unlatched arm and empty gripper")
        values = objects if objects is not None else {"P01": "A1", "E01": "A2", "R01": "B1"}
        if not isinstance(values, dict) or not values or any(not isinstance(k, str) or not k or len(k) > 128 or v not in LOCATIONS for k, v in values.items()):
            raise ProtocolError("INVALID_REQUEST", "World requires object IDs and known locations")
        for slot in ("A1", "A2", "B1", "B2"):
            if list(values.values()).count(slot) > 1:
                raise ProtocolError("TARGET_OCCUPIED", "Multiple objects in single slot")
        self.objects = dict(values)
        self.world_source = "snapshot" if objects is not None else "demo"
        self.world_used = True

    def snapshot(self):
        return copy.deepcopy(dict(schema_version="1.0", boot_id=self.boot_id, timestamp=self.wall(),
            simulated=True, state=self.mode, phase=self.phase, seq=self.seq,
            active_request_id=self.active["request_id"] if self.active else None,
            active_request=self.active,
            command=self.active["command"] if self.active else None,
            held_object=self.held_object, gripper=self.gripper, tcp_position_m=self.tcp,
            frame_id="workbench", error=self.error, last_request=self.last_request,
            objects=self.objects, locations=LOCATIONS, config=self.config, world_source=self.world_source,
            progress=round(self.step_index / len(self.plan), 3) if self.plan else None))
