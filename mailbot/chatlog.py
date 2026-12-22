"""모아와 나눈 대화 기록 (위젯·메일 창). data/chats.json 에 대화 묶음별로 저장."""
import json
import os
import re
import threading
import time
from datetime import datetime

from . import config

PATH = os.path.join(config.DATA_DIR, "chats.json")
KEEP = 300          # 대화 묶음 최대 개수
_lock = threading.Lock()


def _load():
    try:
        with open(PATH, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return []


def _save(data):
    tmp = PATH + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data[-KEEP:], f, ensure_ascii=False)
    os.replace(tmp, PATH)


def _ok_id(cid):
    return bool(re.fullmatch(r"[0-9a-z]{6,20}", cid or ""))


def add(cid, source, question, reply, files=None):
    """한 번 묻고 답한 것을 그 대화 묶음에 붙인다."""
    if not _ok_id(cid) or not (question or reply):
        return
    now = datetime.now().strftime("%Y-%m-%d %H:%M")
    with _lock:
        data = _load()
        conv = next((c for c in data if c["id"] == cid), None)
        if conv is None:
            title = re.sub(r"\s+", " ", question or "")[:60] or "대화"
            if files:
                title = "📎 " + title
            conv = {"id": cid, "source": source, "title": title, "created": now, "msgs": []}
            data.append(conv)
        else:   # 가장 최근 대화가 목록 맨 뒤로
            data.remove(conv)
            data.append(conv)
        conv["updated"] = now
        if question:
            conv["msgs"].append({"role": "user", "text": question[:8000], "t": now, **({"files": files} if files else {})})
        if reply:
            conv["msgs"].append({"role": "bot", "text": reply[:20000], "t": now})
        conv["msgs"] = conv["msgs"][-200:]
        _save(data)


def list_(q="", limit=80):
    q = (q or "").strip().lower()
    out = []
    for c in reversed(_load()):
        if q and q not in c.get("title", "").lower() and not any(q in m.get("text", "").lower() for m in c["msgs"]):
            continue
        last = next((m["text"] for m in reversed(c["msgs"]) if m["role"] == "bot"), "")
        out.append({"id": c["id"], "title": c.get("title", ""), "source": c.get("source", ""), "updated": c.get("updated", ""),
                    "n": sum(1 for m in c["msgs"] if m["role"] == "user"), "last": re.sub(r"\s+", " ", last)[:80]})
        if len(out) >= limit:
            break
    return out


def get(cid):
    return next((c for c in _load() if c["id"] == cid), None)


def delete(cid):
    with _lock:
        data = [c for c in _load() if c["id"] != cid]
        _save(data)
    return True


def new_id():
    return format(int(time.time() * 1000), "x")
