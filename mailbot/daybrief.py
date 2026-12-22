"""오늘의 회의 준비. 색인된 제목과 첨부 이름만 대조하고 일정을 수정하지 않는다."""
from collections import Counter
from contextlib import closing
from datetime import datetime, timedelta
import re
import threading

from . import chat, index

COMMON = set("모아 회의 일정 초대 미팅 안내 관련 정기 주간 월간 협의 검토 요청 참석 변경 취소 공유 진행 자료 업무 기술 개발 논의 보고 프로젝트 미팅건 meeting weekly update project team teams zoom online call invite".split())
_lock = threading.Lock()
_seen = {}


def terms(s):
    return {t for t in re.findall(r"[가-힣a-z0-9]+", (s or "").casefold())
            if len(t) >= 2 and not t.isdigit() and t not in COMMON and
            not re.fullmatch(r"\d+(?:월|일|차|시|년|분|주)", t)}


def matches(title, pool):
    words = terms(title)
    if not words:
        return []
    ranked = []
    for row, tokens in pool:
        same = words & tokens
        if not same:
            continue
        ranked.append((len(same), row["received"], {**row, "why": sorted(same)}))
    ranked.sort(key=lambda x: (x[0], x[1]), reverse=True)
    return [r for _, _, r in ranked[:3]]


def changes(events, today, cache, stamp=""):
    """같은 날 앞서 본 일정과 비교해 바뀐 칸을 표시하고, 사라진 일정(취소·다른 날로 이동 의심)을 돌려준다.
    동일 반복 일정이 하루에 여러 번 잡히면 변경을 추정하지 않는다."""
    counts = Counter(e.get("_key") for e in events)
    cache_keys = list(cache)
    for key in cache_keys:
        if key[0] != today:
            del cache[key]
    for e in events:
        uid = e.pop("_key", "")
        if not uid or counts[uid] != 1:
            continue
        key = (today, uid)
        current = (e["start"], e["end"], e["where"], e["title"])
        old, flags = cache.get(key, (current, []))
        if old != current:
            flags = [name for i, name in enumerate(("시작", "종료", "장소", "제목")) if old[i] != current[i]]
        cache[key] = current, flags
        e["changed"] = flags
    # (Claude) 오늘 앞서 봤던 일정이 아직 끝날 시각 전인데 목록에서 빠졌으면 취소·이동 의심으로 알린다.
    present = {(today, u) for u, n in counts.items() if u and n == 1}
    return [{"start": old[0], "end": old[1], "where": old[2], "title": old[3]}
            for key, (old, _) in sorted(cache.items(), key=lambda kv: kv[1][0][0])
            if key[0] == today and key not in present and old[1] > stamp]


def build(now=None):
    now = now or datetime.now()
    today = now.date().isoformat()
    stamp = now.strftime("%Y-%m-%d %H:%M")
    events = chat.upcoming_events(hours=24, limit=200, for_brief=True)
    if events is None:
        return {"events": [], "removed": [], "errorCalendar": True}
    events = [e for e in events if e["start"][:10] <= today and e["end"] > stamp]
    events.sort(key=lambda e: (e["allday"], e["start"]))
    with _lock:
        removed = changes(events, today, _seen, stamp)
    if events:
        with closing(index.db()) as con:
            rows = con.execute("""SELECT id,subject,received,attach_names FROM mails
                WHERE received>=? AND folder_kind IN ('sent','inbox')
                ORDER BY received DESC LIMIT 1000""", ((now-timedelta(days=60)).date().isoformat(),))
            pool = [(dict(r), terms(r["subject"]) | terms(r["attach_names"])) for r in rows]
        for e in events:
            e["related"] = matches(e["title"], pool)
    return {"events": events, "removed": removed, "errorCalendar": False}
