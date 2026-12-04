"""Pluggable hardware driver abstraction and safe dry-run driver for TM5/Arm API v1."""
import threading
import time

from project_a_arm_node.protocol import (
    DEFAULT_LOCATION_COORDS_M,
    DEMO_OBJECTS,
    HOME_TCP_M,
    INJECTABLE_FAULTS,
)


class ArmDriverError(RuntimeError):
    """Operational fault raised by a hardware driver during task execution."""

    def __init__(self, code, message):
        self.code = code
        super().__init__(message)


class ArmInterrupted(RuntimeError):
    """Internal signal raised when an active task is stopped, canceled, or timed out."""

    def __init__(self, reason):
        self.reason = reason
        super().__init__(reason)


class ExecutionContext:
    """Thread-safe cancellation and deadline guard passed to driver steps."""

    def __init__(self, request, deadline_mono, clock=time.monotonic):
        self.request = request
        self.deadline_mono = deadline_mono
        self.clock = clock
        self._event = threading.Event()
        self._reason = None
        self._lock = threading.Lock()

    def interrupt(self, reason):
        with self._lock:
            if self._reason is None:
                self._reason = reason
                self._event.set()

    @property
    def reason(self):
        with self._lock:
            return self._reason

    def check(self):
        with self._lock:
            if self._reason is not None:
                raise ArmInterrupted(self._reason)
        if self.clock() >= self.deadline_mono:
            self.interrupt("TIMEOUT")
            raise ArmInterrupted("TIMEOUT")

    def sleep(self, seconds):
        """Sleep up to `seconds`, waking immediately on stop/cancel/timeout."""
        end = min(self.deadline_mono, self.clock() + max(0.0, float(seconds)))
        while True:
            self.check()
            remaining = end - self.clock()
            if remaining <= 0:
                self.check()
                return
            if self._event.wait(timeout=min(0.05, remaining)):
                self.check()


class ArmHardwareDriver:
    """Base interface for plugging real TM5 (or custom robot) control into ArmExecutor.

    Teammates implementing physical TM5 control can either:
    1. Subclass `ArmHardwareDriver` and pass `--ros-args -p driver_class:=pkg.mod:ClassName`
       to `robot_node`, letting `ArmExecutor` handle all JSON validation, dedup, state
       heartbeats, and event ordering; OR
    2. Write a standalone ROS 2 node subscribing/publishing `/project_a/arm/v1/*` directly
       and run `lan_gateway` alongside it on the robot PC.
    """

    is_physical = True

    def current_tcp_m(self):
        return list(HOME_TCP_M)

    def on_emergency_stop(self):
        """Called immediately from the incoming command thread when emergency_stop arrives."""

    def on_cancel(self, request_id):
        """Called immediately from the incoming command thread when cancel arrives."""

    def verify_source(self, object_id, source_location, ctx):
        raise NotImplementedError

    def approach_source(self, object_id, source_location, evidence, ctx):
        raise NotImplementedError

    def descend_pick(self, object_id, source_location, evidence, ctx):
        raise NotImplementedError

    def grasp(self, object_id, source_location, ctx):
        raise NotImplementedError

    def verify_grasp(self, object_id, source_location, ctx):
        raise NotImplementedError

    def lift(self, object_id, source_location, ctx):
        raise NotImplementedError

    def move_to_target(self, object_id, target_location, ctx):
        raise NotImplementedError

    def descend_place(self, object_id, target_location, ctx):
        raise NotImplementedError

    def release(self, object_id, target_location, ctx):
        raise NotImplementedError

    def verify_place(self, object_id, target_location, ctx):
        raise NotImplementedError

    def retreat(self, object_id, target_location, ctx):
        raise NotImplementedError

    def home(self, ctx):
        raise NotImplementedError


