"""대화 비서: 사용자의 말 → 할 일 정하기 → 실행 → 답.

돌려주는 모양
{"reply": "비서 말(마크다운)", "panel": {...오른쪽 화면...}, "actions": [버튼], "conditions": {...}}
"""
import json
import os
import re

from . import ai, archive, assistant, config, index, outlook

PLAN_CACHE = {}   # 위젯에서 이미 해석한 부탁을 메일 창에서 다시 해석하지 않도록
MAIL_ACTIONS = {"search", "analyze", "mail", "usage", "archive", "brief"}
COLLECT_ROOT = os.path.join(os.environ.get("USERPROFILE", ""), "Documents", "모아_모은파일")

SENTENCE = re.compile(r"(줘|요|까|해|봐|나|니|냐|다|\?|정리|분석|찾아|알려|보여)$")


def _cond_search(p, limit=200):
    kw = [k for k in (p.get("keywords") or []) if k]
    anyk = [k for k in (p.get("any_keywords") or []) if k]
    base = dict(sender=p.get("sender"), recipient=p.get("recipient"), date_from=p.get("date_from"),
                date_to=p.get("date_to"), has_attach=p.get("has_attachment"), folder=p.get("folder"),
                location=p.get("location"), limit=limit)
    res = index.search(q=" ".join(f'"{k}"' for k in kw), any_terms=anyk, **base)
    relaxed = []
    if res["total"] == 0 and kw:
        res = index.search(q="", any_terms=kw + anyk, **base)
        relaxed.append("핵심 단어 중 하나만 있어도 찾도록 넓혔어요")
    if res["total"] == 0 and (base["date_from"] or base["date_to"]):
        res = index.search(q="", any_terms=kw + anyk, **dict(base, date_from=None, date_to=None))
        relaxed.append("기간 조건을 뺐어요")
    if res["total"] == 0 and (base["sender"] or base["recipient"]):
        res = index.search(q="", any_terms=kw + anyk, **dict(base, sender=None, recipient=None))
        relaxed.append("사람 조건을 뺐어요")
    return res, relaxed


def cond_text(p):
    parts = []
    if p.get("keywords"):
        parts.append("꼭: " + ", ".join(p["keywords"]))
    if p.get("any_keywords"):
        parts.append("하나라도: " + ", ".join(p["any_keywords"][:6]))
    if p.get("sender"):
        parts.append("보낸사람: " + p["sender"])
    if p.get("recipient"):
        parts.append("받는사람: " + p["recipient"])
    if p.get("date_from") or p.get("date_to"):
        parts.append(f"기간: {p.get('date_from') or '처음'} ~ {p.get('date_to') or '지금'}")
    if p.get("has_attachment"):
        parts.append("첨부 있음")
    if p.get("folder"):
        parts.append("보낸 메일" if p["folder"] == "sent" else "받은 메일")
    if p.get("location"):
        parts.append("보관 메일만" if p["location"] == "archive" else "서버 메일만")
    return " · ".join(parts)


def _context_text(ctx):
    lines = []
    if ctx.get("last_conditions"):
        lines.append("직전 검색 조건: " + str(ctx["last_conditions"]))
    shown = ctx.get("shown") or []
    if shown:
        lines.append("화면 목록(위에서부터):")
        for n, s in enumerate(shown[:15], 1):
            lines.append(f"  {n}번째 = [id {s.get('id')}] {s.get('date', '')} {s.get('from', '')} / {s.get('subject', '')}")
    if ctx.get("selected"):
        lines.append(f"지금 열어 본 메일: id {ctx['selected']}")
    return "\n".join(lines)


def usage_reply():
    cfg = config.load()
    u = archive.server_usage()
    st = index.stats()
    pct = u["percent"]
    mood = "여유 있어요." if pct < 60 else ("조금씩 차고 있어요." if pct < cfg["warn_percent"] else "꽤 찼어요. 정리하는 게 좋겠어요.")
    auto = (f" 자동 정리가 켜져 있어서 {cfg['auto_archive_percent']}%를 넘으면 제가 알아서 옮겨 둘게요."
            if cfg.get("auto_archive") else "")
    reply = (f"서버 메일함은 **약 {u['used_mb']:.0f}MB / {u['quota_mb']}MB ({pct:.0f}%)** 예요. {mood}{auto}\n\n"
             f"PC 보관 파일에는 메일 **{st['archived'] or 0:,}통**이 있어요.")
    actions = [{"label": "🧹 정리할 메일 미리 보기", "send": "메일 정리해줘"}] if pct >= 40 else []
    return {"reply": reply, "panel": {"type": "usage", "usage": u}, "actions": actions}


def archive_preview_reply():
    p = archive.preview()
    if not p["count"]:
        return {"reply": f"서버에 {p['keep_days']}일 지난 메일이 없어요. 지금은 옮길 게 없어요 👍", "panel": {"type": "archive", "preview": p}}
    reply = (f"서버에 있는 메일 중 **{p['cutoff']} 이전 메일 {p['count']:,}통 (약 {p['mb']}MB)** 을 PC 보관 파일로 옮길 수 있어요. "
             f"최근 {p['keep_days']}일 메일은 서버에 그대로 둘게요.\n\n옮길 곳은 오른쪽에 정리해 뒀어요. 옮길까요?")
    return {"reply": reply, "panel": {"type": "archive", "preview": p},
            "actions": [{"label": f"네, {p['count']:,}통 옮겨 주세요", "do": "archive_run", "primary": True},
                        {"label": "아니요", "send": "아니요, 나중에 할게요"}]}


