"""Arm API v1 wire contract validation and message builders (zero external deps)."""
import copy
import math
import time
import uuid

SCHEMA_VERSION = "1.0"
PREFIX = "/project_a/arm/v1"
LEGACY_COMMAND_TOPIC = "/project_a/arm/command"

STORAGE_ZONES = ("A", "B")
STORAGE_SLOTS = tuple(f"{zone}{number}" for zone in STORAGE_ZONES for number in range(1, 5))
WORKTOP = "工作檯桌面"
DELIVERY_LOCATIONS = ("左交付區", "前交付區", "右交付區")
TEAM_LOCATIONS = (*STORAGE_SLOTS, WORKTOP, *DELIVERY_LOCATIONS)
VALID_LOCATIONS = (*STORAGE_ZONES, *TEAM_LOCATIONS)

DEFAULT_LOCATION_COORDS_M = {
    "A": [-0.22, 0.38, 0.04],
    "B": [0.22, 0.38, 0.04],
    "工作檯桌面": [0.0, -0.21, 0.04],
    "左交付區": [-0.55, -0.12, 0.04],
    "前交付區": [0.0, -0.51, 0.04],
    "右交付區": [0.55, -0.12, 0.04],
}
# Virtual coordinates for the standalone DryRun driver.
for _zone, _center in zip(STORAGE_ZONES, (-0.22, 0.22)):
    for _number in range(1, 5):
        _row, _column = divmod(_number - 1, 2)
        DEFAULT_LOCATION_COORDS_M[f"{_zone}{_number}"] = [
            _center + (-0.06, 0.06)[_column], (0.32, 0.44)[_row], 0.04
        ]
HOME_TCP_M = [0.0, 0.28, 0.42]
DEMO_OBJECTS = {
    "P01": "A",
    "E01": "A",
    "R01": "B",
    "CAL01": "B",
}
DEMO_SLOT_OBJECTS = {"P01": "A1", "E01": "A2", "R01": "B1", "CAL01": "B2"}

COMMANDS = ("pick", "place", "handover", "home")
CONTROLS = ("emergency_stop", "reset_stop", "cancel", "reset_fault")
REQUIRED_FIELDS = {
    "pick": ("object_id", "source_location"),
    "place": ("object_id", "target_location"),
    "handover": ("object_id", "source_location", "target_location"),
    "retrieve": ("object_id",),
    "home": (),
    "cancel": ("target_request_id",),
}
INJECTABLE_FAULTS = (
    "none",
    "object_not_found",
    "camera_timeout",
    "grasp_failed",
    "place_verification_failed",
    "singularity",
    "control_deviation",
)

LAN_HEADER = "X-Project-A-Arm"
LAN_TOKEN_HEADER = "X-Arm-Token"


class ProtocolError(ValueError):
    """Structured error mapped directly to ARM_API_V1 rejection codes."""

    def __init__(self, code, message):
        self.code = code
        super().__init__(message)


def require_finite(value, low, high, name):
    if (
        isinstance(value, bool)
        or not isinstance(value, (int, float))
        or not math.isfinite(value)
        or not low <= value <= high
    ):
        raise ProtocolError("INVALID_REQUEST", f"{name} must be {low}..{high}")
    return float(value)


def validate_message(data, control=False, *, allow_retrieve=False):
    """Validate an incoming ARM_API_V1 command or control dictionary."""
    if not isinstance(data, dict):
        raise ProtocolError("INVALID_REQUEST", "JSON object required")
    allowed = {"schema_version", "request_id", "command", "sent_at"}
    if control:
        allowed |= {"target_request_id"}
    else:
        allowed |= {"object_id", "source_location", "target_location", "timeout_sec", "user_id"}
    extra = set(data) - allowed
    if extra:
        raise ProtocolError("INVALID_REQUEST", "Unknown fields: " + ", ".join(sorted(extra)))
    if data.get("schema_version") != SCHEMA_VERSION:
        raise ProtocolError("UNSUPPORTED_VERSION", "schema_version must be 1.0")
    for key in ("request_id", "command"):
        val = data.get(key)
        if not isinstance(val, str) or not val.strip() or len(val) > 128:
            raise ProtocolError("INVALID_REQUEST", f"Invalid {key}")
    require_finite(data.get("sent_at"), 0, 1e12, "sent_at")
    valid_commands = CONTROLS if control else (*COMMANDS, "retrieve") if allow_retrieve else COMMANDS
    cmd = data["command"]
    if cmd not in valid_commands:
        raise ProtocolError("INVALID_COMMAND", f"Unsupported command: {cmd}")
    required = REQUIRED_FIELDS.get(cmd, ())
    for key in required:
        val = data.get(key)
        if not isinstance(val, str) or not val.strip() or len(val) > 128:
            raise ProtocolError("INVALID_REQUEST", f"Missing/invalid {key}")
    for key in ("object_id", "source_location", "target_location", "target_request_id"):
        if key in data and key not in required:
            raise ProtocolError("INVALID_REQUEST", f"Unexpected {key} for {cmd}")
    if not control:
        require_finite(data.get("timeout_sec", 60), 1, 300, "timeout_sec")
        user_id = data.get("user_id", "")
        if not isinstance(user_id, str) or len(user_id) > 64:
            raise ProtocolError("INVALID_REQUEST", "Invalid user_id")
    return copy.deepcopy(data)


def build_command(
    command,
    object_id=None,
    source_location=None,
    target_location=None,
    timeout_sec=60,
    user_id="",
    request_id=None,
    sent_at=None,
):
    """Construct a valid ARM_API_V1 action command payload."""
    payload = {
        "schema_version": SCHEMA_VERSION,
        "request_id": request_id or str(uuid.uuid4()),
        "command": command,
        "sent_at": time.time() if sent_at is None else float(sent_at),
        "timeout_sec": timeout_sec,
    }
    if user_id:
        payload["user_id"] = user_id
    if object_id is not None:
        payload["object_id"] = object_id
    if source_location is not None:
        payload["source_location"] = source_location
    if target_location is not None:
        payload["target_location"] = target_location
    return validate_message(payload, control=False)


def build_control(command, target_request_id=None, request_id=None, sent_at=None):
    """Construct a valid ARM_API_V1 control payload."""
    payload = {
        "schema_version": SCHEMA_VERSION,
        "request_id": request_id or str(uuid.uuid4()),
        "command": command,
        "sent_at": time.time() if sent_at is None else float(sent_at),
    }
    if target_request_id is not None:
        payload["target_request_id"] = target_request_id
    return validate_message(payload, control=True)
