"""모아 생각 단계가 쓰는 도구 (MCP 서버).

claude.exe 가 이 파일을 따로 실행해 표준 입출력으로 도구를 부른다.
읽기만 하는 도구. 메일 보내기·일정 넣기·기억 저장처럼 바꾸는 일은 없다.
(기억은 대화가 끝난 뒤 memory.learn_async 가 '알아서 기억' 설정에 따라 사용자 말에서만 뽑는다.)
"""
import datetime
import json
import os
import re
import sys
import traceback

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from mailbot import config  # noqa: E402

WEEK = "월화수목금토일"


def _clean(s, n):
    s = re.sub(r"[ \t\r\f\v]+", " ", s or "")
    s = re.sub(r"\n\s*\n+", "\n", s).strip()
    return s[:n] + ("…(뒤 생략)" if len(s) > n else "")


def _row_line(r):
    kind = "보냄" if r.get("folder_kind") == "sent" else "받음"
    return (f"[#{r['id']}] {(r.get('received') or '')[:16]} {kind} | 보낸: {r.get('sender_name') or ''} <{r.get('sender_email') or ''}>"
            f" | 받는: {(r.get('recipients') or '')[:90]}\n  제목: {r.get('subject') or ''}"
            + (f"\n  첨부: {r['attach_names'][:150]}" if r.get("attach_names") else "")
            + (f"\n  중요도: {'긴급' if r['priority'] == 1 else '중요' if r['priority'] == 2 else '참고'} ({r.get('priority_reason') or ''})" if r.get("priority") else "")
            + f"\n  미리보기: {r.get('snippet') or ''}")


# ───────────────────────── 도구 ─────────────────────────

def _sources(ids, text):
    # 첫 줄만 모아가 생성한다. 본문 속 [#번호]를 조회 근거로 쓰지 않는다.
    return "MOA_IDS=" + ",".join(str(int(n)) for n in ids) + "\n" + text


def search_mail(a):
    from mailbot import chat
    p = {k: a.get(k) for k in ("keywords", "any_keywords", "sender", "recipient", "date_from", "date_to", "has_attachment", "folder", "location")}
    limit = max(1, min(int(a.get("limit") or 20), 50))
    res, relaxed = chat._cond_search(p, limit=limit)
    if not res["total"]:
        return "조건에 맞는 메일이 없습니다. 단어(동의어·영어·약칭)나 기간·사람 조건을 바꿔 다시 찾아보세요."
    head = f"{res['total']:,}통 중 최근 {len(res['results'])}통" + (f" (조건 완화: {', '.join(relaxed)})" if relaxed else "")
    return _sources([r["id"] for r in res["results"]], head + "\n\n" + "\n".join(_row_line(r) for r in res["results"]))


def read_mail(a):
    from mailbot import index
    ids = a.get("ids") or ([a["id"]] if a.get("id") else [])
    read = []
    out = []
    for mid in [int(x) for x in ids][:6]:
        m = index.get_mail(mid)
        if not m:
            out.append(f"[#{mid}] 없음")
            continue
        read.append(mid)
        out.append(f"[#{mid}] {m['received']} | {'보냄' if m['folder_kind'] == 'sent' else '받음'} | 폴더: {m.get('folder_path') or ''}\n"
                   f"보낸: {m['sender_name']} <{m['sender_email']}>\n받는: {(m['recipients'] or '')[:300]}\n"
                   f"제목: {m['subject']}\n첨부: {m['attach_names'] or '없음'}\n\n{_clean(m['body'], 7000)}")
    return _sources(read, "\n\n=====\n\n".join(out) or "읽을 메일 번호가 없습니다.")