def brief_reply(days):
    days = max(1, min(int(days or 7), 31))
    t = assistant.triage_pending(days=days) if ai.available() else {"meetings": []}
    b = assistant.brief(days)
    mails = b["mails"]
    p1 = [m for m in mails if m["priority"] == 1]
    p2 = [m for m in mails if m["priority"] == 2]
    lines = [f"최근 {days}일 받은 메일은 **{len(mails)}통**이에요. 긴급 **{len(p1)}통**, 중요 **{len(p2)}통**."]
    for m in (p1 + p2)[:8]:
        lines.append(f"- {'🔴' if m['priority'] == 1 else '🟠'} **{m['sender_name']}** · {m['subject'][:40]} — {m['priority_reason'] or ''} [#{m['id']}]")
    if t.get("meetings"):
        lines.append("\n회의 소집 메일도 찾았어요: " + ", ".join(f"{m['title']} ({m['start']:%m/%d %H:%M})" for m in t["meetings"]))
    shown = sorted(mails, key=lambda m: m["received"], reverse=True)
    shown = sorted(shown, key=lambda m: m["priority"] or 9)
    return {"reply": "\n".join(lines), "panel": {"type": "list", "title": f"최근 {days}일 받은 메일 (중요한 순)",
                                                  "results": shown, "total": len(shown), "terms": []}}


def _rows_by_ids(ids):
    if not ids:
        return []
    con = index.db()
    q = ",".join("?" * len(ids))
    rows = [dict(r) for r in con.execute(
        "SELECT m.id, m.subject, m.sender_name, m.sender_email, m.recipients, m.received, m.folder_path, m.folder_kind, "
        "m.on_server, m.has_attach, m.attach_names, m.size, m.priority, m.priority_reason, m.category, "
        f"EXISTS(SELECT 1 FROM drafts d WHERE d.mail_id=m.id) AS has_draft, substr(m.body,1,400) AS body FROM mails m WHERE m.id IN ({q})", ids)]
    con.close()
    order = {mid: n for n, mid in enumerate(ids)}
    for r in rows:
        r["snippet"] = index.make_snippet(r.pop("body") or "", [])
    return sorted(rows, key=lambda r: order.get(r["id"], 999))


def agent_reply(message, history, rid=None, ctx=None):
    """생각 단계: 도구로 직접 찾아보고 답한다. 참고한 메일은 오른쪽 목록으로."""
    from . import agent
    text = agent.run(message, history, rid, extra=_context_text(ctx or {}))
    ids = agent.cited_ids(text)
    out = {"reply": text}
    if ids:
        rows = _rows_by_ids(ids[:40])
        out["panel"] = {"type": "list", "title": f"모아가 참고한 메일 {len(rows)}통", "results": rows, "total": len(rows), "terms": []}
    return out


