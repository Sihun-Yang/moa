"""똑똑한 메일 정리.

1) 자동 분류: 메일마다 고객·견적 / 과제·기관 / 사내 / 공지·광고 / 기타 중 하나를 붙인다 (메일 창 탭).
2) 내 말투: 내가 보낸 메일을 읽어 말투 견본(인사·맺음·서명·자주 쓰는 표현)을 만들어 둔다 (data/style.json).
3) 답장 초안 미리 써 두기: 답장할 메일에 내 말투로 초안을 만들어 둔다. 보내지는 않는다 (메일 창에서 확인·수정 후 아웃룩으로).
"""
import json
import os
import re
import time
from datetime import datetime, timedelta

from . import ai, config, index

CATEGORIES = ["고객·견적", "과제·기관", "사내", "공지·광고", "기타"]
STYLE_PATH = os.path.join(config.DATA_DIR, "style.json")


# ───────── 1) 자동 분류 ─────────
CLASSIFY_SYS = """너는 %%STAFF%%의 메일을 분류한다.
메일마다 아래 중 하나를 고른다. JSON 하나만 출력: {"번호": "분류", ...}
- "고객·견적": 외부 고객·거래처와의 일 — 견적 요청·견적서, 발주·주문, 납품·출력·후가공, 성적서·검사, 거래명세서·청구, 도면 받기
- "과제·기관": 국책과제·연구과제, 연구기관·대학·테크노파크·진흥원 등 기관과의 협의, 지원사업 신청·선정, 협약·보고서·평가
- "사내": 회사 안 사람끼리의 업무 — 상사 지시, 사내 보고·결재·공유, 동료와 주고받은 메일 (보낸사람·받는사람이 같은 회사 주소)
- "공지·광고": 뉴스레터·브리핑·자동 발송 메일, 홍보·광고·세미나 안내, 단체 공지, 시스템 알림 (사람이 나에게 직접 쓴 게 아닌 것)
- "기타": 위 어디에도 안 맞는 것
- 제목에 [회사 약칭] 브리핑처럼 붙는 자동 정리·뉴스 메일은 "공지·광고". 기관이 보낸 '지원사업 안내' 단체 메일은 "공지·광고", 내가 참여 중인 과제 이야기면 "과제·기관".%%TERMS%%"""


def classify_pending(progress=None, limit=2000, batch=60):
    """분류가 없는 메일에 분류를 붙인다. 최근 메일부터."""
    if not ai.available():
        return 0
    con = index.db()
    rows = [dict(r) for r in con.execute(
        "SELECT id, folder_kind, subject, sender_name, sender_email, recipients, substr(body,1,400) AS body "
        "FROM mails WHERE category IS NULL ORDER BY received DESC LIMIT ?", (limit,))]
    con.close()
    done = 0
    for i in range(0, len(rows), batch):
        chunk = rows[i:i + batch]
        if progress:
            progress(f"메일 분류 중… {done + 1}~{done + len(chunk)}통 / {len(rows)}통")
        lines = []
        for r in chunk:
            body = re.sub(r"\s+", " ", ai.strip_quoted(r["body"] or ""))[:160]
            who = (f"보냄 → {(r['recipients'] or '').split(';')[0][:40]}" if r["folder_kind"] == "sent"
                   else f"받음 ← {r['sender_name']} <{r['sender_email']}>")
            lines.append(f"[{r['id']}] {who} | 제목: {r['subject']} | {body}")
        res = None
        try:
            for _ in range(2):   # 읽을 수 없는 답이면 한 번만 더 묻고, 그래도 안 되면 '기타'로 둔다 (같은 묶음을 끝없이 다시 묻지 않게)
                try:
                    res = ai.parse_json(ai.call(CLASSIFY_SYS, "\n".join(lines), timeout=240))
                    if isinstance(res, dict):
                        break
                except ValueError:
                    pass
                res = None
        except Exception as e:
            config.log(f"메일 분류 실패: {e}")
            break
        if res is None:
            config.log(f"메일 분류: AI 답을 읽지 못해 {len(chunk)}통은 '기타'로 둠")
        con = index.db()
        for k, v in (res or {}).items():
            if str(k).isdigit() and v in CATEGORIES:
                con.execute("UPDATE mails SET category=? WHERE id=?", (v, int(k)))
        for r in chunk:   # 빠뜨린 건 '기타'로 (다시 묻지 않게)
            con.execute("UPDATE mails SET category='기타' WHERE id=? AND category IS NULL", (r["id"],))
        con.commit()
        con.close()
        done += len(chunk)
    if done:
        config.log(f"메일 분류: {done}통")
    return done


