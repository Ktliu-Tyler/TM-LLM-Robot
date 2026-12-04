"""Robot-side inventory mirror and request authorization for the standalone LAN test."""

import copy
import json
import threading
import time
from collections import OrderedDict

from project_a_arm_node.protocol import STORAGE_SLOTS, TEAM_LOCATIONS, WORKTOP

TOPIC = "/project_a/workbench/state"
PATH = "/api/arm/v1/inventory"
OBJECT_FIELDS = ("object_id", "name", "owner", "location", "home_location")


class WorkbenchLink:
    def __init__(self, publish, allow_motion=False):
        self.publish = publish
        self.allow_motion = allow_motion
        self.lock = threading.RLock()
        self.snapshot = None
        self.pending = None
        self.seen = OrderedDict()

    def replace(self, body, arm_state):
        objects = body.get("objects")
        if not isinstance(objects, list) or not 1 <= len(objects) <= 200:
            raise ValueError("Publish 1–200 objects")
        clean = {}
        for row in objects:
            if not isinstance(row, dict) or set(row) != set(OBJECT_FIELDS):
                raise ValueError("Invalid object fields")
            for field in OBJECT_FIELDS[:4]:
                value = row[field]
                if not isinstance(value, str) or not value.strip() or len(value) > 128:
                    raise ValueError(f"Invalid object {field}")
            if (row["location"] not in (*TEAM_LOCATIONS, "GRIPPER", "UNKNOWN")
                    or (row["home_location"] is not None and row["home_location"] not in STORAGE_SLOTS)):
                raise ValueError("Use exact A1–A4 or B1–B4 storage slots for location and home_location")
            if row["object_id"] in clean:
                raise ValueError("Duplicate object_id")
            clean[row["object_id"]] = dict(row)
        for field in ("location", "home_location"):
            slots = [row[field] for row in clean.values() if row[field] in STORAGE_SLOTS]
            if len(slots) != len(set(slots)):
                raise ValueError(f"More than one object uses the same {field} slot")
        with self.lock:
            if self.pending or (arm_state and arm_state.get("active_request_id")):
                raise ValueError("Wait for the current task before replacing inventory")
            self.snapshot = {"objects": list(clean.values()), "received_at": time.time()}
            self.publish(self.snapshot)
            return copy.deepcopy(self.snapshot)

    def query(self, object_id):
        with self.lock:
            return [
                dict(row) for row in (self.snapshot or {}).get("objects", [])
                if not object_id or row["object_id"] == object_id
            ]

    def reserve(self, request, status):
        """Bind the HTTP request to this executor and the exact plan it may authorize."""
        with self.lock:
            rid = request["request_id"]
            if rid in self.seen:
                raise ValueError("Request ID already dispatched in this session")
            if self.pending:
                raise ValueError("Wait for the current task to finish")
            if status.get("state") != "IDLE" or not status.get("boot_id"):
                raise ValueError("Arm must report IDLE")
            if status.get("simulated") is not True and not self.allow_motion:
                raise ValueError("Physical authorization is disabled")
            plan = dict(request)
            command = plan["command"]
            if command != "home":
                rows = self.query(plan["object_id"])
                if len(rows) != 1:
                    raise ValueError("Publish the selected object's inventory first")
                row = rows[0]
                if plan.get("user_id") != row["owner"]:
                    raise ValueError("Selected user does not own this object")
                if command == "retrieve":
                    home = row["home_location"]
                    if row["location"] != WORKTOP or not home or home == WORKTOP:
                        raise ValueError("Retrieve requires an item at the worktop and an assigned home")
                    plan.update(command="handover", source_location=WORKTOP, target_location=home)
                expected_source = "GRIPPER" if command == "place" else plan["source_location"]
                if row["location"] != expected_source:
                    raise ValueError(f"Inventory location is {row['location']}, expected {expected_source}")
                if any(plan.get(field) not in TEAM_LOCATIONS
                       for field in ("source_location", "target_location") if field in plan):
                    raise ValueError("Unknown workbench location")
            self.pending = {
                "plan": plan, "boot_id": status["boot_id"],
                "expires": time.monotonic() + request.get("timeout_sec", 60) + 10,
                "accepted": False,
            }
            self.seen[rid] = None
            if len(self.seen) > 1024:
                self.seen.popitem(last=False)

    def authorize(self, boot_id, request):
        with self.lock:
            task = self.pending
            if (not self.allow_motion or not task or task["boot_id"] != boot_id
                    or task["plan"] != request or time.monotonic() >= task["expires"]):
                return False, "No matching authorized LAN test request"
            if not task["accepted"]:
                return False, "PENDING"
            return True, ""

    def observe_state(self, state):
        with self.lock:
            task = self.pending
            if task and (task["boot_id"] != state.get("boot_id")
                         or time.monotonic() >= task["expires"]):
                self._finish("UNKNOWN" if task["accepted"] else None)

    def observe_event(self, event):
        with self.lock:
            task = self.pending
            if (not task or task["boot_id"] != event.get("boot_id")
                    or task["plan"]["request_id"] != event.get("request_id")):
                return
            if event.get("event") == "accepted":
                task["accepted"] = event.get("request") == task["plan"]
            if event.get("terminal"):
                verified = event.get("simulated") is True or event.get("physical_completion") is True
                if task["accepted"] and verified and event.get("outcome") == "SUCCEEDED":
                    plan = task["plan"]
                    expected = "GRIPPER" if plan["command"] == "pick" else plan.get("target_location")
                    location = event.get("object_location")
                    self._finish(location if location is not None and location == expected else "UNKNOWN")
                else:
                    self._finish("UNKNOWN" if task["accepted"] else None)

    def _finish(self, location):
        obj = self.pending["plan"].get("object_id")
        self.pending = None
        if obj and location is not None:
            for row in self.snapshot["objects"]:
                if row["object_id"] == obj:
                    row["location"] = location if location in (*TEAM_LOCATIONS, "GRIPPER") else "UNKNOWN"
                    break
            self.publish(self.snapshot)

    def inventory_service(self, req, res):
        if req.action != "objects":
            res.error = "Only exact object inventory queries are supported"
        else:
            res.result_json = json.dumps({"objects": self.query(req.item)}, ensure_ascii=False)
            res.ok = True
        return res

    def authorization_service(self, req, res):
        try:
            res.ok, res.error = self.authorize(req.boot_id, json.loads(req.request_json))
        except (ValueError, TypeError):
            res.error = "Invalid request JSON"
        return res