def handle(message, history, ctx, rid=None):
    message = (message or "").strip()
    if not message:
        return {"reply": "무엇을 도와드릴까요?"}
    ctx = ctx or {}
    sr = slots_reply(message)
    if sr:
        return sr

    # 단어 한두 개면 AI 없이 바로 찾기 (빠름)
    words = message.split()
    if not ai.available() or (len(words) <= 2 and len(message) <= 20 and not SENTENCE.search(message)):
        res = index.search(q=message)
        reply = (f"‘{message}’이(가) 들어간 메일 **{res['total']:,}통**을 찾았어요. 최근 메일부터 보여 드릴게요."
                 if res["total"] else f"‘{message}’이(가) 들어간 메일은 없어요. 다른 말로 찾아볼까요?")
        if not ai.available():
            reply += "\n\n(AI 비서가 꺼져 있어서 단어 검색만 했어요.)"
        return {"reply": reply, "panel": {"type": "list", "title": f"‘{message}’ 검색 결과", **res}, "conditions": {"keywords": [message]}}

    plan = PLAN_CACHE.pop(message, None) or ai.plan(message, history or [], _context_text(ctx))
    action = plan.get("action") or "chat"
    p = plan.get("params") or {}
    lead = plan.get("reply") or ""

    if action == "chat":
        return {"reply": lead or "네, 말씀하세요."}

    if action == "event":
        return do_event(p)

    if action == "collect":
        return collect(p, message)

    if action == "agenda":
        return agenda(p)

    if action == "work":
        return work_reply(message, history)

    if action in ("agent", "analyze"):
        try:
            return agent_reply(message, history, rid, ctx)
        except ai.UsageLimitError:
            raise
        except ai.AIError as e:
            if action == "agent":
                return {"reply": f"찾아보다가 막혔어요: {e}\n\n한 번만 다시 말씀해 주세요."}
            config.log(f"생각 단계 실패 → 예전 분석으로: {e}")

    if action == "usage":
        return usage_reply()

    if action == "archive":
        return archive_preview_reply()

    if action == "brief":
        return brief_reply(p.get("days") or 7)

    if action == "mail":
        mid = p.get("target") or ctx.get("selected")
        try:
            mid = int(mid)
        except Exception:
            return {"reply": "어떤 메일인지 모르겠어요. 오른쪽 목록에서 메일을 눌러 연 뒤 다시 말씀해 주세요."}
        mail = index.get_mail(mid)
        if not mail:
            return {"reply": "그 메일을 찾지 못했어요."}
        task = p.get("task") or "summary"
        if task == "event":
            r = ai.triage([mail])
            mt = (r[0].get("meeting") if r else None) or None
            if not mt:
                return {"reply": "이 메일에서 날짜와 시각을 찾지 못했어요. \"16일 오후 2시 ○○회의\"처럼 말씀해 주시면 바로 넣어 드릴게요.",
                        "panel": {"type": "mail", "id": mid}}
            out = do_event({"title": mt.get("title") or mail["subject"], "start": mt.get("start"), "end": mt.get("end"),
                            "location": mt.get("location")}, body=f"메일: {mail['subject']} ({mail['sender_name']})\n\n" + (mail["body"] or "")[:2000])
            out["panel"] = {"type": "mail", "id": mid}
            return out
        if task == "reply":   # 내 말투로 (보낸 메일에서 배운 견본 + 그 사람에게 보낸 메일)
            from . import smart
            ins = p.get("instruction") or ""
            draft = smart.make_draft(mail, ins if ins and ins != message else "")
            smart.save_draft(mid, draft)
            text = f"내 말투로 쓴 답장 초안이에요. 메일 화면에도 넣어 뒀어요.\n```text\n{draft}\n```"
        else:
            text = ai.mail_task(mail, task, p.get("instruction") or message)
        out = {"reply": text, "panel": {"type": "mail", "id": mid}}
        if task == "reply":
            m = re.search(r"```(?:text)?\s*(.*?)```", text, re.S)
            draft = (m.group(1) if m else text).strip()
            out["actions"] = [{"label": "✉️ 아웃룩 답장 창에 넣어 열기", "do": "open_reply", "params": {"id": mid, "draft": draft}, "primary": True}]
        return out

    if action in ("search", "analyze"):
        res, relaxed = _cond_search(p, limit=200)
        ct = cond_text(p)
        if res["total"] == 0:
            return {"reply": f"조건에 맞는 메일을 못 찾았어요. ({ct})\n\n단어를 바꾸거나 기간을 넓혀서 다시 말씀해 주세요.",
                    "conditions": p, "panel": {"type": "list", "title": "검색 결과", **res}}
        note = (" · " + ", ".join(relaxed)) if relaxed else ""
        if action == "search":
            out = {"conditions": p, "panel": {"type": "list", "title": "찾은 메일", "cond": ct + note, **res}}
            try:
                a = ai.answer(message, res["results"])
                best = [int(i) for i in (a.get("best_ids") or []) if str(i).isdigit()]
                order = {mid: n for n, mid in enumerate(best)}
                res["results"].sort(key=lambda r: order.get(r["id"], 999))
                out["panel"]["best"] = best
                refs = " ".join(f"[#{i}]" for i in best[:5])
                out["reply"] = f"{a.get('answer') or ''}\n\n{refs}\n\n<small>{res['total']:,}통 찾음 · {ct}{note}</small>"
            except Exception as e:
                out["reply"] = f"메일 **{res['total']:,}통**을 찾았어요. ({ct}{note})\n\n(요약은 실패했어요: {e})"
            return out

        # analyze: 날짜순으로 최대 40통을 읽고 보고서
        picked = res["results"][:40]
        ids = [r["id"] for r in picked]
        con = index.db()
        q = ",".join("?" * len(ids))
        mails = [dict(r) for r in con.execute(f"SELECT * FROM mails WHERE id IN ({q}) ORDER BY received", ids)]
        con.close()
        question = p.get("question") or message
        report = ai.analyze(question, mails)
        more = f" (조건에 맞는 {res['total']:,}통 중 최근 {len(mails)}통을 읽었어요)" if res["total"] > len(mails) else f" ({len(mails)}통을 읽었어요)"
        return {"reply": report + f"\n\n<small>{ct}{note}{more}</small>", "conditions": p,
                "panel": {"type": "list", "title": f"분석에 쓴 메일 {len(mails)}통", "cond": ct + note,
                          "results": sorted(picked, key=lambda r: r["received"]), "total": len(picked), "terms": res["terms"]}}

    return {"reply": lead or "죄송해요, 무슨 일인지 잘 모르겠어요. 다르게 말씀해 주시겠어요?"}


def greeting():
    cfg = config.load()
    st = index.stats()
    try:
        u = archive.server_usage()
        cap = f"서버 메일함은 **{u['used_mb']:.0f}MB / {u['quota_mb']}MB ({u['percent']:.0f}%)**" + (" 로 여유 있어요." if u["percent"] < 60 else " 예요. 슬슬 정리할 때가 됐어요.")
        pct = u["percent"]
    except Exception:
        cap, pct = "서버 용량은 확인하지 못했어요.", 0
    old = (st.get("oldest") or "")[:7].replace("-", "년 ") + "월" if st.get("oldest") else ""
    arc = f"보관해 둔 메일은 **{st['archived'] or 0:,}통**" + (f" ({old}부터)" if old else "") + " 있어요."
    return {"reply": f"안녕하세요, {cfg.get('assistant_name', '비서')}예요. {cap}\n{arc}\n\n찾을 메일이나 정리할 일을 편하게 말씀해 주세요.",
            "usage_percent": pct}