def counts(kind="inbox", server_only=True):
    con = index.db()
    q = "SELECT COALESCE(category,'미분류'), COUNT(*) FROM mails WHERE folder_kind=?" + (" AND on_server=1" if server_only else "") + " GROUP BY 1"
    out = dict(con.execute(q, (kind,)).fetchall())
    con.close()
    return out


# ───────── 2) 내 말투 ─────────
STYLE_SYS = """아래는 한 회사원이 실제로 보낸 업무 메일 본문들이다. 이 사람의 메일 말투를 분석해 다른 AI가 그대로 흉내 낼 수 있게 정리한다.
JSON 하나만 출력:
{"guide": "말투 설명 6~10줄 (인사 방식, 자기소개 방식, 존칭·호칭, 문장 길이와 어미, 요청·감사 표현, 맺음말, 서명 형식, 자주 쓰는 표현)",
 "greeting": "가장 자주 쓰는 첫 인사 문장 (이름·회사 자리는 {이름} {회사}로)",
 "closing": "가장 자주 쓰는 맺음 문장",
 "signature": "서명 줄 (예: %%NAME%% 드림) — 실제 쓰는 그대로",
 "examples": ["이 사람다운 짧은 답장 예시 3개 (실제 메일에서 고유명사만 바꿔 발췌·요약)"]}
- 실제 메일에 있는 것만 근거로 쓴다."""


