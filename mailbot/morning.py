"""아침 브리핑.

매일(평일) 오전 7시에 시작 → 뉴스 브리핑 메일(보통 7:17~7:23 도착)을 기다렸다가
오늘 일정 + 밤사이 메일 + 답장 안 한 중요 메일 + 뉴스 브리핑 요약을 한 장으로 만든다.
"""
import datetime
import html
import json
import os
import re
import time

from . import ai, assistant, config, index, outlook

NEWS_DIR = os.path.join(config.DATA_DIR, "news")

SCHEMA = """CREATE TABLE IF NOT EXISTS briefs(
  day TEXT PRIMARY KEY, created TEXT, content TEXT, news TEXT, status TEXT
)"""


def _db():
    con = index.db()
    con.execute(SCHEMA)
    return con


def _today():
    return datetime.date.today().strftime("%Y-%m-%d")


# ───────────────────────── 뉴스 브리핑 메일 ─────────────────────────

def news_mails(day=None):
    """그날 온 뉴스 브리핑 메일 (제목에 '브리핑'이 있고, 내가 나에게 보낸 메일)."""
    cfg = config.load()
    day = day or _today()
    con = _db()
    mine = [a for a in (index.meta_get(con, "my_addresses") or "").split(";") if a]
    words = cfg.get("news_keywords") or ["브리핑"]
    rows = [dict(r) for r in con.execute(
        "SELECT id, entry_id, store_id, subject, sender_name, sender_email, received, body, attach_names FROM mails "
        "WHERE folder_kind='inbox' AND received >= ? AND received < ? ORDER BY received",
        (day + " 00:00:00", day + " 23:59:59"))]
    con.close()
    out = []
    for r in rows:
        subj = r["subject"] or ""
        if not any(w in subj or w in (r["sender_name"] or "") for w in words):
            continue
        if mine and (r["sender_email"] or "").lower() not in mine and not cfg.get("news_any_sender"):
            continue
        out.append(r)
    return out


def html_to_text(h):
    h = re.sub(r"<(style|script)[^>]*>.*?</\1>", "", h, flags=re.S | re.I)
    h = re.sub(r"<br\s*/?>|</(p|div|li|tr|h\d)>", "\n", h, flags=re.I)
    t = html.unescape(re.sub(r"<[^>]+>", " ", h))
    t = re.sub(r"[ \t ]+", " ", t)
    return re.sub(r"\n\s*\n+", "\n", t).strip()


def save_news_files(mail):
    """뉴스 메일의 HTML 첨부를 data/news/날짜/ 에 저장하고 [(파일 경로, 본문 텍스트)]."""
    day = (mail["received"] or _today())[:10]
    folder = os.path.join(NEWS_DIR, day)
    os.makedirs(folder, exist_ok=True)
    out = []
    try:
        app, ns = outlook.connect()
        item = ns.GetItemFromID(mail["entry_id"], mail["store_id"])
        for a in item.Attachments:
            name = a.FileName or ""
            if not name.lower().endswith((".html", ".htm")):
                continue
            name = re.sub(r'[\\/:*?"<>|\x00-\x1f]', "_", name).strip(" .")   # 이름에 든 경로 기호로 폴더 밖에 저장되지 않게
            path = os.path.join(folder, f"{mail['id']}_{name}")
            if not os.path.exists(path):
                a.SaveAsFile(path)
            with open(path, encoding="utf-8", errors="replace") as f:
                text = html_to_text(f.read())
            # 뉴스 브리핑 메일은 '아래는 상세 기사' 앞까지가 요약
            cut = text.find("아래는 상세 기사")
            if cut > 0:
                text = text[:cut]
            out.append((path, text[:7000]))
    except Exception as e:
        config.log(f"뉴스 첨부 저장 실패 ({mail['subject'][:30]}): {e}")
    return out


def news_list(day=None):
    """화면용: 그날 뉴스 브리핑 메일과 첨부 파일."""
    out = []
    for m in news_mails(day):
        files = save_news_files(m)
        out.append({"id": m["id"], "subject": m["subject"], "received": m["received"],
                    "summary": re.sub(r"\s+", " ", (m["body"] or ""))[:300],
                    "files": [{"name": os.path.basename(p).split("_", 1)[-1], "path": p} for p, _ in files]})
    return out


# ───────────────────────── 재료 모으기 ─────────────────────────

PREFIX = re.compile(r"^\s*((re|fw|fwd|회신|전달|답장)\s*[:：]\s*)+", re.I)


def _norm(subject):
    return re.sub(r"\s+", "", PREFIX.sub("", subject or "")).lower()


