"""Validated, short-lived speaker observations; independent of ASR and ROS."""
import math
import time


TOPIC = "/project_a/speaker/identity"


def validate_identity(data):
    if not isinstance(data, dict):
        raise ValueError("speaker identity must be an object")
    for key, limit in (("user_id", 64), ("location", 128)):
        if not isinstance(data.get(key), str) or len(data[key]) > limit:
            raise ValueError("invalid " + key)
    for key, low, high in (("timestamp", 0, float("inf")),
                           ("azimuth_deg", -180, 180)):
        value = data.get(key)
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or not low <= value <= high:
            raise ValueError("invalid " + key)
    if data.get("source") != "mock":
        raise ValueError("only mock identity is supported in this prototype")
    return {key: data[key] for key in ("user_id", "location", "timestamp", "azimuth_deg", "source")}


class IdentityCache:
    def __init__(self, max_age=3.0):
        self.max_age = max_age
        self.latest = None

    def update(self, data):
        observation = validate_identity(data)
        if self.latest is None or observation["timestamp"] >= self.latest["timestamp"]:
            self.latest = observation

    def snapshot(self, now=None):
        now = time.time() if now is None else now
        if self.latest is None or not 0 <= now - self.latest["timestamp"] <= self.max_age:
            return {"user_id": "", "status": "unavailable"}
        value = dict(self.latest)
        value["user_id"] = value["user_id"].strip()
        if value["user_id"] == "UNKNOWN":
            value["user_id"] = ""
        value["status"] = "recognized" if value["user_id"] else "unknown"
        return value