def open_reply(mail_id, draft):
    import html
    app, ns = outlook.connect()
    m = index.get_mail(int(mail_id))
    item = ns.GetItemFromID(m["entry_id"], m["store_id"])
    r = item.Reply()
    from . import signature
    try:
        hb = r.HTMLBody or ""
        if signature.has_signature(hb):   # 아웃룩이 서명을 이미 넣었으면 초안만
            add = "<div style='font-family:맑은 고딕,sans-serif;font-size:10pt'>" + html.escape(draft).replace("\n", "<br>") + "</div><br>"
        else:   # 초안 + 내 서명(명함)
            add = signature.body_html(draft, (draft or "") + " " + (m.get("body") or "")[:1500]) + "<br>"
        mt = re.search(r"<body[^>]*>", hb, re.I)
        r.HTMLBody = hb[:mt.end()] + add + hb[mt.end():] if mt else add + hb
        signature.embed(r)   # 서명 그림을 메일 안에
    except Exception:
        r.Body = draft + "\n\n" + (r.Body or "")
    r.Display()   # 보내지는 않고 창만 연다
    return True


# ───────────────────────── 위젯 ─────────────────────────

def work_reply(message, history):
    """Claude 작업 대화로 보낼 일: 확실하면 바로 보내고, 애매하면 후보 버튼."""
    from . import work
    try:
        r = work.route(message, history)
    except Exception as e:
        return {"reply": f"작업 대화를 고르다 막혔어요: {e}"}
    kind = r.get("kind")
    cands = r.get("candidates") or []
    if kind == "ask":
        acts = [{"label": f"📂 「{c['title']}」 열기", "do": "work_open", "params": {"session": c["id"]}} for c in cands[:2]]
        return {"reply": r.get("answer") or r.get("reply") or "기록에서 찾지 못했어요.", "actions": acts}
    if kind != "send" or not cands:
        return {"reply": r.get("reply") or "맞는 작업 대화를 못 찾았어요. Claude 앱에서 새 대화를 만들어 시켜 주세요."}
    msg = (r.get("message") or message).strip()
    md, wd = int(r.get("mail_days") or 0), int(r.get("work_days") or 0)
    ref = work.reference(md, wd, msg, cands[0]["id"]) if (md or wd) else ""
    full = work.compose(msg, ref)
    preview = "💬 보낼 글\n" + "\n".join(ln for ln in full.splitlines() if ln.strip())
    if r.get("sure"):
        # AI 가 "이 대화가 확실하다"고 해도 바로 보내지 않는다: 다른 앱에 글을 넣고 Enter 까지 누르는 일이라
        # 보낼 글과 대화를 보여 주고, 사용자가 버튼을 눌렀을 때만 보낸다.
        c = cands[0]
        return {"reply": f"「**{c['title']}**」 대화에 이렇게 보낼까요? 버튼을 누르면 앱이 열리니 잠깐만 마우스·키보드를 멈춰 주세요.\n\n{preview}",
                "actions": [{"label": f"📌 {c['title']}에 보내기", "do": "work_send", "primary": True,
                             "params": {"session": c["id"], "title": c["title"], "text": full}},
                            {"label": "📂 그 대화 열기", "do": "work_open", "params": {"session": c["id"]}}]}
    acts = []
    for n, c in enumerate(cands[:4]):
        acts.append({"label": f"{'📌' if n == 0 else '📂'} {c['title']}" + (f" · {c['group']}" if c.get("group") else ""),
                     "do": "work_send", "primary": n == 0,
                     "params": {"session": c["id"], "title": c["title"], "text": full}})
    why = "\n".join(f"- **{c['title']}**: {c.get('why') or ''}" for c in cands[:4])
    return {"reply": f"{r.get('reply') or '어느 대화에 시킬까요?'}\n\n{why}\n\n{preview}", "actions": acts}


# '회의 언제야?'(잡힌 회의를 묻는 말)·'언제 비행기'는 빈 시간 질문이 아니다
SLOT_ASK = re.compile(r"(빈|비는|비어\s*있는|가능한|되는|괜찮은)\s*시간|미팅\s*(가능|잡)|회의\s*(가능|잡을)|언제\s*(시간|비어|비는|비나|가능)")


