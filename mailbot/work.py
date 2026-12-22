"""작업 노트: Claude 앱(Code)의 대화(작업)들을 알고, 부탁을 알맞은 대화로 보내 준다.

- 1단계 '이해': 앱이 저장한 대화 목록(제목·섹션·폴더)과 대화 기록(.jsonl)의 처음/최근 부탁을 읽어
  대화마다 요약을 만들어 data/work_notes.json 에 둔다. 바뀐 대화만 다시 요약한다.
- 2단계 '보내기': 사용자 부탁을 보고 어느 대화에 시킬지 고른다. 확실하면 바로, 애매하면 후보를 띄운다.
  고른 대화를 앱에서 열고 입력창에 글을 붙여 넣어 보낸다. 일은 그 대화의 Claude 가 한다.
"""
import ctypes
import glob
import json
import os
import re
import threading
import time
from datetime import datetime, timedelta

from . import ai, config

NOTES_PATH = os.path.join(config.DATA_DIR, "work_notes.json")
PROJECTS_DIR = os.path.join(os.path.expanduser("~"), ".claude", "projects")
_lock = threading.Lock()
TAG = re.compile(r"<(system-reminder|command-[a-z]+|local-command-[a-z]+|pasted_content[^>]*|ide_[a-z_]+)>.*?</\1>", re.S)


# ───────── 앱이 저장한 대화 목록 ─────────
def _data_roots():
    return glob.glob(os.path.expandvars(r"%LOCALAPPDATA%\Claude-Data\claude_*"))


def _groups(root):
    """섹션 이름: {"local_…": "업무보고"}"""
    out = {}
    try:
        d = json.load(open(os.path.join(root, "claude_desktop_config.json"), encoding="utf-8"))
        scopes = d.get("preferences", {}).get("epitaxyPrefs", {}).get("dframe-group-scopes", {})
        for sc in scopes.values():
            names = {g["id"]: g["name"] for g in sc.get("groups", [])}
            for key, gid in (sc.get("assignments") or {}).items():
                if key.startswith("code:") and gid in names:
                    out[key[5:]] = names[gid]
    except Exception:
        pass
    return out


def sessions(include_hidden=False):
    """보관하지 않은 대화 목록 (최근 것부터). 사이드 채팅은 뺀다. 같은 제목은 가장 최근 것만."""
    rows = []
    for root in _data_roots():
        groups = _groups(root)
        for f in glob.glob(os.path.join(root, "claude-code-sessions", "*", "*", "local_*.json")):
            try:
                d = json.load(open(f, encoding="utf-8"))
            except Exception:
                continue
            if d.get("isArchived") and not include_hidden:
                continue
            if d.get("forkedFromSessionId") or d.get("btwLoweredFrom"):
                continue
            cwd = d.get("cwd") or ""
            pts = d.get("postTurnSummary") or {}
            rows.append({
                "id": d["sessionId"], "cli": d.get("cliSessionId"), "title": d.get("title") or "(제목 없음)",
                "group": groups.get(d["sessionId"]) or "", "cwd": cwd,
                "folder": "" if "scratch-workspaces" in cwd else cwd,
                "last": int(d.get("lastActivityAt") or d.get("createdAt") or 0) / 1000,
                "status": " ".join(x for x in (pts.get("status_detail"), pts.get("needs_action")) if x),
                "scheduled": bool(d.get("scheduledTaskId")),
            })
    rows.sort(key=lambda r: -r["last"])
    seen, out = set(), []
    for r in rows:
        if r["title"] in seen:
            continue
        seen.add(r["title"])
        out.append(r)
    return out


def _transcript(cli):
    if not cli:
        return None
    hits = glob.glob(os.path.join(PROJECTS_DIR, "*", cli + ".jsonl"))
    return hits[0] if hits else None