class DryRunDriver(ArmHardwareDriver):
    """Hardware-free standalone driver for cross-device API & ROS 2 integration testing."""

    is_physical = False

    def __init__(self, logger=None, strict_world=False):
        self._lock = threading.RLock()
        self._tcp = list(HOME_TCP_M)
        self._logger = logger or (lambda msg: None)
        self.strict_world = bool(strict_world)
        self.objects = dict(DEMO_OBJECTS)
        self.config = {
            "vision_sec": 0.6,
            "motion_sec": 0.8,
            "gripper_sec": 0.4,
            "fault": "none",
            "strict_world": self.strict_world,
        }

    def current_tcp_m(self):
        with self._lock:
            return list(self._tcp)

    def snapshot_extra(self):
        with self._lock:
            return {
                "driver": "dry_run",
                "config": dict(self.config),
                "objects": dict(self.objects),
                "locations": DEFAULT_LOCATION_COORDS_M,
            }

    def configure(self, patch):
        with self._lock:
            updated = dict(self.config)
            for key in ("vision_sec", "motion_sec", "gripper_sec"):
                if key in patch:
                    val = float(patch[key])
                    if not 0.02 <= val <= 30.0:
                        raise ValueError(f"{key} must be 0.02..30.0")
                    updated[key] = val
            if "fault" in patch:
                if patch["fault"] not in INJECTABLE_FAULTS:
                    raise ValueError(f"Unsupported fault: {patch['fault']}")
                updated["fault"] = patch["fault"]
            if "strict_world" in patch:
                if not isinstance(patch["strict_world"], bool):
                    raise ValueError("strict_world must be boolean")
                updated["strict_world"] = patch["strict_world"]
                self.strict_world = patch["strict_world"]
            self.config = updated
            return dict(self.config)

    def reset_world(self, mapping=None):
        with self._lock:
            self.objects = dict(DEMO_OBJECTS if mapping is None else mapping)
            return dict(self.objects)

    def consume_task_config(self):
        with self._lock:
            cfg = dict(self.config)
            self.config["fault"] = "none"
            return cfg

    def _move_smooth(self, target, duration, fault, ctx):
        with self._lock:
            origin = list(self._tcp)
        steps = max(2, int(max(0.04, duration) / 0.04))
        step_dt = duration / steps
        for i in range(1, steps + 1):
            ctx.sleep(step_dt)
            ratio = i / steps
            if ratio >= 0.35 and fault in ("singularity", "control_deviation"):
                code = "SINGULARITY" if fault == "singularity" else "CONTROL_DEVIATION"
                raise ArmDriverError(code, f"Dry-run injected {fault}")
            smooth = ratio * ratio * (3.0 - 2.0 * ratio)
            with self._lock:
                self._tcp = [a + (b - a) * smooth for a, b in zip(origin, target)]

    @staticmethod
    def _above(location):
        pos = list(DEFAULT_LOCATION_COORDS_M[location])
        pos[2] = 0.30
        return pos

    def verify_source(self, object_id, source_location, ctx):
        cfg = ctx.task_cfg
        self._logger(f"[DryRun] Verifying {object_id} at {source_location}")
        ctx.sleep(cfg["vision_sec"])
        if cfg["fault"] == "camera_timeout":
            raise ArmDriverError("CAMERA_TIMEOUT", "Dry-run camera timed out")
        with self._lock:
            known_loc = self.objects.get(object_id)
            strict = cfg["strict_world"]
        if cfg["fault"] == "object_not_found" or (strict and known_loc != source_location):
            raise ArmDriverError("OBJECT_NOT_FOUND", f"{object_id} not observed at {source_location}")
        return {
            "method": "dry_run_vision",
            "confidence": 1.0,
            "frame_id": "workbench",
            "position_m": list(DEFAULT_LOCATION_COORDS_M[source_location]),
        }

    def approach_source(self, object_id, source_location, evidence, ctx):
        cfg = ctx.task_cfg
        self._logger(f"[DryRun] Approaching above {source_location}")
        self._move_smooth(self._above(source_location), cfg["motion_sec"], cfg["fault"], ctx)

    def descend_pick(self, object_id, source_location, evidence, ctx):
        cfg = ctx.task_cfg
        self._logger(f"[DryRun] Descending to pick {object_id} at {source_location}")
        self._move_smooth(
            list(DEFAULT_LOCATION_COORDS_M[source_location]),
            cfg["motion_sec"] * 0.6,
            cfg["fault"],
            ctx,
        )

    def grasp(self, object_id, source_location, ctx):
        cfg = ctx.task_cfg
        self._logger(f"[DryRun] Closing gripper on {object_id}")
        ctx.sleep(cfg["gripper_sec"])
        if cfg["fault"] != "grasp_failed":
            with self._lock:
                self.objects[object_id] = "GRIPPER"

    def verify_grasp(self, object_id, source_location, ctx):
        cfg = ctx.task_cfg
        ctx.sleep(cfg["vision_sec"] * 0.5)
        if cfg["fault"] == "grasp_failed":
            raise ArmDriverError("GRASP_FAILED", "Dry-run grasp verification failed")
        with self._lock:
            self.objects[object_id] = "GRIPPER"

    def lift(self, object_id, source_location, ctx):
        cfg = ctx.task_cfg
        self._logger(f"[DryRun] Lifting {object_id} from {source_location}")
        self._move_smooth(self._above(source_location), cfg["motion_sec"] * 0.6, cfg["fault"], ctx)

    def move_to_target(self, object_id, target_location, ctx):
        cfg = ctx.task_cfg
        self._logger(f"[DryRun] Moving {object_id} above {target_location}")
        self._move_smooth(self._above(target_location), cfg["motion_sec"], cfg["fault"], ctx)

    def descend_place(self, object_id, target_location, ctx):
        cfg = ctx.task_cfg
        self._logger(f"[DryRun] Descending to place {object_id} at {target_location}")
        self._move_smooth(
            list(DEFAULT_LOCATION_COORDS_M[target_location]),
            cfg["motion_sec"] * 0.6,
            cfg["fault"],
            ctx,
        )

    def release(self, object_id, target_location, ctx):
        cfg = ctx.task_cfg
        self._logger(f"[DryRun] Releasing {object_id} at {target_location}")
        ctx.sleep(cfg["gripper_sec"])
        with self._lock:
            self.objects[object_id] = target_location

    def verify_place(self, object_id, target_location, ctx):
        cfg = ctx.task_cfg
        ctx.sleep(cfg["vision_sec"])
        if cfg["fault"] == "place_verification_failed":
            raise ArmDriverError(
                "PLACE_VERIFICATION_FAILED",
                "Released object; destination not confirmed by camera",
            )

    def retreat(self, object_id, target_location, ctx):
        cfg = ctx.task_cfg
        self._logger(f"[DryRun] Retreating above {target_location}")
        self._move_smooth(self._above(target_location), cfg["motion_sec"] * 0.6, cfg["fault"], ctx)

    def home(self, ctx):
        cfg = ctx.task_cfg
        self._logger("[DryRun] Moving to HOME standby pose")
        self._move_smooth(list(HOME_TCP_M), cfg["motion_sec"] * 1.2, cfg["fault"], ctx)

    def on_emergency_stop(self):
        self._logger("[DryRun] EMERGENCY STOP triggered")

    def on_cancel(self, request_id):
        self._logger(f"[DryRun] CANCEL triggered for {request_id}")
