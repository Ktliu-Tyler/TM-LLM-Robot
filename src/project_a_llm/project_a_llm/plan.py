"""Plan the first object lookup for a Project A utterance using local Ollama."""

import argparse
import json
import os
import sys
from urllib.error import URLError
from urllib.request import Request, urlopen

from project_a_llm.workbench_layout import DEMO_OBJECTS, MODEL_WORKBENCH_CONTEXT


def plan(text, user_id, target_zone, model):
    """Propose a lookup from the utterance; the voice source does not select an item."""
    if not text.strip() or not user_id.strip():
        raise ValueError("text and user_id must be nonempty")
    if user_id == "UNKNOWN":
        return {"clarification": "請先確認使用者身分。"}
    example = DEMO_OBJECTS[0][1]
    payload = {
        "model": model, "stream": False, "think": False,
        "options": {"temperature": 0, "num_predict": 128},
        "format": {
            "type": "object",
            "additionalProperties": False,
            "properties": {"name": {"type": "string"}},
            "required": ["name"],
        },
        "messages": [
            {"role": "system", "content": (
                "擷取使用者想查詢或拿取的單件物品名稱或 ID。位置查詢也要擷取物品。"
                '只輸出 JSON，沒有明確物品時輸出 {"name":""}。'
                + MODEL_WORKBENCH_CONTEXT
            )},
            {"role": "user", "content": f"請幫我查{example}在哪裡"},
            {"role": "assistant", "content": json.dumps({"name": example}, ensure_ascii=False)},
            {"role": "user", "content": text},
        ],
    }
    request = Request("http://127.0.0.1:11434/api/chat",
                      data=json.dumps(payload).encode(),
                      headers={"Content-Type": "application/json"})
    with urlopen(request, timeout=120) as response:
        result = json.loads(json.load(response)["message"]["content"])
    name = result["name"]
    if not isinstance(name, str):
        raise ValueError("invalid object name")
    if not name.strip():
        return {"clarification": "請說明想查找或拿取哪個物品。"}
    return {"api": "query_object", "args": {"user_id": user_id, "name": name.strip()}}


def main():
    """Run one planning turn from the shell."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("text")
    parser.add_argument("--user-id", required=True)
    parser.add_argument("--target-zone", default="UNKNOWN")
    parser.add_argument("--model", default=os.getenv("PROJECT_A_MODEL", "qwen3:4b"))
    args = parser.parse_args()
    try:
        result = plan(args.text, args.user_id, args.target_zone, args.model)
    except (URLError, OSError, ValueError, KeyError, TypeError) as error:
        sys.exit(f"Local planning failed ({args.model}): {error}")
    print(json.dumps(result, ensure_ascii=False))