def _text_of(msg):
    c = (msg or {}).get("content")
    if isinstance(c, str):
        t = c
    elif isinstance(c, list):
        if any(isinstance(x, dict) and x.get("type") == "tool_result" for x in c):
            return ""
        t = "\n".join(x.get("text", "") for x in c if isinstance(x, dict) and x.get("type") == "text")
    else:
        return ""
    t = TAG.sub("", t).strip()
    if t.startswith("<") or t.startswith("This session is being continued") or t.startswith("Caveat:"):
        return ""
    return re.sub(r"\s+", " ", t)


def _lines(path, head=True, nbytes=2_500_000):
    with open(path, "rb") as fh:
        if not head:
            size = os.fstat(fh.fileno()).st_size
            fh.seek(max(0, size - nbytes))
        data = fh.read(nbytes)
    lines = data.decode("utf-8", "ignore").splitlines()
    if not head:
        lines = lines[1:]
    for ln in lines:
        try:
            yield json.loads(ln)
        except Exception:
            continue


def extract(path):
    """대화 기록에서 처음 부탁 2개, 최근 부탁 5개, 마지막 답 한 토막."""
    first, recent, last_answer = [], [], ""
    for o in _lines(path, head=True, nbytes=600_000):
        if o.get("type") == "user":
            t = _text_of(o.get("message"))
            if t:
                first.append(t[:400])
                if len(first) >= 2:
                    break
    for o in _lines(path, head=False):
        if o.get("type") == "user":
            t = _text_of(o.get("message"))
            if t:
                recent.append(t[:250])
        elif o.get("type") == "assistant":
            t = _text_of(o.get("message"))
            if len(t) > 40:
                last_answer = t[:500]
    return {"first": first, "recent": recent[-5:], "answer": last_answer}


# ───────── 1단계: 작업 노트 (요약) ─────────
def load_notes():
    try:
        return json.load(open(NOTES_PATH, encoding="utf-8"))
    except Exception:
        return {"sessions": {}, "updated": ""}


def _folder_docs(folder):
    """프로젝트 폴더의 md 문서 이름 (최근 고친 것부터 8개)."""
    if not folder or not os.path.isdir(folder):
        return []
    fs = [f for f in glob.glob(os.path.join(folder, "*.md"))]
    fs.sort(key=lambda f: -os.path.getmtime(f))
    return [os.path.basename(f) for f in fs[:8]]


SUM_SYS = """너는 한 회사원이 Claude 앱에서 해 온 '작업 대화'들을 정리하는 비서다.
대화마다 받은 재료(제목, 섹션, 폴더, 처음 부탁, 최근 부탁, 마지막 답)를 보고 한국어로 짧게 요약한다.
JSON 하나만 출력한다: {"대화id": {"what": "이 대화가 맡은 일 한 문장", "now": "최근 상태·마지막으로 한 일 한 문장", "keywords": ["찾을 때 쓸 단어 3~8개"]}, ...}
- what 은 앞으로 이 대화에 시킬 만한 일을 알 수 있게 쓴다 (예: "부서 주간·월간 업무보고 PPT를 회사 양식으로 작성").
- 모르는 건 지어내지 않는다. 해요체 대신 명사형으로 짧게."""