def style(force=False, max_age_days=7):
    """내 말투 견본. 일주일에 한 번 새로 만든다."""
    try:
        st = json.load(open(STYLE_PATH, encoding="utf-8"))
        if not force and time.time() - st.get("t", 0) < max_age_days * 86400 and st.get("guide"):
            return st
    except Exception:
        st = {}
    if not ai.available():
        return st
    con = index.db()
    rows = [dict(r) for r in con.execute(
        "SELECT recipients, subject, body FROM mails WHERE folder_kind='sent' AND length(body) > 80 "
        "ORDER BY received DESC LIMIT 60")]
    con.close()
    blocks, seen = [], set()
    for r in rows:
        b = ai.strip_quoted(r["body"] or "")
        b = re.sub(r"<https?://[^>]+>", "", b).strip()
        key = b[:60]
        if len(b) < 40 or key in seen:
            continue
        seen.add(key)
        blocks.append(f"[받는사람: {(r['recipients'] or '').split(';')[0][:30]} | 제목: {r['subject'][:60]}]\n{b[:700]}")
        if len(blocks) >= 30:
            break
    if len(blocks) < 5:
        return st
    try:
        res = ai.parse_json(ai.call(STYLE_SYS, "\n\n---\n\n".join(blocks), timeout=240))
        if isinstance(res, dict) and res.get("guide"):
            res["t"] = time.time()
            res["made"] = datetime.now().strftime("%Y-%m-%d %H:%M")
            res["from"] = len(blocks)
            json.dump(res, open(STYLE_PATH, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
            config.log(f"내 말투 견본 만듦 (보낸 메일 {len(blocks)}통)")
            return res
    except Exception as e:
        config.log(f"말투 견본 실패: {e}")
    return st


def style_text():
    st = style()
    if not st.get("guide"):
        return ""
    ex = "\n".join(f"- {e}" for e in (st.get("examples") or [])[:3])
    return (f"[내 말투]\n{st['guide']}\n첫 인사 예: {st.get('greeting', '')}\n맺음 예: {st.get('closing', '')}\n"
            f"서명: {st.get('signature', '')}\n짧은 답장 예:\n{ex}")


def past_to(email, limit=2):
    """그 사람에게 내가 보낸 최근 메일 (말투·호칭 참고용)."""
    if not email:
        return ""
    con = index.db()
    rows = con.execute("SELECT received, subject, body FROM mails WHERE folder_kind='sent' AND lower(recipients) LIKE ? "
                       "ORDER BY received DESC LIMIT ?", (f"%{email.lower()}%", limit)).fetchall()
    con.close()
    out = []
    for r in rows:
        b = re.sub(r"<https?://[^>]+>", "", ai.strip_quoted(r["body"] or "")).strip()[:500]
        if b:
            out.append(f"({r['received'][:10]} · {r['subject'][:50]})\n{b}")
    return ("[이 사람에게 전에 보낸 내 메일]\n" + "\n\n".join(out)) if out else ""


# ───────── 미팅 시간 조율: 아웃룩 일정에서 빈 시간 찾기 ─────────
MEET_WORDS = re.compile(r"미팅|회의|방문|면담|만나|뵙|찾아뵙|일정|시간\s*(이|을)?\s*(되|괜찮|가능)|가능하신\s*(날|시간|일정)|언제|화상|줌|zoom|teams|웹엑스|webex|meeting", re.I)
WD = "월화수목금토일"


def busy(days=14):
    """아웃룩 일정의 바쁜 시간 [(시작, 끝, 제목)] (한가함으로 표시한 일정은 뺌)."""
    from . import outlook
    app, ns = outlook.connect()
    items = ns.GetDefaultFolder(9).Items
    items.IncludeRecurrences = True
    items.Sort("[Start]")
    now = datetime.now()
    a = datetime.combine(now.date(), datetime.min.time())
    b = a + timedelta(days=days + 1)
    out = []
    for it in items.Restrict(f"[End] >= '{a:%Y-%m-%d %H:%M}' AND [Start] < '{b:%Y-%m-%d %H:%M}'"):
        try:
            if it.BusyStatus == 0:   # 한가함
                continue
            s_ = datetime.strptime(outlook.to_local(it.Start), "%Y-%m-%d %H:%M:%S")
            e_ = datetime.strptime(outlook.to_local(it.End), "%Y-%m-%d %H:%M:%S")
            out.append((s_, e_, it.Subject or ""))
        except Exception:
            continue
        if s_ > b:
            break
    return out


def _holidays():
    try:
        import holidays
        y = datetime.now().year
        return holidays.KR(years=[y, y + 1])
    except Exception:
        return set()


def free_slots(days=10, minutes=60, count=4, start_h=9, end_h=18, lunch=(12, 13), min_lead_h=3, from_day=None):
    """앞으로 평일 근무시간 중 비어 있는 시간 후보. 날짜가 겹치지 않게 골라 준다."""
    cfg = config.load()
    start_h, end_h = cfg.get("work_start_hour", start_h), cfg.get("work_end_hour", end_h)
    try:
        bz = busy(days + 4 + ((from_day - datetime.now().date()).days if from_day else 0))
    except Exception as e:
        config.log(f"일정 읽기 실패: {e}")
        return []
    now = datetime.now()
    earliest = now + timedelta(hours=min_lead_h)
    dur = timedelta(minutes=minutes)
    picks, day = [], max(now.date(), from_day or now.date())
    for _ in range(days + 7):
        if len(picks) >= count:
            break
        if day.weekday() < 5 and day not in _holidays():
            t = datetime.combine(day, datetime.min.time()).replace(hour=start_h)
            end = t.replace(hour=end_h)
            day_slots = []
            while t + dur <= end:
                ok = t >= earliest and not (t < t.replace(hour=lunch[1]) and t + dur > t.replace(hour=lunch[0]))
                if ok:
                    ok = all(not (t < be and t + dur > bs) for bs, be, _ in bz)
                if ok:
                    day_slots.append(t)
                t += timedelta(minutes=30)
            if day_slots:   # 하루에 하나: 오전 10시 / 오후 2시에 가까운 것
                want = 10 if len(picks) % 2 == 0 else 14
                best = min(day_slots, key=lambda x: abs(x.hour + x.minute / 60 - want))
                picks.append(best)
        day += timedelta(days=1)
    return [{"start": p.strftime("%Y-%m-%d %H:%M"), "end": (p + dur).strftime("%H:%M"),
             "label": f"{p.month}/{p.day}({WD[p.weekday()]}) {p:%H:%M}~{(p + dur):%H:%M}"} for p in picks]


def slots_text(minutes=60):
    sl = free_slots(minutes=minutes)
    if not sl:
        return ""
    return "[내 일정상 빈 시간 — 아웃룩 일정 기준]\n" + "\n".join(f"- {x['label']}" for x in sl)


# ───────── 3) 답장 초안 미리 써 두기 ─────────
DRAFT_SYS = """너는 회사원의 메일 비서다. 받은 메일에 보낼 회신 본문을 '이 사람 말투 그대로' 쓴다.
- [내 말투]와 [이 사람에게 전에 보낸 내 메일]의 인사·호칭·어미·맺음·서명을 그대로 따른다.
- 받은 메일이 묻거나 요청한 것에 하나하나 답한다. 내가 모르는 사실(금액·날짜·수량·가능 여부)은 지어내지 말고 [ ] 빈칸으로 남긴다
  (예: "납기는 [ ]까지 가능합니다."). 할 수 있는 건 "확인 후 회신드리겠습니다"처럼 쓴다.
- 받은 메일이 만날 날짜·시간(미팅·방문·회의·통화)을 묻거나 정하자고 하면, [내 일정상 빈 시간] 중 2~3개를 골라
  "아래 일정 중 편하신 시간 말씀 주시면 맞추겠습니다." 같은 문장과 함께 목록으로 제안한다. 상대가 이미 날짜를 정해 왔으면
  그 시간이 빈 시간과 겹치는지 보고 가능/조정 요청을 쓴다. 일정 이야기가 없는 메일이면 빈 시간은 쓰지 않는다.
- 길이는 받은 메일에 맞게 짧고 자연스럽게. 이전 메일 인용·제목·설명 없이 본문만 출력한다."""


def make_draft(mail, note=""):
    st = style_text()
    prev = past_to(mail.get("sender_email"))
    body = ai.strip_quoted(mail.get("body") or "")[:5000]
    slots = ""
    if MEET_WORDS.search((mail.get("subject") or "") + " " + body[:2500] + " " + note):
        slots = slots_text()
    prompt = (f"오늘: {ai.today_str()}\n\n{st or '[내 말투] (없음 — 정중한 회사 메일체)'}\n\n{prev}\n\n{slots}\n\n"
              f"{('[추가 지시] ' + note) if note else ''}\n\n"
              f"[받은 메일]\n보낸사람: {mail.get('sender_name')} <{mail.get('sender_email')}>\n받은 시각: {mail.get('received')}\n"
              f"제목: {mail.get('subject')}\n첨부: {mail.get('attach_names') or '없음'}\n\n{body}")
    text = ai.call(DRAFT_SYS, prompt, timeout=240).strip()
    text = re.sub(r"^```(?:text)?\s*|\s*```$", "", text).strip()
    return text


def save_draft(mail_id, text):
    con = index.db()
    con.execute("INSERT INTO drafts(mail_id, draft, created) VALUES(?,?,?) "
                "ON CONFLICT(mail_id) DO UPDATE SET draft=excluded.draft, created=excluded.created",
                (mail_id, text, datetime.now().strftime("%Y-%m-%d %H:%M")))
    con.commit()
    con.close()


def drop_draft(mail_id):
    con = index.db()
    con.execute("DELETE FROM drafts WHERE mail_id=?", (mail_id,))
    con.commit()
    con.close()


def draft_pending(progress=None, lookback_days=4, limit=6):
    """답장해야 할 최근 메일(나에게 직접 온 긴급·중요, 아직 답장 안 함) 중 초안이 없는 것에 초안을 써 둔다."""
    if not ai.available() or not config.load().get("auto_drafts", True):
        return 0
    from . import followup
    try:
        cands = followup.pending(days=0, lookback=lookback_days)
    except Exception as e:
        config.log(f"초안 대상 찾기 실패: {e}")
        return 0
    con = index.db()
    have = {r[0] for r in con.execute("SELECT mail_id FROM drafts")}
    con.close()
    todo = [c for c in cands if c["id"] not in have][:limit]
    n = 0
    for c in todo:
        mail = index.get_mail(c["id"])
        if not mail or mail.get("category") == "공지·광고":
            continue
        if progress:
            progress(f"답장 초안 쓰는 중… {mail['subject'][:30]}")
        try:
            save_draft(mail["id"], make_draft(mail))
            n += 1
        except Exception as e:
            config.log(f"답장 초안 실패 ({mail['subject'][:30]}): {e}")
    if n:
        config.log(f"답장 초안 {n}통 써 둠")
    return n