def read_attachment(a):
    from mailbot import attach, files
    mid = int(a["id"])
    want = (a.get("name") or "").lower()
    m, item = attach._item(mid)
    atts = attach._atts(item)
    if not atts:
        return "이 메일에는 첨부파일이 없습니다."
    pick = [x for x in atts if want and want in x[2].lower()] or (atts if not want else [])
    if not pick:
        return "그 이름의 첨부가 없습니다. 있는 첨부: " + ", ".join(n for _, _, n in atts)
    tmp = os.path.join(config.DATA_DIR, "agent_tmp")
    os.makedirs(tmp, exist_ok=True)
    out = []
    extracted = False
    for _, att, name in pick[:3]:
        path = os.path.join(tmp, re.sub(r'[\\/:*?"<>|]', "_", name))
        att.SaveAsFile(path)
        try:
            text, kind = files.extract(path)
            extracted = extracted or bool((text or "").strip())
        except Exception as e:
            text, kind = "", f"읽기 실패: {e}"
        out.append(f"■ {name} ({kind})\n{_clean(text, 12000) or '(글자를 뽑지 못함 — 그림·스캔 파일일 수 있음)'}")
        try:
            os.remove(path)
        except Exception:
            pass
    return _sources([mid] if extracted else [], "\n\n".join(out))


def calendar(a):
    from mailbot import outlook
    try:
        d1 = datetime.datetime.strptime(a.get("date_from") or "", "%Y-%m-%d")
    except Exception:
        d1 = datetime.datetime.combine(datetime.date.today(), datetime.time())
    try:
        d2 = datetime.datetime.strptime(a.get("date_to") or "", "%Y-%m-%d")
    except Exception:
        d2 = d1
    d2 += datetime.timedelta(days=1)
    app, ns = outlook.connect()
    items = ns.GetDefaultFolder(9).Items
    items.IncludeRecurrences = True
    items.Sort("[Start]")
    rows = []
    for it in items.Restrict(f"[Start] < '{d2:%Y-%m-%d %H:%M}' AND [End] > '{d1:%Y-%m-%d %H:%M}'"):
        s, e = outlook.to_local(it.Start), outlook.to_local(it.End)
        if not s:
            continue
        dt = datetime.datetime.strptime(s[:16], "%Y-%m-%d %H:%M")
        allday = bool(it.AllDayEvent)
        rows.append(f"- {dt:%Y-%m-%d}({WEEK[dt.weekday()]}) " + ("종일" if allday else f"{s[11:16]}~{(e or '')[11:16]}")
                    + f" {it.Subject or '(제목 없음)'}" + (f" @ {it.Location}" if it.Location else "")
                    + (f" / 주최: {it.Organizer}" if getattr(it, "Organizer", "") else ""))
        if len(rows) >= 60:
            break
    return "\n".join(rows) or f"{d1:%Y-%m-%d} ~ {d2 - datetime.timedelta(days=1):%Y-%m-%d} 일정 없음"


def free_time(a):
    from mailbot import smart
    frm = None
    if a.get("from_date"):
        try:
            frm = datetime.datetime.strptime(a["from_date"], "%Y-%m-%d").date()
        except Exception:
            pass
    sl = smart.free_slots(days=int(a.get("days") or 10), minutes=int(a.get("minutes") or 60),
                          count=int(a.get("count") or 6), from_day=frm)
    return "\n".join(f"- {x['label']}" for x in sl) or "빈 시간을 찾지 못했습니다."


def find_contact(a):
    from mailbot import contacts
    rows = contacts.find(a.get("query") or "", 10)
    return "\n".join(f"- {r['name'] or '(이름 없음)'} <{r['email']}> 회사: {r.get('company') or '-'} | 주고받은 메일 {r['count']}통 | 마지막 {(r.get('last') or '')[:10]}"
                     + (" | 사내" if r.get("internal") else "") for r in rows) or "주소록에 없습니다."


def followups(a):
    from mailbot import followup
    rows = followup.pending(check_outlook=False)
    if not rows:
        return "답장을 기다리는(내가 아직 답하지 않은) 중요한 메일이 없습니다."
    return _sources([r["id"] for r in rows[:20]], "내가 아직 답하지 않은 중요한 메일:\n") + "\n".join(
        f"- [#{r['id']}] {r['received'][:10]} ({r['days']}일 지남) {r['sender_name']} / {r['subject']} — {r['reason']}" for r in rows[:20])