def refresh(progress=None, force=False):
    """바뀐 대화만 요약을 새로 만든다."""
    if not _lock.acquire(blocking=False):
        return load_notes()
    try:
        notes = load_notes()
        cur = notes.setdefault("sessions", {})
        todo = []
        rows = sessions()
        for r in rows:
            path = _transcript(r["cli"])
            mtime = os.path.getmtime(path) if path else 0
            old = cur.get(r["id"])
            if old and not force and abs(old.get("mtime", 0) - mtime) < 1 and old.get("what"):
                old.update({k: r[k] for k in ("title", "group", "cwd", "folder", "last", "status", "cli", "scheduled")})
                continue
            raw = extract(path) if path else {"first": [], "recent": [], "answer": ""}
            cur[r["id"]] = {**(old or {}), **{k: r[k] for k in ("title", "group", "cwd", "folder", "last", "status", "cli", "scheduled")},
                            "mtime": mtime, "raw": raw}
            todo.append(r["id"])
        alive = {r["id"] for r in rows}
        for k in list(cur):
            if k not in alive:
                cur.pop(k)
        if todo and ai.available():
            for i in range(0, len(todo), 20):
                chunk = todo[i:i + 20]
                if progress:
                    progress(f"작업 대화 {i + 1}~{i + len(chunk)}개를 읽는 중… (전체 {len(todo)}개)")
                blocks = []
                for sid in chunk:
                    s = cur[sid]
                    raw = s.get("raw") or {}
                    blocks.append(f"[{sid}] 제목: {s['title']} | 섹션: {s['group'] or '없음'} | 폴더: {s['folder'] or '(폴더 없는 대화)'}\n"
                                  f"앱 상태 메모: {s.get('status') or '없음'}\n"
                                  f"처음 부탁: {' / '.join(raw.get('first', [])) or '없음'}\n"
                                  f"최근 부탁: {' / '.join(raw.get('recent', [])) or '없음'}\n"
                                  f"마지막 답: {raw.get('answer') or '없음'}")
                try:
                    res = ai.parse_json(ai.call(SUM_SYS, "\n\n".join(blocks), timeout=300))
                    for sid, v in (res or {}).items():
                        if sid in cur and isinstance(v, dict):
                            cur[sid].update({"what": v.get("what", ""), "now": v.get("now", ""), "keywords": v.get("keywords", [])})
                except Exception as e:
                    config.log(f"작업 노트 요약 실패: {e}")
        notes["updated"] = datetime.now().strftime("%Y-%m-%d %H:%M")
        tmp = NOTES_PATH + ".tmp"
        json.dump(notes, open(tmp, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
        os.replace(tmp, NOTES_PATH)
        msg = f"작업 노트: 대화 {len(cur)}개 중 {len(todo)}개 새로 읽음"
        config.log(msg)
        return notes
    finally:
        _lock.release()


def refresh_async():
    threading.Thread(target=refresh, daemon=True).start()


def catalog(notes=None, limit=150):
    notes = notes or load_notes()
    rows = sorted(notes.get("sessions", {}).items(), key=lambda kv: -kv[1].get("last", 0))[:limit]
    out = []
    for sid, s in rows:
        day = datetime.fromtimestamp(s.get("last", 0)).strftime("%m-%d")
        docs = _folder_docs(s.get("folder"))
        out.append(f"[{sid}] 「{s['title']}」 섹션:{s.get('group') or '-'} · 마지막 {day}"
                   f"{' · 자동 반복 작업' if s.get('scheduled') else ''}\n"
                   f"  맡은 일: {s.get('what') or ((s.get('raw') or {}).get('first') or ['-'])[0][:150]}\n"
                   f"  최근: {s.get('now') or s.get('status') or '-'}"
                   f"{chr(10) + '  폴더: ' + s['folder'] if s.get('folder') else ''}"
                   f"{chr(10) + '  문서: ' + ', '.join(docs) if docs else ''}")
    return "\n".join(out)


# ───────── 2단계: 부탁 → 대화 고르기 ─────────
ROUTE_SYS = """너는 회사원의 AI 비서 '모아'다. 사용자는 Claude 앱에 일마다 '작업 대화'를 두고 일을 시켜 왔다.
사용자의 부탁을 보고 아래 [작업 대화 목록] 중 어디에 시킬지 고른다. JSON 하나만 출력한다.
{"kind": "send" | "ask" | "none",
 "candidates": [{"id": "local_…", "why": "고른 까닭 짧게"}],
 "sure": true | false,
 "message": "그 대화에 보낼 글",
 "mail_days": 0,
 "work_days": 0,
 "answer": "",
 "reply": "사용자에게 할 말 한두 문장 (해요체)"}

- kind "send": 대화에 일을 시키는 부탁 (보고서·견적서·PPT·문서 작성/수정, 프로그램 개발 이어서 하기 등).
- kind "ask": 작업 진행 상황·내용을 묻는 질문 (예: "논문검색 어디까지 됐어?"). answer 에 목록의 정보로 답한다. 모르면 모른다고.
- kind "none": 목록에 맞는 대화가 없음. reply 에 새 대화를 만들면 좋겠다고 알려 준다.
- candidates 는 맞을 법한 순서로 최대 4개. 확실하게 하나뿐이면 sure=true (예: "이번 주 주간업무보고 써줘" → 주간보고 대화).
  비슷한 대화가 여럿이거나(예: "모델링 생성"과 "모델링 생성2") 어느 일인지 애매하면 sure=false.
  sure=true 는 그 일을 맡을 대화가 목록에 하나뿐일 때만이다. 부탁의 낱말(견적, 모델링, 보고서, PPT, 양식 등)이
  두 대화 이상에 걸치면 제목에 그 낱말이 있더라도 sure=false 로 하고 후보를 모두 보여 준다. 헷갈리면 false.
- message: 사용자의 부탁을 그 대화의 Claude 가 바로 일할 수 있게 다듬은 글. 사용자의 뜻을 바꾸지 않고, 날짜는 구체적으로 쓴다
  (예: "이번 주" → "이번 주(12/14~12/18)"). 말투는 사용자가 직접 치는 것처럼 짧고 자연스럽게. 없는 지시를 지어내지 않는다.
- mail_days: 주간·월간 보고처럼 최근 메일 내용이 도움이 되면 7 또는 31, 아니면 0. (모아가 메일 목록을 덧붙인다)
- work_days: 업무보고처럼 다른 작업 대화에서 한 일이 도움이 되면 7 또는 31, 아니면 0. (모아가 그 기간 작업 요약을 덧붙인다)"""


def route(message, history=None):
    notes = load_notes()
    if not notes.get("sessions"):
        notes = refresh()
    hist = "\n".join(f"{'사용자' if h.get('role') == 'user' else '모아'}: {str(h.get('text', ''))[:200]}" for h in (history or [])[-4:])
    prompt = (f"오늘: {ai.today_str()}\n\n[작업 대화 목록]\n{catalog(notes)}\n\n[앞 대화]\n{hist or '(없음)'}\n\n[사용자 부탁]\n{message}")
    r = ai.parse_json(ai.call(ROUTE_SYS, prompt, timeout=150))
    sess = notes.get("sessions", {})
    r["candidates"] = [c for c in (r.get("candidates") or []) if c.get("id") in sess][:4]
    for c in r["candidates"]:
        s = sess[c["id"]]
        c.update({"title": s["title"], "group": s.get("group", "")})
    return r


def _week_mail(days):
    from . import index
    con = index.db()
    since = (datetime.now() - timedelta(days=days)).strftime("%Y-%m-%d")
    sent = con.execute("SELECT received, recipients, subject FROM mails WHERE folder_kind='sent' AND received>=? ORDER BY received", (since,)).fetchall()
    got = con.execute("SELECT received, sender_name, subject, priority_reason FROM mails WHERE folder_kind='inbox' AND received>=? "
                      "AND priority IN ('high','중요','urgent') ORDER BY received", (since,)).fetchall()
    if not got:
        got = con.execute("SELECT received, sender_name, subject, priority_reason FROM mails WHERE folder_kind='inbox' AND received>=? "
                          "AND sender_name NOT LIKE '%브리핑%' ORDER BY received DESC LIMIT 25", (since,)).fetchall()
    con.close()
    lines = [f"[참고: 최근 {days}일 메일 — 모아가 모음]", "보낸 메일:"]
    lines += [f"- {r[0][5:10]} → {(r[1] or '').split(';')[0][:20]}: {r[2]}" for r in sent[:40]] or ["- 없음"]
    lines += ["받은 주요 메일:"]
    lines += [f"- {r[0][5:10]} {r[1]}: {r[2]}" + (f" ({r[3][:60]})" if r[3] else "") for r in got[:30]] or ["- 없음"]
    return "\n".join(lines)


def _week_work(days, skip_id=None):
    since = time.time() - days * 86400
    out = []
    for sid, s in sorted(load_notes().get("sessions", {}).items(), key=lambda kv: -kv[1].get("last", 0)):
        if sid == skip_id or s.get("last", 0) < since or s.get("scheduled"):
            continue
        out.append(f"- 「{s['title']}」: {s.get('now') or s.get('what') or ''}")
    return (f"[참고: 최근 {days}일 Claude 작업 대화에서 한 일 — 모아가 모음]\n" + "\n".join(out[:25])) if out else ""


CURATE_SYS = """너는 회사원의 비서다. 사용자가 다른 Claude 대화에 일을 시키려 한다 (예: 주간업무보고 작성).
그 일에 도움이 될 참고만 [재료]에서 골라 짧게 정리한다.
- 회사 업무만 남긴다. 개인 일(결혼·축의금·가계 등), 사용자의 개인 도구 개발(비서 프로그램·논문검색 도구 등), 뉴스레터·브리핑·광고 메일은 뺀다.
- 같은 건(같은 제목의 RE/FW 여러 통)은 한 줄로 합친다. 상대 회사·기관 이름과 핵심(무엇을, 상태)을 쓴다.
- 날짜는 (12/14)처럼 줄 끝에. 5~10줄, 한 줄 60자 안팎. 메일·기록에 없는 사실은 쓰지 않는다.
- 출력은 "- " 로 시작하는 줄들만. 머리말·꼬리말 없이."""


def reference(mail_days=0, work_days=0, task="", skip_id=None):
    """메일·작업 기록에서 업무 관련만 AI가 추린 참고 몇 줄 (없으면 "")."""
    raw = []
    if work_days:
        w = _week_work(int(work_days), skip_id)
        if w:
            raw.append(w)
    if mail_days:
        try:
            raw.append(_week_mail(int(mail_days)))
        except Exception as e:
            config.log(f"메일 참고 목록 실패: {e}")
    if not raw:
        return ""
    try:
        out = ai.call(CURATE_SYS, f"오늘: {ai.today_str()}\n시킬 일: {task}\n\n[재료]\n" + "\n\n".join(raw), timeout=150)
        lines = [ln.rstrip() for ln in out.splitlines() if ln.strip().startswith("- ")]
        return "\n".join(lines[:10])
    except Exception as e:
        config.log(f"참고 추리기 실패: {e}")
        return ""


def compose(message, ref=""):
    message = message.strip()
    return f"{message}\n\n참고로 이번 기간 메일·작업에서 업무 관련만 추렸어:\n{ref}" if ref else message


# ───────── 보내기: 앱에서 대화를 열고 입력창에 붙여 넣기 ─────────
user32 = ctypes.windll.user32
KEYUP = 0x0002


def _key(vk, up=False):
    user32.keybd_event(vk, 0, KEYUP if up else 0, 0)


def _combo(*vks):
    for v in vks:
        _key(v)
    for v in reversed(vks):
        _key(v, True)


def _fg_is_claude():
    import win32process
    import win32api
    import win32con
    hwnd = user32.GetForegroundWindow()
    try:
        _, pid = win32process.GetWindowThreadProcessId(hwnd)
        h = win32api.OpenProcess(win32con.PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
        name = os.path.basename(win32process.GetModuleFileNameEx(h, 0)).lower()
        win32api.CloseHandle(h)
        return hwnd if name == "claude.exe" else 0
    except Exception:
        return 0


def _clip_set(text):
    import win32clipboard as cb
    old = None
    for _ in range(10):
        try:
            cb.OpenClipboard()
            break
        except Exception:
            time.sleep(0.05)
    try:
        try:
            old = cb.GetClipboardData(cb.CF_UNICODETEXT)
        except Exception:
            old = None
        cb.EmptyClipboard()
        cb.SetClipboardData(cb.CF_UNICODETEXT, text)
    finally:
        cb.CloseClipboard()
    return old


def _claude_window():
    import win32gui
    import win32process
    import win32api
    import win32con
    found = []

    def cb(h, _):
        if not win32gui.IsWindowVisible(h) or win32gui.GetClassName(h) != "Chrome_WidgetWin_1" or not win32gui.GetWindowText(h):
            return
        try:
            _, pid = win32process.GetWindowThreadProcessId(h)
            ph = win32api.OpenProcess(win32con.PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
            if os.path.basename(win32process.GetModuleFileNameEx(ph, 0)).lower() == "claude.exe":
                found.append(h)
            win32api.CloseHandle(ph)
        except Exception:
            pass
    win32gui.EnumWindows(cb, None)
    return found[0] if found else 0


def _bring(hwnd):
    """다른 창(모아 위젯 등)이 앞에 있어도 Claude 창을 맨 앞으로."""
    if user32.IsIconic(hwnd):
        user32.ShowWindow(hwnd, 9)   # SW_RESTORE
    _key(0x12)                      # Alt 를 눌렀다 떼면 앞으로 가져오기가 허용된다
    user32.SetForegroundWindow(hwnd)
    _key(0x12, True)
    user32.BringWindowToTop(hwnd)


def _click_composer(hwnd):
    """입력창(창 아래쪽 가운데)을 한 번 눌러 커서를 둔다. 마우스는 제자리로."""
    import ctypes.wintypes as wt
    rc = wt.RECT()
    user32.GetWindowRect(hwnd, ctypes.byref(rc))
    try:
        k = user32.GetDpiForWindow(hwnd) / 96
    except Exception:
        k = 1
    pt = wt.POINT()
    user32.GetCursorPos(ctypes.byref(pt))
    user32.SetCursorPos(rc.left + int((rc.right - rc.left) * 0.58), rc.bottom - int(69 * k))
    user32.mouse_event(0x0002, 0, 0, 0, 0)
    user32.mouse_event(0x0004, 0, 0, 0, 0)
    user32.SetCursorPos(pt.x, pt.y)


def open_session(session_id):
    os.startfile(f"claude://claude.ai/epitaxy/{session_id}")


def deliver(session_id, text, send=True):
    """앱에서 대화를 열고, 입력창에 글을 붙여 넣고(보내기 켜짐이면 Enter)."""
    try:   # 화면 배율과 상관없이 실제 픽셀 좌표로
        user32.SetThreadDpiAwarenessContext(ctypes.c_void_p(-4))
    except Exception:
        pass
    open_session(session_id)
    hwnd = 0
    for i in range(40):
        time.sleep(0.15)
        hwnd = _fg_is_claude()
        if hwnd:
            break
        w = _claude_window()
        if w and i % 4 == 3:
            _bring(w)
    if not hwnd:
        return {"ok": False, "msg": "Claude 앱이 앞으로 오지 않았어요. 앱을 켜 두고 다시 눌러 주세요."}
    time.sleep(1.6)   # 대화 화면으로 바뀌는 시간
    if not _fg_is_claude():
        return {"ok": False, "msg": "다른 창이 앞으로 와서 멈췄어요. 대화는 열어 뒀어요."}
    _click_composer(hwnd)
    time.sleep(0.25)
    old = _clip_set(text)
    _combo(0x11, 0x56)   # Ctrl+V
    time.sleep(0.5)
    if send and _fg_is_claude():
        _key(0x0D)
        _key(0x0D, True)
    time.sleep(0.4)
    if old is not None:
        try:
            _clip_set(old)
        except Exception:
            pass
    return {"ok": True, "sent": bool(send)}


def deliver_later(session_id, text, delay=1.2):
    """답이 화면에 먼저 뜨도록 조금 있다가 보낸다."""
    def run():
        time.sleep(delay)
        send = config.load().get("work_auto_enter", True)
        try:
            r = deliver(session_id, text, send=send)
            config.log(f"작업 보내기: {session_id} {'완료' if r.get('ok') else r.get('msg')}")
        except Exception as e:
            config.log(f"작업 보내기 실패: {e}")
    threading.Thread(target=run, daemon=True).start()


def remember(session_id, text):
    config.log(f"작업 보내기: {session_id} ← {text[:80]}")
