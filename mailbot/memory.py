"""모아가 오래 기억할 것 (사번·소속·자주 쓰는 정보 등).

"…기억해", "알아둬", "잊지 마" 처럼 말하면 data/memory.json 에 남고,
그 뒤 모아가 AI 에게 묻는 모든 일(대답·메일 초안·양식 채우기 등)에 같이 보낸다.
"기억 목록" 으로 보고, "3번 잊어" / "기억 지워 3" 으로 지운다.
"""
import json
import os
import queue
import re
import threading
from datetime import datetime

from . import config

PATH = os.path.join(config.DATA_DIR, "memory.json")
REMEMBER = re.compile(r"[기ㄱ]억\s*(해|하|좀|해\s*줘|해\s*둬|해\s*놔|하라|하고|해라)|잊지\s*마|알아\s*(둬|두|놔)|외워")
LIST = re.compile(r"^\s*(기억\s*(목록|리스트|보여|한\s*거)|뭐\s*기억|무엇을\s*기억|기억하고\s*있는\s*거)")
FORGET = re.compile(r"(\d+)\s*번?\s*(잊어|지워|삭제)|(잊어|지워|삭제)\D*(\d+)\s*번?")
_LOCK = threading.RLock()
MORE = re.compile(r"작성|채워|채우|써\s*줘|만들|보내|찾아|알려|정리|요약|고쳐|수정|다시")