def gather():
    now = datetime.datetime.now()
    today = now.date()
    # 밤사이: 전 근무일 18시 이후 (월요일이면 금요일 18시부터)
    back = 3 if today.weekday() == 0 else 1
    since = datetime.datetime.combine(today - datetime.timedelta(days=back), datetime.time(18, 0))
    con = _db()
    news_ids = {m["id"] for m in news_mails()}
    overnight = [dict(r) for r in con.execute(
        "SELECT * FROM mails WHERE folder_kind='inbox' AND received >= ? ORDER BY received", (since.strftime("%Y-%m-%d %H:%M:%S"),))]
    overnight = [m for m in overnight if m["id"] not in news_ids]
    con.close()
    from . import followup
    unreplied = followup.pending()
    from . import chat
    events = chat.upcoming_events(hours=24)
    events = [e for e in events if e["start"][:10] == today.strftime("%Y-%m-%d")]
    return {"overnight": overnight, "unreplied": unreplied[:8], "events": events, "since": since}


MORNING_SYS = """너는 회사원의 AI 비서 '모아'다. 출근길에 읽을 아침 브리핑을 쓴다.
한국어 해요체, 짧고 읽기 쉽게. 마크다운으로 아래 형식을 지킨다. 해당 내용이 없으면 그 칸은 한 줄로 "없어요"라고만 쓴다.

## ☀️ 오늘 한 줄
오늘 가장 신경 쓸 것 1~2문장.

## 📅 오늘 일정
- 09:00 일정 이름 · 장소

## 📮 밤사이 온 메일
- 중요한 것부터 최대 6개: **보낸사람** — 무슨 내용인지, 내가 할 일이 있으면 무엇인지 [#번호]
- 마지막 줄: 그 외 N통 (공지·참조·광고 등)

## ⏳ 아직 답장 안 한 메일
- 최대 5개: **보낸사람** — 요청 내용 · N일째 [#번호]

## 📰 오늘의 뉴스 브리핑
브리핑 자료마다 ### 소제목(예: ### 업계 소식, ### 지원사업)을 달고,
'이번 주 한 줄'이나 핵심을 1~2문장, 이어서 '먼저 볼 것' 2~3개를 한 줄씩. 마감이 있으면 마감일을 꼭 적는다.

규칙
- 주어진 자료에 없는 사실은 쓰지 않는다. 숫자·날짜·이름은 자료 그대로.
- 메일 근거는 [#번호] 로 붙인다 (주어진 id 만).
- 전체 길이는 휴대폰 한 화면 반 정도로."""


def pick(mails, limit=40):
    """밤사이 메일이 많을 때 AI 에게 보일 것: 긴급·중요·나에게 직접 온 것부터, 같으면 새것부터 고르고 시간순으로 돌려준다.
    (예전에는 오래된 40통만 보여서, 메일이 많은 날은 가장 새 메일이 브리핑에서 빠졌다.)"""
    if len(mails) <= limit:
        return list(mails)
    newest = sorted(mails, key=lambda m: m.get("received") or "", reverse=True)
    chosen = sorted(newest, key=lambda m: ({1: 0, 2: 1}.get(m.get("priority"), 2), 0 if m.get("to_me") else 1))[:limit]
    return sorted(chosen, key=lambda m: m.get("received") or "")


def build_prompt(g, news):
    now = datetime.datetime.now()
    parts = [f"지금: {ai.today_str()} {now:%H:%M}", f"밤사이 기준: {g['since']:%m/%d %H:%M} 이후"]
    parts.append("\n[오늘 일정]\n" + ("\n".join(f"- {'종일' if e['allday'] else e['start'][11:16]} {e['title']}" + (f" · {e['where']}" if e['where'] else "") for e in g["events"]) or "(없음)"))
    lines = []
    for m in pick(g["overnight"]):
        body = ai.strip_quoted(m["body"])[:500].replace("\n", " ")
        pr = {1: "긴급", 2: "중요", 3: "참고"}.get(m["priority"], "미판단")
        lines.append(f"[#{m['id']}] {m['received'][5:16]} | {pr} | {m['sender_name']} | {'직접' if m['to_me'] else '참조'} | {m['subject']}\n  {body}")
    parts.append(f"\n[밤사이 온 메일 {len(g['overnight'])}통]\n" + ("\n".join(lines) or "(없음)"))
    lines = [f"[#{m['id']}] {m['received'][5:10]} ({m['days']}일째) | {m['sender_name']} | {m['subject']} | {m['reason']}" for m in g["unreplied"]]
    parts.append("\n[이틀 넘게 답장 안 한 중요 메일]\n" + ("\n".join(lines) or "(없음)"))
    nb = []
    for n in news:
        nb.append(f"--- {n['subject']} ({n['received'][11:16]} 도착)\n{n['text']}")
    parts.append("\n[뉴스 브리핑 자료]\n" + ("\n\n".join(nb) or "(오늘 아직 안 옴)"))
    return "\n".join(parts)