def slots_reply(message):
    """'다음주 미팅 가능한 시간 알려줘' → 아웃룩 일정의 빈 시간."""
    if not SLOT_ASK.search(message or "") or re.search(r"#\d+", message or ""):
        return None
    from . import smart
    m = re.search(r"(\d+)\s*시간", message)
    mins = 120 if m and m.group(1) == "2" else 90 if "1시간 반" in message else 60
    if re.search(r"30\s*분", message):
        mins = 30
    import datetime as _dt
    today = _dt.date.today()
    frm = None
    if "다음주" in message or "다음 주" in message:
        frm = today + _dt.timedelta(days=7 - today.weekday())
    elif "내일" in message:
        frm = today + _dt.timedelta(days=1)
    sl = smart.free_slots(minutes=mins, count=5, from_day=frm)
    if not sl:
        return {"reply": "아웃룩 일정을 못 읽었거나 빈 시간이 없어요."}
    lines = "\n".join(f"- {x['label']}" for x in sl)
    return {"reply": f"아웃룩 일정 기준으로 비어 있는 시간이에요 ({mins}분, 평일 근무시간·점심 제외).\n{lines}\n\n"
                     f"메일 회신에 넣을 땐 그 메일 화면의 초안 상자에서 **📅 빈 시간 넣기**를 누르세요.\n"
                     f"```text\n아래 일정 중 편하신 시간 말씀 주시면 맞추겠습니다.\n" +
                     "\n".join(f"- {x['label']}" for x in sl[:3]) + "\n```"}


# 말 전체가 명령일 때만 (예: '회의 시작 전에 챙길 자료 알려줘'는 녹음을 시작하지 않는다)
MEET_START = re.compile(r"^(지금\s*)?(회의|미팅|녹음)(\s*(모드|녹음))?\s*((시작|켜|해줘|할게|하자|들어가)[가-힣]{0,5}(\s*(줘|주세요|줄래|봐))?)?[\s.!~]*$")
MEET_NOTES = re.compile(r"회의록\s*(써|만들|작성)")


def meeting_reply(message):
    """'회의 시작' → 회의 창 열고 바로 녹음. '회의록 써줘' → 회의 창(지난 회의)."""
    m = (message or "").strip()
    start = bool(MEET_START.search(m)) and not re.fullmatch(r"(회의|미팅|녹음)[\s.!~]*", m)
    notes = bool(MEET_NOTES.search(m)) and len(m) <= 30 and not re.search(r"메일|찾아|검색|보내|보낸|받은", m)
    if not start and not notes:
        return None
    try:
        from . import desktop
        desktop.Api().open_meeting(start)
        return {"reply": "🎙 회의 창을 열고 녹음을 시작했어요. 메모는 거기 적어 주세요!" if start else "회의 창을 열었어요. 위쪽 '지난 회의'에서 회의를 고르면 회의록을 볼 수 있어요."}
    except Exception as e:
        return {"reply": f"회의 창을 못 열었어요: {e}"}


def route(message, history, rid=None):
    """위젯에서 받은 말: 메일 일이면 메일 창으로, 아니면 위젯에서 바로 답."""
    c = contact_reply(message) or slots_reply(message) or meeting_reply(message)
    if c:
        return {"target": "chat", **c}
    message = (message or "").strip()
    if not message:
        return {"target": "chat", "reply": "네, 말씀하세요!"}
    if not ai.available():
        return {"target": "mail"}
    try:
        plan = ai.plan(message, history or [], "")
    except ValueError:   # AI 답이 비었거나 깨짐 → 한 번 더
        try:
            plan = ai.plan(message, history or [], "")
        except ValueError:
            return {"target": "chat", "reply": "앗, 방금은 대답을 제대로 못 만들었어요. 한 번만 다시 말씀해 주세요 🙏"}
    if plan.get("action") == "event":
        return {"target": "chat", **do_event(plan.get("params") or {})}
    if plan.get("action") == "collect":
        return {"target": "chat", **collect(plan.get("params") or {}, message)}
    if plan.get("action") == "agenda":
        return {"target": "chat", **agenda(plan.get("params") or {})}
    if plan.get("action") == "work":
        return {"target": "chat", **work_reply(message, history)}
    if plan.get("action") in ("agent", "analyze"):
        try:
            return {"target": "chat", **agent_reply(message, history, rid)}
        except ai.UsageLimitError:
            raise
        except ai.AIError as e:
            if plan.get("action") == "agent":
                return {"target": "chat", "reply": f"찾아보다가 막혔어요: {e}\n\n한 번만 다시 말씀해 주세요."}
    if plan.get("action") in MAIL_ACTIONS:
        PLAN_CACHE[message] = plan
        if len(PLAN_CACHE) > 20:
            PLAN_CACHE.pop(next(iter(PLAN_CACHE)))
        return {"target": "mail", "reply": plan.get("reply") or "메일함에서 볼게요!"}
    return {"target": "chat", "reply": plan.get("reply") or "음… 다시 말씀해 주시겠어요?"}


def upcoming_events(hours=36, limit=200, for_brief=False):
    """아웃룩 일정에서 지금부터 다가오는 일정 (오늘 이미 지난 것도 오늘 것은 포함)."""
    import datetime
    try:
        app, ns = outlook.connect()
        items = ns.GetDefaultFolder(9).Items
        items.Sort("[Start]")
        items.IncludeRecurrences = True
        now = datetime.datetime.now()
        start = datetime.datetime.combine(now.date(), datetime.time())
        end = now + datetime.timedelta(hours=hours)
        f = f"[End] >= '{start:%Y-%m-%d %H:%M}' AND [Start] < '{end:%Y-%m-%d %H:%M}'"
        out = []
        for it in items.Restrict(f):
            s = outlook.to_local(it.Start)
            e = outlook.to_local(it.End)
            if not s:
                continue
            out.append({"start": s[:16], "end": (e or s)[:16], "title": it.Subject or "(제목 없음)",
                        "where": it.Location or "", "allday": bool(it.AllDayEvent)})
            if for_brief:
                try:
                    out[-1]["_key"] = it.EntryID
                except Exception:
                    pass
            if len(out) >= limit:
                break
        return out
    except Exception as e:
        config.log(f"일정 읽기 실패: {e}")
        return None if for_brief else []


