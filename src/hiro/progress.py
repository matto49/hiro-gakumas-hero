"""进行中的任务状态，与诊断日志、已完成的步骤分开。"""

import json
import os
import time

PREFIX = "HIRO_PROGRESS "


def report(text: str = "", *, page: str = "") -> None:
    if os.environ.get("HIRO_JOB_ID"):
        print(PREFIX + json.dumps({"text": text, "page": page, "at": time.time()}, ensure_ascii=False), flush=True)


def parse(line: str) -> tuple[str, str, float] | None:
    if not line.startswith(PREFIX):
        return None
    try:
        data = json.loads(line[len(PREFIX) :])
    except ValueError:
        return None
    if not isinstance(data, dict):
        return None
    text, page, at = data.get("text"), data.get("page"), data.get("at")
    if isinstance(text, str) and isinstance(page, str) and (text or page) and isinstance(at, (int, float)) and at > 0:
        return text, page, at
    return None
