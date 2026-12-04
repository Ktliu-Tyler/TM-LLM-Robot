"""Thread-safe asynchronous Arm API v1 state machine for standalone robot ROS 2 node."""
import copy
import json
import threading
import time
import uuid
from collections import OrderedDict, deque

from project_a_arm_node.driver_base import (
    ArmDriverError,
    ArmInterrupted,
    DryRunDriver,
    ExecutionContext,
)
from project_a_arm_node.protocol import (
    LAN_HEADER,
    ProtocolError,
    SCHEMA_VERSION,
    VALID_LOCATIONS,
    validate_message,
)

__all__ = ["ArmExecutor", "LAN_HEADER"]


class ArmExecutor:
    """Executes pick/place/handover/home on a worker thread while keeping control responsive."""

    def __init__(
        self,
        driver=None,
        publish_event=None,
        simulated=False,
        max_past_skew_sec=10.0,
        max_future_skew_sec=2.0,
        valid_locations=VALID_LOCATIONS,
        clock=time.monotonic,
        wall=time.time,
    ):
        self.lock = threading.RLock()
        self.driver = driver or DryRunDriver()
        self._publish_cb = publish_event or (lambda event: None)
        self.simulated = bool(simulated)
        self.max_past_skew_sec = float(max_past_skew_sec)
        self.max_future_skew_sec = float(max_future_skew_sec)
        self.valid_locations = set(valid_locations)
        self.clock = clock
        self.wall = wall

        self.boot_id = str(uuid.uuid4())
        self.seq = 0
        self.events = deque(maxlen=300)
        self.requests = OrderedDict()

        self.mode = "IDLE"
        self.phase = "IDLE"
        self.progress = None
        self.active = None
        self.active_ctx = None
        self.held_object = None
        self.known_locations = {}
        self.gripper = "OPEN"
        self.error = None
        self.last_request = None

    def _emit(self, kind, request_id, **fields):
        """Emit an event while holding self.lock, then invoke publish callback."""
        self.seq += 1
        payload = {
            "schema_version": SCHEMA_VERSION,
            "boot_id": self.boot_id,
            "seq": self.seq,
            "timestamp": self.wall(),
            "simulated": self.simulated,
            "request_id": request_id,
            "event": kind,
            "state": self.mode,
            "phase": self.phase,
            **fields,
        }
        self.events.append(payload)
        if request_id in self.requests:
            self.requests[request_id]["last_event"] = payload
        out = copy.deepcopy(payload)
        self._publish_cb(out)
        return out

    def reject(self, request_id, code, message):
        with self.lock:
            return self._emit(
                "rejected",
                request_id,
                error={"code": code, "message": message},
                terminal=True,
            )

    def submit(self, raw, control=False):
        with self.lock:
            rid = raw.get("request_id", "") if isinstance(raw, dict) else ""
            if not isinstance(rid, str):
                rid = ""
            original = self.requests.get(rid, {}).get("last_event")
            try:
                data = validate_message(raw, control=control)
                fingerprint = json.dumps([control, data], sort_keys=True, ensure_ascii=False)
                if rid in self.requests:
                    record = self.requests[rid]
                    if record["fingerprint"] != fingerprint:
                        prev = record.get("last_event")
                        ans = self._emit(
                            "rejected",
                            rid,
                            error={
                                "code": "ID_CONFLICT",
                                "message": "ID already used with different content",
                            },
                            terminal=True,
                        )
                        record["last_event"] = prev
                        return ans
                    replay = copy.deepcopy(record["last_event"])
                    replay["replayed"] = True
                    self._publish_cb(copy.deepcopy(replay))
                    return replay

                if data["command"] != "emergency_stop":
                    skew = self.wall() - data["sent_at"]
                    if not (-self.max_future_skew_sec <= skew <= self.max_past_skew_sec):
                        raise ProtocolError(
                            "STALE_REQUEST",
                            f"sent_at skew {skew:.2f}s outside "
                            f"{-self.max_future_skew_sec}..{self.max_past_skew_sec}s window",
                        )

                if len(self.requests) >= 1024:
                    active_id = self.active["request_id"] if self.active else None
                    victim = next((k for k in self.requests if k != active_id), None)
                    if victim is not None:
                        del self.requests[victim]
                self.requests[rid] = {"fingerprint": fingerprint}
                if control:
                    return self._handle_control(data)
                return self._start_action(data)
            except ProtocolError as err:
                ans = self._emit(
                    "rejected",
                    rid,
                    error={"code": err.code, "message": str(err)},
                    terminal=True,
                )
                if original is not None and rid in self.requests:
                    self.requests[rid]["last_event"] = original
                return ans

    def _handle_control(self, data):
        rid, cmd = data["request_id"], data["command"]
        if cmd == "emergency_stop":
            self.mode = "ESTOP"
            self.error = {"code": "EMERGENCY_STOP", "message": "Software emergency stop latched"}
            if self.active_ctx is not None:
                self.active_ctx.interrupt("EMERGENCY_STOP")
            self.driver.on_emergency_stop()
            if self.active is not None:
                self._finish_locked("STOPPED", self.error, physical=False)
            self.phase = "ESTOP"
            self.progress = None
        elif cmd == "reset_stop":
            if self.mode != "ESTOP":
                raise ProtocolError("INVALID_STATE", "Arm is not in ESTOP")
            self.mode, self.phase, self.error, self.progress = "IDLE", "IDLE", None, None
        elif cmd == "reset_fault":
            if self.mode != "FAULT":
                raise ProtocolError("INVALID_STATE", "Arm is not in FAULT")
            self.mode, self.phase, self.error, self.progress = "IDLE", "IDLE", None, None
        elif cmd == "cancel":
            target_id = data["target_request_id"]
            if self.active is None or self.active["request_id"] != target_id:
                raise ProtocolError("NOT_ACTIVE", "Target is not the active request")
            if self.active_ctx is not None:
                self.active_ctx.interrupt("CANCELED")
            self.driver.on_cancel(target_id)
            self.mode = "IDLE"
            self._finish_locked(
                "CANCELED",
                {"code": "CANCELED", "message": "Canceled by operator"},
                physical=False,
            )
            self.phase = "IDLE"
            self.progress = None
        return self._emit(
            "control_completed",
            rid,
            command=cmd,
            held_object=self.held_object,
            terminal=True,
        )

    def _start_action(self, data):
        if self.mode != "IDLE":
            code = (
                "BUSY"
                if self.mode == "BUSY"
                else "STOP_LATCHED"
                if self.mode == "ESTOP"
                else "FAULT_LATCHED"
            )
            raise ProtocolError(code, f"Arm is {self.mode}")
        cmd = data["command"]
        obj = data.get("object_id")
        for key in ("source_location", "target_location"):
            if key in data and data[key] not in self.valid_locations:
                raise ProtocolError("UNKNOWN_LOCATION", data[key])
        if cmd in ("pick", "handover", "home") and self.held_object:
            raise ProtocolError("GRIPPER_OCCUPIED", "Place held object before this command")
        if cmd == "place" and self.held_object != obj:
            raise ProtocolError("NOT_HOLDING_OBJECT", "Requested object is not held")
        if cmd == "handover" and data["source_location"] == data["target_location"]:
            raise ProtocolError("INVALID_REQUEST", "Source and target must differ")

        phases = []
        if cmd in ("pick", "handover"):
            phases.extend([
                "VERIFYING_SOURCE",
                "APPROACHING_SOURCE",
                "DESCENDING_PICK",
                "GRASPING",
                "VERIFYING_GRASP",
                "LIFTING",
            ])
        if cmd in ("place", "handover"):
            phases.extend([
                "MOVING_TO_TARGET",
                "DESCENDING_PLACE",
                "RELEASING",
                "VERIFYING_PLACE",
                "RETREATING",
            ])
        if cmd == "home":
            phases.append("HOMING")

        timeout_sec = float(data.get("timeout_sec", 60))
        ctx = ExecutionContext(data, self.clock() + timeout_sec, clock=self.clock)
        if hasattr(self.driver, "consume_task_config"):
            ctx.task_cfg = self.driver.consume_task_config()
        else:
            ctx.task_cfg = {}

        if obj and "source_location" in data and obj not in self.known_locations:
            self.known_locations[obj] = data["source_location"]

        self.active = copy.deepcopy(data)
        self.active_ctx = ctx
        self.error = None
        self.mode = "BUSY"
        self.phase = phases[0]
        self.progress = 0.0

        accepted = self._emit(
            "accepted",
            data["request_id"],
            command=cmd,
            request=copy.deepcopy(data),
            terminal=False,
        )
        self._emit("phase_changed", data["request_id"], progress=0.0, terminal=False)
        worker = threading.Thread(
            target=self._run_worker,
            args=(ctx, phases),
            name=f"arm-task-{data['request_id'][:12]}",
            daemon=True,
        )
        worker.start()
        return accepted

    def _enter_phase(self, ctx, phase, index, total):
        with self.lock:
            if self.active_ctx is not ctx:
                raise ArmInterrupted("SUPERSEDED")
            ctx.check()
            self.phase = phase
            self.progress = round(index / total, 3)
            self._emit(
                "phase_changed",
                ctx.request["request_id"],
                progress=self.progress,
                terminal=False,
            )

    def _run_worker(self, ctx, phases):
        req = ctx.request
        rid = req["request_id"]
        obj = req.get("object_id")
        source = req.get("source_location")
        target = req.get("target_location")
        evidence = None
        total = len(phases)
        try:
            for idx, phase in enumerate(phases):
                if idx > 0:
                    self._enter_phase(ctx, phase, idx, total)
                ctx.check()

                if phase == "VERIFYING_SOURCE":
                    evidence = self.driver.verify_source(obj, source, ctx)
                    with self.lock:
                        if self.active_ctx is not ctx:
                            return
                        self.known_locations[obj] = source
                        self._emit(
                            "object_found",
                            rid,
                            object_id=obj,
                            location=source,
                            evidence=evidence,
                            terminal=False,
                        )
                elif phase == "APPROACHING_SOURCE":
                    self.driver.approach_source(obj, source, evidence, ctx)
                elif phase == "DESCENDING_PICK":
                    self.driver.descend_pick(obj, source, evidence, ctx)
                elif phase == "GRASPING":
                    self.driver.grasp(obj, source, ctx)
                    with self.lock:
                        if self.active_ctx is not ctx:
                            return
                        self.gripper = "CLOSED"
                        if ctx.task_cfg.get("fault") != "grasp_failed":
                            self.held_object = obj
                            self.known_locations[obj] = "GRIPPER"
                elif phase == "VERIFYING_GRASP":
                    try:
                        self.driver.verify_grasp(obj, source, ctx)
                    except ArmDriverError:
                        with self.lock:
                            if self.active_ctx is ctx:
                                self.gripper = "OPEN"
                                self.held_object = None
                                self.known_locations[obj] = source
                        raise
                    with self.lock:
                        if self.active_ctx is not ctx:
                            return
                        self.held_object = obj
                        self.known_locations[obj] = "GRIPPER"
                elif phase == "LIFTING":
                    self.driver.lift(obj, source, ctx)
                    with self.lock:
                        if self.active_ctx is not ctx:
                            return
                        self._emit(
                            "pick_completed",
                            rid,
                            object_id=obj,
                            source_location=source,
                            held_object=obj,
                            terminal=False,
                        )
                elif phase == "MOVING_TO_TARGET":
                    self.driver.move_to_target(obj, target, ctx)
                elif phase == "DESCENDING_PLACE":
                    self.driver.descend_place(obj, target, ctx)
                elif phase == "RELEASING":
                    self.driver.release(obj, target, ctx)
                    with self.lock:
                        if self.active_ctx is not ctx:
                            return
                        self.held_object = None
                        self.gripper = "OPEN"
                        self.known_locations[obj] = target
                elif phase == "VERIFYING_PLACE":
                    self.driver.verify_place(obj, target, ctx)
                    with self.lock:
                        if self.active_ctx is not ctx:
                            return
                        self._emit(
                            "place_completed",
                            rid,
                            object_id=obj,
                            target_location=target,
                            verified=True,
                            terminal=False,
                        )
                elif phase == "RETREATING":
                    self.driver.retreat(obj, target, ctx)
                elif phase == "HOMING":
                    self.driver.home(ctx)

            with self.lock:
                if self.active_ctx is not ctx:
                    return
                self.mode = "IDLE"
                self._finish_locked(
                    "SUCCEEDED",
                    error=None,
                    physical=bool(self.driver.is_physical) and not self.simulated,
                )
                self.phase = "IDLE"
                self.progress = None
        except ArmInterrupted as interrupted:
            with self.lock:
                if self.active_ctx is not ctx:
                    return
                if interrupted.reason == "TIMEOUT":
                    err = {"code": "TIMEOUT", "message": "Execution deadline exceeded"}
                    self.error = err
                    self.mode = "FAULT"
                    self._finish_locked("FAILED", err, physical=False)
                    self.phase = "FAULT"
                    self.progress = None
        except ArmDriverError as drv_err:
            with self.lock:
                if self.active_ctx is not ctx:
                    return
                err = {"code": drv_err.code, "message": str(drv_err)}
                self.error = err
                self.mode = "FAULT"
                self._finish_locked("FAILED", err, physical=False)
                self.phase = "FAULT"
                self.progress = None
        except Exception as unexpected:  # pragma: no cover - defensive hardware guard
            with self.lock:
                if self.active_ctx is not ctx:
                    return
                err = {"code": "CONTROL_DEVIATION", "message": f"Driver exception: {unexpected}"}
                self.error = err
                self.mode = "FAULT"
                self._finish_locked("FAILED", err, physical=False)
                self.phase = "FAULT"
                self.progress = None

    def _finish_locked(self, outcome, error=None, physical=False):
        data = self.active
        obj = data.get("object_id")
        obj_loc = None
        if obj is not None:
            if self.held_object == obj:
                obj_loc = "GRIPPER"
            else:
                obj_loc = self.known_locations.get(obj)
        self._emit(
            "task_completed",
            data["request_id"],
            outcome=outcome,
            command=data["command"],
            object_id=obj,
            object_location=obj_loc,
            held_object=self.held_object,
            error=error,
            physical_completion=bool(physical),
            terminal=True,
        )
        self.last_request = {
            "request_id": data["request_id"],
            "outcome": outcome,
            "error": error,
        }
        self.active = None
        self.active_ctx = None

    def snapshot(self):
        with self.lock:
            snap = {
                "schema_version": SCHEMA_VERSION,
                "boot_id": self.boot_id,
                "timestamp": self.wall(),
                "simulated": self.simulated,
                "physical_driver": bool(self.driver.is_physical),
                "state": self.mode,
                "phase": self.phase,
                "seq": self.seq,
                "active_request_id": self.active["request_id"] if self.active else None,
                "active_request": copy.deepcopy(self.active),
                "command": self.active["command"] if self.active else None,
                "held_object": self.held_object,
                "gripper": self.gripper,
                "tcp_position_m": self.driver.current_tcp_m(),
                "frame_id": "workbench",
                "error": copy.deepcopy(self.error),
                "last_request": copy.deepcopy(self.last_request),
                "progress": self.progress,
            }
            if hasattr(self.driver, "snapshot_extra"):
                snap.update(self.driver.snapshot_extra())
            return snap