_USAGE = {"t": 0, "v": None}


def cached_usage(max_age=300):
    import time
    if _USAGE["v"] is None or time.time() - _USAGE["t"] > max_age:
        try:
            _USAGE["v"] = archive.server_usage()
            _USAGE["t"] = time.time()
        except Exception:
            pass
    return _USAGE["v"]


def widget_info():
    import datetime
    cfg = config.load()
    h = datetime.datetime.now().hour
    hello = "좋은 아침이에요" if h < 11 else "점심은 드셨어요?" if h < 14 else "좋은 오후예요" if h < 18 else "오늘도 수고 많으셨어요"
    con = index.db()
    today = datetime.date.today().strftime("%Y-%m-%d")
    new = con.execute("SELECT COUNT(*) FROM mails WHERE folder_kind='inbox' AND received >= ?", (today,)).fetchone()[0]
    latest = [dict(r) for r in con.execute(
        "SELECT id, sender_name, subject, received, priority, priority_reason, has_attach, size FROM mails "
        "WHERE folder_kind='inbox' ORDER BY received DESC, id DESC LIMIT 8")]
    since = (datetime.datetime.now() - datetime.timedelta(days=2)).strftime("%Y-%m-%d %H:%M")
    meetings = [dict(r) for r in con.execute("SELECT id, title, start, location, status, created FROM meetings WHERE created >= ? AND status='added' ORDER BY id DESC LIMIT 5", (since,))]
    review = [dict(r) for r in con.execute(
        "SELECT t.id,t.title,t.start,t.status,m.id AS mail_id FROM meetings t "
        "LEFT JOIN mails m ON m.id=t.mail_id AND m.msgid=t.msgid "
        "WHERE t.status IN ('review','adding','uncertain','suggested') AND t.end>=? ORDER BY t.start",
        (datetime.datetime.now().strftime("%Y-%m-%d %H:%M"),))]
    manual = [dict(r) for r in con.execute(
        "SELECT id, subject, received, priority_reason FROM mails WHERE priority_reason IN (%s) AND received>=? ORDER BY received DESC"
        % ",".join("?" * len(assistant.CHECK_REASONS)),
        (*assistant.CHECK_REASONS, (datetime.datetime.now()-datetime.timedelta(days=14)).strftime("%Y-%m-%d %H:%M")))]
    con.close()
    u = cached_usage()
    shortcuts = []
    for s in cfg.get("shortcuts") or []:
        path = config.expand(s.get("path", ""))
        if path and os.path.exists(path):
            shortcuts.append({"name": s.get("name"), "icon": s.get("icon") or "📁", "path": path})
    return {"name": cfg.get("assistant_name", "모아"), "hello": hello, "today_new": new, "latest": latest,
            "usage": ({"percent": u["percent"], "used_mb": u["used_mb"], "quota_mb": u["quota_mb"]} if u else None),
            "warn_percent": cfg["warn_percent"], "events": upcoming_events(), "meetings": meetings,
            "review": review, "manual": manual,
            "shortcuts": shortcuts, "ai": ai.available(), "on_top": cfg.get("widget_on_top", True),
            "morning": _morning_state(), "followups": _followups()}


_FU = {"t": 0, "v": []}


def _followups():
    import time as _t
    if _t.time() - _FU["t"] > 120:
        from . import followup
        try:
            _FU["v"] = followup.pending()
        except Exception as e:
            config.log(f"답장 대기 목록 실패: {e}")
        _FU["t"] = _t.time()
    return _FU["v"]


def followup_mark(mail_id, done=True):
    from . import followup
    (followup.mark if done else followup.unmark)(mail_id)
    _FU["t"] = 0
    return True


CONTACT_Q = re.compile(r"^\s*(.{1,20}?)\s*(님|씨|과장|대리|부장|차장|상무|이사|대표|팀장|주임|사원)?\s*(의)?\s*(메일\s*주소|이메일|메일주소|연락처|주소)\s*(뭐야|알려\s*줘|좀|찾아\s*줘)?\s*[?？]?\s*$")


def contact_reply(message):
    m = CONTACT_Q.match(message or "")
    if not m:
        return None
    from . import contacts
    rows = contacts.find(m.group(1), 6)
    if not rows:
        return {"reply": f"주소록에서 '{m.group(1)}'을(를) 못 찾았어요. 메일을 주고받은 적이 있는 사람만 있어요."}
    lines = [f"- **{r['name'] or '(이름 없음)'}** {r['email']}" + (" · 회사" if r["internal"] else "") for r in rows]
    return {"reply": "\n".join(lines), "contacts": rows}