def recent_important(a):
    from mailbot import index
    days = max(1, min(int(a.get("days") or 7), 60))
    since = (datetime.datetime.now() - datetime.timedelta(days=days)).strftime("%Y-%m-%d %H:%M:%S")
    con = index.db()
    rows = [dict(r) for r in con.execute(
        "SELECT id, subject, sender_name, sender_email, recipients, received, folder_kind, attach_names, priority, priority_reason, "
        "substr(body,1,400) AS snippet FROM mails WHERE folder_kind='inbox' AND priority IN (1,2) AND received >= ? "
        "ORDER BY priority, received DESC LIMIT 40", (since,))]
    con.close()
    for r in rows:
        r["snippet"] = _clean(r["snippet"], 200).replace("\n", " ")
    return _sources([r["id"] for r in rows], "\n".join(_row_line(r) for r in rows) or f"최근 {days}일 긴급·중요 메일 없음")


def past_chats(a):
    from mailbot import chatlog
    words = [w for w in re.split(r"\s+", (a.get("query") or "").lower()) if len(w) >= 2]
    hits = []
    for c in reversed(chatlog._load()):
        msgs = c.get("msgs") or []
        for i, m in enumerate(msgs):
            if m.get("role") != "user":
                continue
            t = (m.get("text") or "").lower()
            ans = msgs[i + 1]["text"] if i + 1 < len(msgs) and msgs[i + 1].get("role") == "bot" else ""
            score = sum(1 for w in words if w in t or w in ans.lower())
            if words and not score:
                continue
            hits.append((score, m.get("t", ""), m.get("text", ""), ans))
        if len(hits) > 200:
            break
    hits.sort(key=lambda h: (-h[0], h[1]), reverse=False)
    hits = sorted(hits[:8], key=lambda h: h[1], reverse=True)
    return "\n\n".join(f"({t}) 사용자: {_clean(q, 300)}\n모아: {_clean(r, 600)}" for _, t, q, r in hits) or "관련된 지난 대화가 없습니다."


def task_board(a):
    from mailbot import tasks
    ids = []
    result = tasks.report(a, ids)
    return _sources(ids, result)


def work_status(a):
    from mailbot import work
    q = (a.get("query") or "").lower()
    ss = sorted(work.load_notes().get("sessions", {}).values(), key=lambda s: -s.get("last", 0))
    out = []
    for s in ss:
        blob = f"{s.get('title', '')} {s.get('group', '')} {s.get('status', '')}".lower()
        if q and not any(w in blob for w in q.split()):
            continue
        last = datetime.datetime.fromtimestamp(s.get("last", 0)).strftime("%Y-%m-%d") if s.get("last") else ""
        out.append(f"- {s.get('title')} ({s.get('group') or '-'}, 마지막 {last}): {s.get('status') or ''}")
        if len(out) >= 15:
            break
    return "\n".join(out) or "관련 작업 대화가 없습니다."


