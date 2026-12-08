"""Bounded sequential v1 arm execution (handover & store) from conversation worker thread."""
import json
import threading
import time
import uuid

from rclpy.qos import DurabilityPolicy, QoSProfile
from std_msgs.msg import String


class ChatArm:
    def __init__(self, node):
        self.condition = threading.Condition()
        self.state, self.seen = {}, 0
        self.pending = {}
        self.command = node.create_publisher(String, "/project_a/arm/v1/command", 10)
        self.control = node.create_publisher(String, "/project_a/arm/v1/control", 10)
        node.create_subscription(
            String,
            "/project_a/arm/v1/state",
            self.on_state,
            QoSProfile(depth=1, durability=DurabilityPolicy.TRANSIENT_LOCAL),
        )
        node.create_subscription(String, "/project_a/arm/v1/event", self.on_event, 100)
        node.create_subscription(String, "/project_a/workbench/arm_result", self.on_result, 100)

    def on_state(self, msg):
        with self.condition:
            self.state, self.seen = json.loads(msg.data), time.monotonic()
            self.condition.notify_all()

    def on_event(self, msg):
        data = json.loads(msg.data)
        with self.condition:
            item = self.pending.get(data.get("request_id"))
            if item is not None and data.get("boot_id") == item["boot"]:
                item["events"].append(data)
                if data.get("event") == "rejected":
                    item["result"] = dict(
                        execution="rejected",
                        error=data.get("error"),
                        simulated=bool(data.get("simulated", False)),
                        physical_completion=False,
                        terminal=True,
                    )
                self.condition.notify_all()

    def on_result(self, msg):
        data = json.loads(msg.data)
        with self.condition:
            item = self.pending.get(data.get("request_id"))
            if item is not None and data.get("boot_id") == item["boot"] and data.get("terminal"):
                item["result"] = data
                self.condition.notify_all()

    def snapshot(self):
        with self.condition:
            return {**self.state, "online": time.monotonic() - self.seen < 3}

    def execute(self, tasks, actor, turn_id, emit, *, store_request=None):
        receipts = []
        deadline = time.monotonic() + 300

        if store_request is not None:
            dispatch_items = [store_request]
        else:
            dispatch_items = [
                {
                    "command": "handover",
                    "object_id": t["object_id"],
                    "source_location": t["source_location"],
                    "target_location": t["target_location"],
                }
                for t in tasks
            ]

        if not dispatch_items:
            return dict(
                execution="noop",
                receipts=[],
                remaining=0,
                physical_completion=False,
            )

        for index, spec in enumerate(dispatch_items):
            rid = str(uuid.uuid5(uuid.NAMESPACE_URL, f"arm-v1/{turn_id}/{index}/{spec}"))
            cmd_name = spec.get("command", "handover")
            default_to = 120 if cmd_name == "store" else 90
            request = dict(
                schema_version="1.0",
                request_id=rid,
                command=cmd_name,
                sent_at=time.time(),
                timeout_sec=min(default_to, max(1, deadline - time.monotonic())),
                user_id=actor,
            )
            if cmd_name == "store":
                if spec.get("object_ids"):
                    request["object_ids"] = list(spec["object_ids"])
            else:
                for k in ("object_id", "source_location", "target_location"):
                    request[k] = spec[k]

            with self.condition:
                settle = time.monotonic() + 2
                while (
                    index
                    and self.state.get("active_request_id") == receipts[-1].get("request_id")
                    and time.monotonic() < settle
                ):
                    self.condition.wait(0.1)
                state = self.snapshot()
                if not state["online"] or state.get("state") != "IDLE" or state.get("held_object"):
                    err_label = (
                        "手臂目前處於暫停狀態（PAUSED），請先在控制面板選擇繼續或放棄放回"
                        if state.get("state") == "PAUSED"
                        else "手臂離線、忙碌、持物或故障"
                    )
                    rec = dict(execution="unavailable", error=err_label, state=state)
                    if spec.get("object_id"):
                        rec["object_id"] = spec["object_id"]
                    receipts.append(rec)
                    break
                item = dict(boot=state["boot_id"], events=[], result=None)
                self.pending[rid] = item

            try:
                emit("arm_dispatch", api="/project_a/arm/v1/command", command=request)
                self.command.publish(String(data=json.dumps(request, ensure_ascii=False)))
                expires = min(deadline, time.monotonic() + request["timeout_sec"] + 5)
                last_loop_mono = time.monotonic()
                while True:
                    now = time.monotonic()
                    dt = max(0.0, now - last_loop_mono)
                    last_loop_mono = now
                    with self.condition:
                        # Do not time out the request while the operator has paused the arm
                        if self.state.get("state") == "PAUSED":
                            expires = min(deadline, expires + dt)
                        events, item["events"] = item["events"], []
                        result = item["result"]
                        unavailable = (
                            time.monotonic() - self.seen > 3
                            or self.state.get("boot_id") != item["boot"]
                        )
                        if not result and not unavailable and time.monotonic() < expires:
                            self.condition.wait(0.2)
                    for event in events:
                        emit("arm_progress", result=event)
                    if result:
                        merged = dict(result)
                        if spec.get("object_id") and "object_id" not in merged:
                            merged["object_id"] = spec["object_id"]
                        receipts.append(merged)
                        break
                    if unavailable or time.monotonic() >= expires:
                        self.control.publish(
                            String(
                                data=json.dumps(
                                    dict(
                                        schema_version="1.0",
                                        request_id=str(uuid.uuid4()),
                                        command="cancel",
                                        target_request_id=rid,
                                        sent_at=time.time(),
                                    )
                                )
                            )
                        )
                        receipts.append(
                            dict(
                                execution="uncertain",
                                request_id=rid,
                                error="手臂或資料庫回報逾時；已要求取消，禁止自動重送，請查看主控台",
                            )
                        )
                        break
                if receipts[-1]["execution"] != "completed":
                    break
            finally:
                with self.condition:
                    self.pending.pop(rid, None)

        all_ok = len(receipts) == len(dispatch_items) and all(
            r["execution"] == "completed" for r in receipts
        )
        any_aborted = any(r.get("execution") == "aborted" for r in receipts)
        all_physical = all_ok and all(
            bool(r.get("physical_completion")) and not bool(r.get("simulated", True))
            for r in receipts
        )
        if all_ok:
            exec_summary = "completed" if all_physical else "simulated_completed"
        elif any_aborted:
            exec_summary = "aborted"
        else:
            exec_summary = "incomplete"

        out = dict(
            execution=exec_summary,
            receipts=receipts,
            remaining=len(dispatch_items) - len(receipts),
            physical_completion=all_physical,
        )
        if store_request is not None and receipts and receipts[-1].get("store_result"):
            out["store_result"] = receipts[-1]["store_result"]
        return out