def load():
    try:
        with open(PATH, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return []


def _save(items):
    tmp = PATH + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(items, f, ensure_ascii=False, indent=1)
    os.replace(tmp, PATH)


MAX_ITEMS = 150


def _cap(items):
    """너무 많으면 '알아서 기억'한 오래된 것부터 지운다. 사용자가 직접 기억시킨 것은 맨 나중에."""
    while len(items) > MAX_ITEMS:
        auto = [n for n, i in enumerate(items) if i.get("auto")]
        items.pop(auto[0] if auto else 0)
    return items


def auto_on():
    return bool(config.load().get("auto_memory", True))


def add(text, auto=False):
    t = re.sub(r"\s+", " ", text or "").strip()
    if not t:
        return False
    with _LOCK:
        if auto and not auto_on():   # 저장 직전에도 확인 (생각하는 사이 설정을 껐을 수 있음)
            return False
        old = load()
        prev = next((i for i in old if i["text"] == t), None)
        if auto and prev is not None:
            return False
        if auto and len(old) >= MAX_ITEMS and not any(i.get("auto") for i in old):
            return False
        items = [i for i in old if i["text"] != t]
        items.append({"text": t, "added": datetime.now().strftime("%Y-%m-%d %H:%M"),
                      **({"auto": True} if auto else {})})
        _save(_cap(items))
    config.log("기억 추가(자동)" if auto else "기억 추가(직접)")
    return True


def text():
    """AI 에게 같이 보낼 글 (없으면 빈 글)."""
    items = load()
    if not items:
        return ""
    return ("\n\n[기억 — 사용자에 대해 알고 있는 것. 답·문서·메일을 쓸 때 맞으면 반영한다. 서로 다르면 나중 것이 맞다]\n"
            + "\n".join(f"- ({i['added'][:10]}) {i['text']}" for i in items))


ASK_TO = re.compile(r"기억\s*(해|좀)\s*(줘|줄래|주세요|줄\s*수|주라|둬|놔|두세요)|잊지\s*마|알아\s*(둬|두|놔)|외워")
ASKING = re.compile(r"[기ㄱ]억\s*(하지|하니|하나요?|하냐|하고\s*있|하시나|하세요\s*\?|해\s*\?|나니|나요|나\s*\?|안\s*나|못\s*해)")


def _asking(m):
    """'그 메일 기억하지?'처럼 묻는 말인지 (기억해 달라는 부탁이 아님)."""
    if ASK_TO.search(m):
        return False
    return m.rstrip().endswith(("?", "？")) or bool(ASKING.search(m))


def handle(message):
    """기억 관련 말이면 답(dict)을 돌려준다. 기억만 하고 다른 부탁도 있으면 None (이어서 처리)."""
    m = (message or "").strip()
    if not m:
        return None
    if LIST.search(m):
        items = load()
        if not items:
            return {"reply": "아직 기억해 둔 게 없어요. \"…기억해 줘\"라고 말해 주시면 앞으로 계속 기억할게요."}
        prof = ""
        try:
            from . import profile
            pt = profile.load().get("text")
            if pt:
                prof = "\n\n📋 메일에서 파악한 내 업무 (하루 한 번 새로 정리)\n" + pt
        except Exception:
            pass
        return {"reply": "🧠 기억하고 있는 것\n" + "\n".join(f"{n}. {i['text']}  ({i['added'][:10]}{', 대화에서 알아서' if i.get('auto') else ''})"
                                                         for n, i in enumerate(items, 1))
                + "\n\n지우려면 \"2번 잊어\"처럼 말해 주세요." + prof}
    f = FORGET.search(m)
    if f and ("기억" in m or "잊어" in m):
        n = int(f.group(1) or f.group(4))
        with _LOCK:
            items = load()
            gone = items.pop(n - 1) if 1 <= n <= len(items) else None
            if gone:
                _save(items)
        if gone:
            return {"reply": f"🗑 잊었어요: {gone['text']}"}
        return {"reply": f"{n}번은 없어요. \"기억 목록\"으로 번호를 확인해 주세요."}
    if REMEMBER.search(m) and not _asking(m):
        add(m)
        if MORE.search(re.sub(r"기억\S*", "", m)):
            return None   # 기억도 하고, 부탁한 일도 이어서 한다
        return {"reply": f"🧠 기억했어요! 앞으로 답하거나 문서·메일을 쓸 때 반영할게요.\n\n> {m}\n\n\"기억 목록\"으로 볼 수 있고, \"1번 잊어\"처럼 지울 수 있어요."}
    return None


# ───────────────────────── 알아서 기억하기 ─────────────────────────
# 대화가 끝날 때마다 뒤에서 조용히: 앞으로도 쓸모 있는 사실·선호·지시가 있으면 기억에 넣는다.

LEARN_SYS = """너는 개인 비서 '모아'의 기억 담당이다. 사용자와 모아가 나눈 대화 한 토막을 보고,
앞으로 다른 대화에서도 계속 쓸모 있는 '사용자에 대한 사실'만 뽑는다. JSON 하나만 출력한다.
{"add": ["..."], "update": [{"n": 번호, "text": "..."}]}

뽑을 것
- 신상: 이름, 직급, 회사·부서·소속, 사번, 근무지
- 하는 일: 담당 업무, 진행 중인 프로젝트·과제, 자주 다루는 제품·소재·공정
- 사람·회사: 거래처·고객·동료와의 관계 (예: "김충수 = 상무, 내 상사")
- 선호: 답 길이·형식·말투, 문서 쓰는 방식, 자주 쓰는 표현
- 지속 지시: "앞으로는 ~", "항상 ~", "~하지 마"
- 모아가 틀려서 사용자가 고쳐 준 것 (같은 실수를 안 하도록)

뽑지 않을 것
- 이번 한 번만의 부탁·질문, 메일·문서·첨부 내용 자체, 일반 상식
- 모아의 답에만 나오는 내용 (사용자가 직접 말한 것만 뽑는다. 질문 속에 사실이 드러나도 짐작이면 뽑지 않는다)
- 비밀번호·계좌번호·주민번호 같은 민감 정보
- 이미 [기존 기억] 에 같은 뜻으로 있는 것 (바뀐 내용이면 update 로 그 번호를 고친다)

각 항목은 짧은 한 문장 (예: "직급은 과장", "보고서는 표로 정리해 주는 걸 좋아함").
뽑을 게 없으면 {"add": [], "update": []}. 대부분의 대화는 뽑을 게 없다."""

_Q = queue.Queue()
_worker = None
SKIP = re.compile(r"^\s*(ㅇㅇ|응|네|넵|ㄱㄱ|고마워|감사|ㅋ+|ㅎ+|안녕)\W*$")


def learn_async(question, reply):
    """대화 한 번 끝날 때 부른다 (바로 돌아옴)."""
    global _worker
    from . import config as _c
    if not _c.load().get("auto_memory", True):
        return
    q = (question or "").strip()
    if len(q) < 6 or SKIP.match(q) or LIST.search(q) or REMEMBER.search(q) or (FORGET.search(q) and "기억" in q):
        return
    _Q.put((q, (reply or "")[:1500]))
    with _LOCK:
        if _worker is None or not _worker.is_alive():
            _worker = threading.Thread(target=_work, daemon=True)
            _worker.start()


def _work():
    while True:
        q, r = _Q.get()
        try:
            learn(q, r)
        except Exception as e:
            config.log(f"알아서 기억 실패: {e}")


def learn(question, reply):
    from . import ai
    cfg = config.load()
    if not cfg.get("auto_memory", True):   # 줄 서 있는 사이 설정을 껐으면 AI 도 부르지 않는다
        return []
    snapshot = load()   # AI 에게 보여 준 번호 그대로 (생각하는 사이 지워지거나 늘어도 원래 항목을 찾는다)
    old = "\n".join(f"{n}. {i['text']}" for n, i in enumerate(snapshot, 1)) or "(없음)"
    prompt = (f"[기존 기억]\n{old}\n\n[모아의 답 앞부분 — 무슨 대화였는지 참고만, 여기서는 뽑지 않는다]\n{reply[:400]}\n\n"
              f"[사용자가 한 말 — 여기서만 뽑는다]\n{question[:3000]}")
    out = ai.parse_json(ai.call(LEARN_SYS, prompt, timeout=120, model=cfg.get("memory_model") or "sonnet",
                                effort="low", with_memory=False))
    if not isinstance(out, dict):
        return []
    changed = []
    with _LOCK:
        if not auto_on():
            return []
        items = load()
        for u in out.get("update") or []:
            try:
                n = int(u.get("n"))
                t = re.sub(r"\s+", " ", u.get("text") or "").strip()
                if not (1 <= n <= len(snapshot) and t):
                    continue
                was = snapshot[n - 1]["text"]
                if any(i["text"] == t for i in items):
                    continue
                k = next((j for j, i in enumerate(items) if i["text"] == was), None)
                if k is None:   # 그사이 사용자가 지운 항목은 되살리지 않는다
                    continue
                items[k] = {**items[k], "text": t, "added": datetime.now().strftime("%Y-%m-%d %H:%M")}
                changed.append(t)
            except Exception:
                pass
        if changed:
            _save(items)
        for t in out.get("add") or []:
            if isinstance(t, str) and t.strip() and add(t, auto=True):
                changed.append(t)
    return changed