S = {"type": "string"}
TOOLS = [
    ("search_mail", search_mail, "회사 메일함(서버 + PC 보관 메일 전체)에서 메일을 찾는다. 결과는 [#번호] 날짜 보낸·받는 사람 제목 미리보기. "
     "한 번에 못 찾으면 동의어·영어·약칭·사람·기간을 바꿔 여러 번 찾는다.",
     {"keywords": {"type": "array", "items": S, "description": "모두 들어 있어야 할 핵심 단어 0~2개"},
      "any_keywords": {"type": "array", "items": S, "description": "하나만 있어도 되는 단어(동의어·영어·약칭)"},
      "sender": S, "recipient": S,
      "date_from": {"type": "string", "description": "YYYY-MM-DD"}, "date_to": {"type": "string", "description": "YYYY-MM-DD"},
      "has_attachment": {"type": "boolean"}, "folder": {"type": "string", "enum": ["inbox", "sent"]},
      "location": {"type": "string", "enum": ["server", "archive"]}, "limit": {"type": "integer", "description": "기본 20, 최대 50"}}),
    ("read_mail", read_mail, "메일 본문 전체를 읽는다 (최대 6통). 미리보기로 부족할 때.",
     {"ids": {"type": "array", "items": {"type": "integer"}}}),
    ("read_attachment", read_attachment, "메일 첨부파일(PDF·워드·엑셀·한글·PPT) 내용을 글로 읽는다. name 은 첨부 이름 일부(비우면 전부, 최대 3개).",
     {"id": {"type": "integer"}, "name": S}),
    ("calendar", calendar, "아웃룩 일정을 본다.", {"date_from": {"type": "string", "description": "YYYY-MM-DD"}, "date_to": {"type": "string", "description": "YYYY-MM-DD"}}),
    ("free_time", free_time, "아웃룩 일정 기준 빈 시간 (평일 근무시간, 점심 제외).",
     {"minutes": {"type": "integer"}, "from_date": {"type": "string", "description": "YYYY-MM-DD"}, "days": {"type": "integer"}, "count": {"type": "integer"}}),
    ("find_contact", find_contact, "주소록(메일을 주고받은 사람)에서 이름·회사·주소로 찾는다.", {"query": S}),
    ("followups", followups, "내가 아직 답장하지 않은 중요한 받은 메일 목록.", {}),
    ("task_board", task_board, "업무판에서 약속·상대방 회신 대기·프로젝트별 메모와 최근 메일을 확인. query는 프로젝트명이나 짧은 검색어, 전체는 생략.", {"query": S}),
    ("recent_important", recent_important, "최근 N일 받은 메일 중 긴급·중요로 분류된 것.", {"days": {"type": "integer"}}),
    ("past_chats", past_chats, "사용자와 모아가 예전에 나눈 대화에서 찾는다 ('지난번에 말한 거', '전에 물어본 거').", {"query": S}),
    ("work_status", work_status, "사용자가 Claude 앱에서 하는 PC 작업 대화들의 제목·진행 상황.", {"query": S}),
]
FN = {t[0]: t[1] for t in TOOLS}


# ───────────────────────── MCP (JSON-RPC, 표준 입출력) ─────────────────────────

OUT = None


def _send(obj):
    OUT.write((json.dumps(obj, ensure_ascii=False) + "\n").encode("utf-8"))
    OUT.flush()


def serve():
    global OUT
    OUT = sys.stdout.buffer   # 도구 답은 여기로만. print 등 다른 출력은 로그 파일로
    sys.stdout = sys.stderr = open(os.path.join(config.DATA_DIR, "agent_tools.log"), "a", encoding="utf-8", buffering=1)
    try:
        import pythoncom
        pythoncom.CoInitialize()
    except Exception:
        pass
    for raw in sys.stdin.buffer:
        try:
            msg = json.loads(raw.decode("utf-8"))
        except Exception:
            continue
        mid, method = msg.get("id"), msg.get("method")
        if mid is None:
            continue   # 알림
        try:
            if method == "initialize":
                res = {"protocolVersion": (msg.get("params") or {}).get("protocolVersion", "2025-06-18"),
                       "capabilities": {"tools": {}}, "serverInfo": {"name": "moa", "version": "1.0"}}
            elif method == "tools/list":
                res = {"tools": [{"name": n, "description": d, "inputSchema": {"type": "object", "properties": props}}
                                 for n, _, d, props in TOOLS]}
            elif method == "tools/call":
                p = msg.get("params") or {}
                name = p.get("name")
                try:
                    text = FN[name](p.get("arguments") or {})
                    res = {"content": [{"type": "text", "text": text}]}
                except Exception as e:
                    print(traceback.format_exc())
                    res = {"content": [{"type": "text", "text": f"도구 오류: {e}"}], "isError": True}
            elif method == "ping":
                res = {}
            else:
                _send({"jsonrpc": "2.0", "id": mid, "error": {"code": -32601, "message": "없는 기능"}})
                continue
            _send({"jsonrpc": "2.0", "id": mid, "result": res})
        except Exception as e:
            _send({"jsonrpc": "2.0", "id": mid, "error": {"code": -32603, "message": str(e)}})


if __name__ == "__main__":
    serve()