# ───────────────────────── 만들기 ─────────────────────────

def _claim(day):
    """같은 날 두 군데서 동시에 만들지 않도록 (위젯 + 작업 스케줄러)."""
    con = _db()
    k = f"morning_lock_{day}"
    old = index.meta_get(con, k)
    if old and time.time() - float(old) < 20 * 60:
        con.close()
        return False
    index.meta_set(con, k, time.time())
    con.close()
    return True


def get(day=None):
    day = day or _today()
    con = _db()
    r = con.execute("SELECT * FROM briefs WHERE day=?", (day,)).fetchone()
    con.close()
    return dict(r) if r else None


RETRIES = 3      # AI 가 브리핑을 못 썼을 때 그날 해 보는 횟수 (처음 것 포함)


def should_run(now=None):
    cfg = config.load()
    now = now or datetime.datetime.now()
    if not cfg.get("morning_enabled", True):
        return False
    if cfg.get("morning_weekdays_only", True) and now.weekday() >= 5:
        return False
    hh, mm = map(int, cfg.get("morning_time", "07:00").split(":"))
    if now < now.replace(hour=hh, minute=mm, second=0):
        return False
    b = get()
    if not b or b.get("status") != "ready":
        return True
    con = _db()      # AI 가 못 써서 '쓰지 못했어요'만 들어 있는 날은 몇 번 더 해 본다
    tries = int(index.meta_get(con, f"morning_failed_{_today()}", 0) or 0)
    con.close()
    return 0 < tries < RETRIES


def generate(wait=True, progress=None, force=False):
    cfg = config.load()
    day = _today()
    if not force and not should_run():
        return get(day)
    if not _claim(day) and not force:   # '다시 만들기'는 언제든
        return get(day)
    hh, mm = map(int, cfg.get("morning_wait_until", "08:30").split(":"))
    deadline = datetime.datetime.now().replace(hour=hh, minute=mm, second=0)
    con = _db()
    con.execute("INSERT INTO briefs(day, status) VALUES(?, 'waiting') ON CONFLICT(day) DO UPDATE SET status='waiting'", (day,))
    con.commit()
    con.close()
    # 뉴스 브리핑 메일 기다리기
    while True:
        index.scan()
        if news_mails(day) or not wait or datetime.datetime.now() >= deadline:
            break
        if progress:
            progress("뉴스 브리핑 메일을 기다리는 중…")
        c = _db()
        index.meta_set(c, f"morning_lock_{day}", time.time())
        c.close()
        time.sleep(180)
    if progress:
        progress("아침 브리핑을 쓰는 중…")
    con = _db()
    con.execute("UPDATE briefs SET status='running' WHERE day=?", (day,))
    con.commit()
    con.close()
    if ai.available():
        try:
            assistant.triage_pending(days=3)
        except Exception as e:
            config.log(f"브리핑 전 우선순위 판단 실패: {e}")
    g = gather()
    news = []
    for m in news_mails(day):
        files = save_news_files(m)
        text = "\n".join(t for _, t in files) or re.sub(r"\s+", " ", m["body"] or "")[:2000]
        news.append({"id": m["id"], "subject": m["subject"], "received": m["received"], "text": text})
    failed = False
    try:
        content = ai.call(MORNING_SYS, build_prompt(g, news), timeout=420, model=cfg.get("analysis_model"))
    except Exception as e:
        failed = True
        content = f"## ☀️ 오늘 한 줄\nAI가 브리핑을 쓰지 못했어요 ({e}). 메일과 일정은 위젯에서 확인해 주세요."
    now = time.strftime("%Y-%m-%d %H:%M")
    con = _db()
    con.execute("UPDATE briefs SET created=?, content=?, news=?, status='ready' WHERE day=?",
                (now, content, json.dumps([n["id"] for n in news]), day))
    con.commit()
    con.close()
    con = _db()
    k = f"morning_failed_{day}"
    index.meta_set(con, k, int(index.meta_get(con, k, 0) or 0) + 1 if failed else 0)
    con.close()
    if failed:       # 못 쓴 날은 '정리해 뒀어요' 알림을 띄우지 않는다. 다음 점검 때 다시 해 본다 (RETRIES 까지).
        config.log("아침 브리핑: AI 가 쓰지 못함")
        return get(day)
    config.log(f"아침 브리핑 완료 (메일 {len(g['overnight'])}통, 뉴스 {len(news)}건)")
    try:
        assistant.toast(f"☀️ {cfg.get('assistant_name', '모아')}의 아침 브리핑", "오늘 일정과 밤사이 메일, 뉴스 브리핑을 정리해 뒀어요.")
    except Exception:
        pass
    return get(day)