def _morning_state():
    from . import morning
    b = morning.get()
    if b:
        return {"status": b["status"], "created": b["created"], "day": morning._today()}
    return {"status": "due" if morning.should_run() else "none", "day": morning._today()}


# ───────────────────────── 일정 ─────────────────────────

WEEKDAY = "월화수목금토일"


def _fmt_day(dt):
    return f"{dt.month}월 {dt.day}일({WEEKDAY[dt.weekday()]})"


def do_event(p, body=""):
    """말로 받은 일정을 아웃룩 일정에 넣는다."""
    import datetime
    cfg = config.load()
    title = (p.get("title") or "").strip()
    try:
        start = datetime.datetime.strptime((p.get("start") or "").strip()[:16], "%Y-%m-%d %H:%M")
    except Exception:
        return {"reply": "언제인지 잘 모르겠어요. \"내일 오후 3시 품질회의\"처럼 날짜와 시각을 같이 말씀해 주세요."}
    if not title:
        return {"reply": "어떤 일정인지 이름을 알려 주세요. (예: 품질회의)"}
    allday = bool(p.get("allday"))
    if allday:
        start = start.replace(hour=0, minute=0)
        end = start + datetime.timedelta(days=1)
    else:
        try:
            end = datetime.datetime.strptime((p.get("end") or "").strip()[:16], "%Y-%m-%d %H:%M")
        except Exception:
            end = start + datetime.timedelta(hours=1)
        if end <= start:
            end = start + datetime.timedelta(hours=1)
    loc = (p.get("location") or "").strip()
    remind = p.get("reminder_min") or cfg["meeting_reminder_minutes"]
    if allday and not p.get("reminder_min"):
        remind = 15 * 60  # 종일 일정은 전날 오후 3시쯤
    app, ns = outlook.connect()
    eid = outlook.create_appointment(app, title, start.strftime("%Y-%m-%d %H:%M"), end.strftime("%Y-%m-%d %H:%M"),
                                     loc, body or "모아에게 말로 등록한 일정입니다.", remind, allday=allday)
    config.log(f"일정 등록: {title} {start:%Y-%m-%d %H:%M}")
    when = _fmt_day(start) + (" 종일" if allday else f" {start:%H:%M}~{end:%H:%M}")
    past = " (이미 지난 시간이에요. 날짜를 확인해 주세요!)" if end < datetime.datetime.now() else ""
    reply = (f"📅 **{when}** {title}" + (f" · {loc}" if loc else "") + f" 일정을 넣었어요.{past}\n"
             + ("" if allday else f"{int(remind)}분 전에 알려 드릴게요."))
    return {"reply": reply, "actions": [{"label": "되돌리기", "do": "undo_event", "params": {"id": eid}}],
            "event": {"title": title, "start": start.strftime("%Y-%m-%d %H:%M")}}


def undo_event(entry_id):
    app, ns = outlook.connect()
    ns.GetItemFromID(entry_id).Delete()
    config.log("일정 되돌리기")
    return True


def agenda(p):
    import datetime
    try:
        d1 = datetime.datetime.strptime(p.get("date_from") or "", "%Y-%m-%d")
    except Exception:
        d1 = datetime.datetime.combine(datetime.date.today(), datetime.time())
    try:
        d2 = datetime.datetime.strptime(p.get("date_to") or "", "%Y-%m-%d")
    except Exception:
        d2 = d1
    d2 = d2 + datetime.timedelta(days=1)
    app, ns = outlook.connect()
    items = ns.GetDefaultFolder(9).Items
    items.IncludeRecurrences = True
    items.Sort("[Start]")
    rows = []
    for it in items.Restrict(f"[Start] < '{d2:%Y-%m-%d %H:%M}' AND [End] > '{d1:%Y-%m-%d %H:%M}'"):
        s = outlook.to_local(it.Start)
        if not s:
            continue
        dt = datetime.datetime.strptime(s[:16], "%Y-%m-%d %H:%M")
        rows.append((dt, it.Subject or "(제목 없음)", it.Location or "", bool(it.AllDayEvent)))
        if len(rows) >= 30:
            break
    span = _fmt_day(d1) if (d2 - d1).days == 1 else f"{_fmt_day(d1)} ~ {_fmt_day(d2 - datetime.timedelta(days=1))}"
    if not rows:
        return {"reply": f"{span}에는 일정이 없어요. 여유로운 날이네요 😊"}
    lines = [f"{span} 일정이에요."]
    last_day = None
    for dt, title, loc, allday in rows:
        if (d2 - d1).days > 1 and dt.date() != last_day:
            lines.append(f"\n**{_fmt_day(dt)}**")
            last_day = dt.date()
        lines.append(f"- {'종일' if allday else dt.strftime('%H:%M')} {title}" + (f" · {loc}" if loc else ""))
    return {"reply": "\n".join(lines)}


# ───────────────────────── 첨부파일 모으기 ─────────────────────────

