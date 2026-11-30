"""Canonical workbench locations shared by inventory, ROS and the simulator."""
import re
from unicodedata import normalize


STORAGE_ZONES = ("A", "B", "C")
LEGACY_STORAGE_LOCATIONS = {f"{zone}{slot}": zone for zone in STORAGE_ZONES for slot in (1, 2)}
WORKTOP = "工作檯桌面"
DELIVERY_GROUP = "交付區"
DELIVERY_LOCATIONS = tuple(f"{side}交付區" for side in "左前右")
TEMPORARY_LOCATIONS = (WORKTOP, *DELIVERY_LOCATIONS)
LOCATION_ROWS = tuple(
    (location, location, None) for location in (*STORAGE_ZONES, *TEMPORARY_LOCATIONS)
)
DEMO_USERS = (("U_A", "小安", "A"), ("U_B", "小林", "B"), ("U_C", "小陳", "C"))
DEMO_OBJECTS = (
    ("P01", "筆", "U_A", "A"), ("E01", "橡皮擦", "U_A", "A"),
    ("R01", "尺", "U_B", "B"), ("CAL01", "計算機", "U_C", "C"),
)

DELIVERY_PATTERN = r"[左前右](?:側|邊|方)?(?:的)?交付區|交付區?[（(]?[左前右][）)]?"
DELIVERY_MENTION = re.compile(DELIVERY_PATTERN + r"|交付區")
DELIVERY_DESTINATION = re.compile(rf"(?:到|送去|拿去|放在|放去|至)({DELIVERY_MENTION.pattern})")
STORAGE_PATTERN = r"(?:工具箱|工具盒)?[ABCＡＢＣ](?:\s*(?:區|工具箱|工具盒))?(?![A-ZＡ-Ｚ0-9０-９])"
LOCATION_PATTERN = rf"{DELIVERY_PATTERN}|交付區|{STORAGE_PATTERN}|工作[檯台](?:桌面|上)?|桌面上?|桌上"


def lookup_scope(value):
    """Normalize a spoken location or query group."""
    key = re.sub(r"\s+", "", normalize("NFKC", value)).upper()
    if key in ("桌上", "桌面", "桌面上", "工作台", "工作檯", "工作台上",
               "工作檯上", "工作台桌面", WORKTOP):
        return WORKTOP
    if re.fullmatch(DELIVERY_PATTERN, key):
        return next(side for side in "左前右" if side in key) + DELIVERY_GROUP
    match = re.fullmatch(r"(?:工具箱|工具盒)?([ABC])(?:區|工具箱|工具盒)?", key)
    return match[1] if match else key


def delivery_mentions(text):
    """Return canonical delivery locations mentioned in the utterance."""
    return {lookup_scope(match[0]) for match in DELIVERY_MENTION.finditer(re.sub(r"\s+", "", text))}


def require_delivery_direction(target, text):
    """Reject generic, missing or conflicting delivery directions."""
    destinations = {lookup_scope(match[1]) for match in
                    DELIVERY_DESTINATION.finditer(re.sub(r"\s+", "", text))}
    if (target == DELIVERY_GROUP or destinations and destinations != {target} or
            target in DELIVERY_LOCATIONS and not destinations and delivery_mentions(text) != {target}):
        raise ValueError("請明確指定左交付區、前交付區或右交付區。")
