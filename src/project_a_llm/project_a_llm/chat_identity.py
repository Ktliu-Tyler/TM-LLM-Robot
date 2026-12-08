"""Explicit self-identification for unassigned manual/demo sessions."""
import re
from unicodedata import normalize

from project_a_llm.workbench_layout import DEMO_USERS


DEFAULT_ASSISTANT_NAME = "Jarvis"


def _identity_pattern(identity: str) -> str:
    # Allow optional whitespace before trailing ASCII letter/digit (e.g. "員工A" or "員工 A").
    escaped = re.escape(identity)
    return re.sub(r"([A-Za-z0-9]+)$", r"\\s*\1", escaped)


DEMO_IDENTITIES = "|".join(
    _identity_pattern(identity)
    for user_id, name, _ in DEMO_USERS
    for identity in (user_id, name)
)
USER_NAME_AS_SELF = re.compile(
    rf'(?<![「『“"])(我是|我叫|我的名字是)\s*(?:{DEMO_IDENTITIES})(?=$|[\s，。！？,.!?；;])',
    flags=re.IGNORECASE,
)
NAME_QUESTION = re.compile(
    r"(?:(?:請問|我想知道)[，,\s]*)?(?:你是誰|你叫(?:什麼|甚麼)(?:名字)?|"
    r"你的名字(?:是)?(?:什麼|甚麼))[呢嗎呀啊]?"
)


def _norm_key(value: str) -> str:
    return re.sub(r"\s+", "", normalize("NFKC", value or "")).upper()


def assistant_introduction(name):
    return f"我是 {name}，你的智慧工作台助理。"


def asks_assistant_name(text):
    return bool(NAME_QUESTION.fullmatch(text.strip().rstrip("？?。！!").rstrip()))


def correct_self_introduction(text, assistant_name):
    """Keep displayed assistant self-identification distinct from user accounts."""
    return USER_NAME_AS_SELF.sub(lambda match: f"{match[1]} {assistant_name}", text)


def declaration(text):
    if re.match(r"^\s*(?:如果|假如|假設|要是|萬一)", text):
        return None
    match = re.fullmatch(r'\s*(?:我是|我叫|我的名字是|我的使用者\s*ID\s*是)\s*([^，,。！？!?\n]{1,64})[。！!]?\s*', text)
    return match.group(1).strip() if match else None


def split_declaration_and_task(text):
    """Parse either a standalone identity declaration or '我是員工A，幫我拿筆'."""
    if re.match(r"^\s*(?:如果|假如|假設|要是|萬一)", text):
        return None, ""
    pure = declaration(text)
    if pure is not None:
        return pure, ""
    match = re.fullmatch(
        r"\s*(?:我是|我叫|我的名字是|我的使用者\s*ID\s*是)\s*([^，,；;。！？!?\n]{1,32})[，,；;\s]+(.+?)\s*",
        text,
    )
    if match:
        return match.group(1).strip(), match.group(2).strip()
    return None, ""


def resolve(name, users):
    key = _norm_key(name)
    if not key:
        return None
    matches = [u for u in users if key in (_norm_key(u['user_id']), _norm_key(u['name']))]
    return matches[0]['user_id'] if len(matches) == 1 else None