def collect(p, message=""):
    """조건에 맞는 메일의 첨부파일을 한 폴더에 모은다."""
    import datetime
    p = dict(p)
    p["has_attachment"] = True
    res, relaxed = _cond_search(p, limit=200)
    if not res["total"]:
        return {"reply": f"조건에 맞는 첨부 메일을 못 찾았어요. ({cond_text(p)})"}
    exts = [e.lower().lstrip(".") for e in (p.get("extensions") or []) if e]
    fkw = [k.lower() for k in (p.get("file_keywords") or []) if k]
    topic = re.sub(r'[\\/:*?"<>|]', "", (p.get("folder_name") or "모은 파일").strip())[:40] or "모은 파일"
    folder = os.path.join(COLLECT_ROOT, f"{datetime.date.today():%Y-%m-%d} {topic}")
    os.makedirs(folder, exist_ok=True)
    app, ns = outlook.connect()
    saved, seen, rows = [], set(), []
    for r in res["results"][:150]:
        m = index.get_mail(r["id"])
        try:
            item = ns.GetItemFromID(m["entry_id"], m["store_id"])
            atts = list(item.Attachments)
        except Exception:
            continue
        for a in atts:
            try:
                name = a.FileName or ""
                size = int(a.Size or 0)
            except Exception:
                continue
            if not name or outlook.INLINE_IMG.match(name):
                continue
            low = name.lower()
            ext = low.rsplit(".", 1)[-1] if "." in low else ""
            if exts and ext not in exts:
                continue
            if fkw and not exts and not any(k in low for k in fkw):
                continue
            if exts and fkw and not any(k in low for k in fkw) and not any(k in (m["subject"] or "").lower() for k in fkw):
                continue
            key = (low, size)
            if key in seen:
                continue
            seen.add(key)
            name = re.sub(r'[\\/:*?"<>|\x00-\x1f]', "_", name).strip(" .") or "첨부파일"   # 이름에 든 경로 기호로 폴더 밖에 저장되지 않게
            base, dot, e = name.rpartition(".")
            target = os.path.join(folder, f"{m['received'][:10]}_{name}")
            n = 2
            while os.path.exists(target):
                target = os.path.join(folder, f"{m['received'][:10]}_{base or name}({n}){dot}{e if base else ''}")
                n += 1
            try:
                a.SaveAsFile(target)
                saved.append(os.path.basename(target))
                rows.append(f"{os.path.basename(target)}\t{m['received'][:16]}\t{m['sender_name']}\t{m['subject']}")
            except Exception as ex:
                config.log(f"첨부 저장 실패 {name}: {ex}")
            if len(saved) >= 300:
                break
        if len(saved) >= 300:
            break
    if not saved:
        try:
            os.rmdir(folder)
        except OSError:
            pass
        return {"reply": f"메일 {res['total']}통을 봤는데 조건에 맞는 파일이 없었어요. 파일 종류를 바꿔서 말씀해 주세요. ({cond_text(p)})"}
    with open(os.path.join(folder, "_파일 목록.txt"), "w", encoding="utf-8-sig") as f:
        f.write("파일\t메일 날짜\t보낸사람\t메일 제목\n" + "\n".join(rows))
    config.log(f"첨부 모으기: {len(saved)}개 → {folder}")
    shown = "\n".join(f"- {s}" for s in saved[:8]) + (f"\n- …외 {len(saved) - 8}개" if len(saved) > 8 else "")
    return {"reply": f"📁 파일 **{len(saved)}개**를 모았어요. (메일 {min(res['total'], 150)}통 확인)\n\n{shown}\n\n저장한 곳: {folder}\n(파일 이름 앞에 메일 날짜를 붙였고, 어느 메일에서 왔는지는 「_파일 목록.txt」에 적어 뒀어요.)",
            "actions": [{"label": "📂 폴더 열기", "do": "open_folder", "params": {"path": folder}, "primary": True}],
            "panel": {"type": "list", "title": f"파일을 가져온 메일", **res}}


WORD_SYS = """너는 귀여운 비서 캐릭터 '모아'야. 사용자와 한국어 끝말잇기를 한다.
규칙: 명사(표준국어대사전에 있는 낱말), 두 글자 이상, 앞 사람 낱말의 마지막 글자로 시작(두음법칙 허용: 녀→여, 력→역, 라→나 등),
이미 나온 낱말 금지. 한 방 단어(이을 낱말이 거의 없는 단어)는 쓰지 마.
사용자 낱말이 규칙에 어긋나면 ok=false 와 이유를 짧고 귀엽게.
네가 이을 낱말이 없으면 give_up=true.
JSON 한 줄로만 답해: {"ok":true/false,"reason":"","word":"모아가 낸 낱말","meaning":"뜻 아주 짧게","give_up":false,"talk":"한마디(15자 이내, 이모지 하나)"}"""


def word_chain(word, used):
    word = (word or "").strip()
    if not word:
        return {"ok": False, "reason": "낱말을 말해 주세요!"}
    try:
        txt = ai.call(WORD_SYS, json.dumps({"user_word": word, "used": list(used)[-40:]}, ensure_ascii=False), timeout=60)
        r = ai.parse_json(txt)
        return {"ok": bool(r.get("ok")), "reason": r.get("reason", ""), "word": (r.get("word") or "").strip(),
                "meaning": r.get("meaning", ""), "give_up": bool(r.get("give_up")), "talk": r.get("talk", "")}
    except Exception as e:
        return {"ok": False, "error": True, "reason": f"앗, 머리가 멈췄어요 ({str(e)[:60]})"}
