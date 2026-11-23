"""Explicit self-identification for unassigned manual/demo sessions."""
import re


def declaration(text):
    match = re.fullmatch(r'\s*(?:我是|我叫|我的名字是|我的使用者\s*ID\s*是)\s*([^，。！？!?\n]{1,64})[。！!]?\s*', text)
    return match.group(1).strip() if match else None


def resolve(name, users):
    matches = [u for u in users if name in (u['user_id'], u['name'])]
    return matches[0]['user_id'] if len(matches) == 1 else None
