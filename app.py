"""AI 비서 '모아' 실행 파일.

  pythonw app.py           모아 위젯 켜기 (기본, 바탕화면 아이콘이 이것)
  python app.py serve      브라우저로 메일 화면 열기
  python app.py install    바탕화면 아이콘 만들기 (+ --startup 이면 윈도우 켤 때 같이 켜기)
  python app.py index      메일 색인만
  python app.py check      점검 (색인 + 우선순위 + 회의 일정 + 알림)
  python app.py archive    보관 미리보기 (옮기지 않음)
  python app.py archive --run   실제로 PC 보관 파일로 옮기기
  python app.py schedule on|off|status   자동 실행 켜기/끄기
"""
import json
import os
import re
import subprocess
import sys
import threading
import traceback
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from mailbot import ai, archive, assistant, chat, config, index, morning, outlook  # noqa: E402

APP_DIR = os.path.dirname(os.path.abspath(__file__))
WEB_DIR = os.path.join(APP_DIR, "web")
MAX_BODY = 64 * 1024 * 1024   # 요청 한 번의 크기 한도 (올리는 파일은 30MB까지)
SCRIPT = os.path.abspath(__file__)
TASK_CHECK = r"Moa\Check"
TASK_MORNING = r"Moa\Morning"
OLD_TASKS = [r"MailBot\Check", r"MailBot\MonthlyArchive"]

if sys.stdout is not None:
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass


# ───────────────────────── 자동 실행(작업 스케줄러) ─────────────────────────

def pythonw():
    p = os.path.join(os.path.dirname(sys.executable), "pythonw.exe")
    return p if os.path.exists(p) else sys.executable


def _schtasks(args):
    p = subprocess.run(["schtasks"] + args, capture_output=True, text=True, encoding="mbcs", errors="replace",
                       creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    return p.returncode, (p.stdout + p.stderr).strip()


def schedule(action):
    if action == "on":
        tr_check = f'"{pythonw()}" "{SCRIPT}" check'
        for old in OLD_TASKS:   # 예전 이름(메일비서 시절) 작업 정리
            _schtasks(["/Delete", "/F", "/TN", old])
        r1 = _schtasks(["/Create", "/F", "/TN", TASK_CHECK, "/SC", "HOURLY", "/MO", "1", "/TR", tr_check])
        mt = config.load().get("morning_time", "07:00")
        r2 = _schtasks(["/Create", "/F", "/TN", TASK_MORNING, "/SC", "DAILY", "/ST", mt, "/TR", f'"{pythonw()}" "{SCRIPT}" morning'])
        ok = r1[0] == 0 and r2[0] == 0
        if ok:   # 노트북 배터리일 때도 돌고, 놓친 작업은 PC가 켜지면 바로 하도록
            for name, limit in (("Check", 30), ("Morning", 120)):
                subprocess.run(["powershell", "-NoProfile", "-Command",
                                "$s = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -StartWhenAvailable "
                                f"-ExecutionTimeLimit (New-TimeSpan -Minutes {limit}); Set-ScheduledTask -TaskPath '\\Moa\\' -TaskName '{name}' -Settings $s"],
                               capture_output=True, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        config.log(f"자동 실행 켜기: {'성공' if ok else r1[1]}")
        return {"ok": ok, "message": f"자동 실행을 켰습니다 (1시간마다 점검, 매일 {mt} 아침 브리핑)." if ok else r1[1] + " / " + r2[1]}
    if action == "off":
        for t in [TASK_CHECK, TASK_MORNING] + OLD_TASKS:
            _schtasks(["/Delete", "/F", "/TN", t])
        config.log("자동 실행 끄기")
        return {"ok": True, "message": "자동 실행을 껐습니다."}
    return {"check": _schtasks(["/Query", "/TN", TASK_CHECK])[0] == 0}


# ───────────────────────── 백그라운드 작업 ─────────────────────────

JOB = {"name": None, "running": False, "progress": "", "result": None, "error": None}
JOB_LOCK = threading.Lock()


def _log_chat(b, source, r, files=None):
    """대화 기록 남기기 (실패해도 대답은 그대로)."""
    try:
        from mailbot import chatlog
        chatlog.add(str(b.get("conv") or ""), source, str(b.get("message") or ""), str((r or {}).get("reply") or ""), files)
    except Exception as e:
        config.log(f"대화 기록 실패: {e}")
    try:   # 대화에서 오래 쓸 사실·선호가 나왔으면 뒤에서 알아서 기억
        from mailbot import memory
        memory.learn_async(str(b.get("message") or ""), str((r or {}).get("reply") or ""))
    except Exception:
        pass


def start_job(name, fn):
    with JOB_LOCK:
        if JOB["running"]:
            return False
        JOB.update(name=name, running=True, progress="시작하는 중…", result=None, error=None)

    def progress(msg):
        JOB["progress"] = msg

    def runner():
        try:
            outlook.connect()
            JOB["result"] = fn(progress)
        except Exception as e:
            JOB["error"] = str(e)
            config.log(f"{name} 실패: {e}\n{traceback.format_exc()}")
        finally:
            JOB["running"] = False

    threading.Thread(target=runner, daemon=True).start()
    return True


USAGE_CACHE = {"t": 0, "v": None}


def usage(force=False):
    import time
    if force or USAGE_CACHE["v"] is None or time.time() - USAGE_CACHE["t"] > 300:
        outlook.connect()
        USAGE_CACHE["v"] = archive.server_usage()
        USAGE_CACHE["t"] = time.time()
    return USAGE_CACHE["v"]


# ───────────────────────── AI 검색 ─────────────────────────

def ask(question):
    cond = ai.parse_query(question)
    kw = [k for k in (cond.get("keywords") or []) if k]
    anyk = [k for k in (cond.get("any_keywords") or []) if k]
    base = dict(sender=cond.get("sender"), recipient=cond.get("recipient"), date_from=cond.get("date_from"),
                date_to=cond.get("date_to"), has_attach=cond.get("has_attachment"), folder=cond.get("folder"))
    q = " ".join(f'"{k}"' for k in kw)
    res = index.search(q=q, any_terms=anyk, **base)
    relaxed = []
    if res["total"] == 0 and kw:
        res = index.search(q="", any_terms=kw + anyk, **base)
        relaxed.append("핵심 단어 중 하나만 있어도 찾도록 넓혔습니다")
    if res["total"] == 0 and (base["date_from"] or base["date_to"]):
        base2 = dict(base, date_from=None, date_to=None)
        res = index.search(q="", any_terms=kw + anyk, **base2)
        relaxed.append("기간 조건을 뺐습니다")
    if res["total"] == 0 and (base["sender"] or base["recipient"]):
        res = index.search(q="", any_terms=kw + anyk, date_from=base["date_from"], date_to=base["date_to"])
        relaxed.append("사람 조건을 뺐습니다")
    out = {"conditions": cond, "relaxed": relaxed, **res}
    if res["results"]:
        try:
            a = ai.answer(question, res["results"])
            out["answer"] = a.get("answer")
            best = [int(i) for i in (a.get("best_ids") or []) if str(i).isdigit()]
            out["best_ids"] = best
            order = {mid: n for n, mid in enumerate(best)}
            res["results"].sort(key=lambda r: (order.get(r["id"], 999)))
        except Exception as e:
            out["answer"] = None
            out["answer_error"] = str(e)
    return out


# ───────────────────────── 화면 서버 ─────────────────────────

class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _send(self, code, body, ctype="application/json; charset=utf-8"):
        data = body if isinstance(body, bytes) else json.dumps(body, ensure_ascii=False, default=str).encode("utf-8")
        if isinstance(body, bytes) and ctype.startswith("text/"):   # 화면 파일은 설정한 색(밝게·어둡게)으로
            data = config.themed(data)
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def end_headers(self):
        # 다른 사이트가 모아 화면을 자기 페이지 안에 숨겨 띄우지 못하게, 파일 종류를 멋대로 바꿔 읽지 못하게.
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Content-Security-Policy", "frame-ancestors 'none'")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        super().end_headers()

    def _body(self):
        n = int(self.headers.get("Content-Length") or 0)
        if not 0 <= n <= MAX_BODY:
            raise ValueError("요청이 너무 커요.")
        return json.loads(self.rfile.read(n) or b"{}") if n else {}

    def do_GET(self):
        u = urlparse(self.path)
        q = {k: v[0] for k, v in parse_qs(u.query).items()}
        if not Handler._local_only(self):   # (시험에서는 self 가 가짜 객체일 수 있다)
            return self._send(403, {"error": "모아에서 다시 열어 주세요."})
        try:
            if u.path == "/trips":
                with open(os.path.join(WEB_DIR, "trips.html"), "rb") as f:
                    return self._send(200, f.read(), "text/html; charset=utf-8")
            if u.path == "/setup":
                with open(os.path.join(WEB_DIR, "setup.html"), "rb") as f:
                    return self._send(200, f.read(), "text/html; charset=utf-8")
            if u.path == "/api/setup":
                return self._send(200, setup_info())
            if u.path == "/api/update":
                from mailbot import update
                return self._send(200, update.check() if q.get("check") else update.status())
            if u.path == "/widget":
                with open(os.path.join(WEB_DIR, "widget.html"), "rb") as f:
                    return self._send(200, f.read(), "text/html; charset=utf-8")
            if u.path.startswith("/assets/"):
                name = os.path.basename(u.path)
                fp = os.path.join(APP_DIR, "assets", name)
                if os.path.exists(fp):
                    ctype = {"svg": "image/svg+xml", "png": "image/png", "ico": "image/x-icon"}.get(name.rsplit(".", 1)[-1], "application/octet-stream")
                    with open(fp, "rb") as f:
                        return self._send(200, f.read(), ctype)
            if u.path == "/library_search.js":
                with open(os.path.join(WEB_DIR, "library_search.js"), "rb") as f:
                    return self._send(200, f.read(), "text/javascript; charset=utf-8")
            if u.path == "/accounts.js":
                with open(os.path.join(WEB_DIR, "accounts.js"), "rb") as f:
                    return self._send(200, f.read(), "text/javascript; charset=utf-8")
            if u.path == "/drop.js":
                with open(os.path.join(WEB_DIR, "drop.js"), "rb") as f:
                    return self._send(200, f.read(), "text/javascript; charset=utf-8")
            if u.path in ("/tasks.css","/arcade.css"):
                with open(os.path.join(WEB_DIR, u.path[1:]), "rb") as f:
                    return self._send(200, f.read(), "text/css; charset=utf-8")
            if u.path in ("/look.js", "/shop.json", "/translate.js", "/tasks.js", "/mailtext.js"):
                with open(os.path.join(WEB_DIR, u.path[1:]), "rb") as f:
                    return self._send(200, f.read(), "text/javascript; charset=utf-8" if u.path.endswith(".js") else "application/json; charset=utf-8")
            if u.path == "/api/game":
                from mailbot import game
                return self._send(200, game.get())
            if u.path == "/api/game/look":     # 입은 모습만 (출석 도장은 위젯에서만)
                from mailbot import game
                return self._send(200, {"equip": game._load().get("equip", {})})
            if u.path == "/play.js":
                with open(os.path.join(WEB_DIR, "play.js"), "rb") as f:
                    return self._send(200, f.read(), "text/javascript; charset=utf-8")
            if u.path == "/brief":
                with open(os.path.join(WEB_DIR, "brief.html"), "rb") as f:
                    return self._send(200, f.read(), "text/html; charset=utf-8")
            if u.path == "/meeting":
                with open(os.path.join(WEB_DIR, "meeting.html"), "rb") as f:
                    return self._send(200, f.read(), "text/html; charset=utf-8")
            if u.path == "/api/voice/state":
                from mailbot import voice
                return self._send(200, voice.state())
            if u.path == "/api/progress":   # 생각 단계 진행 상황 (위젯이 기다리며 물어봄)
                from mailbot import agent
                return self._send(200, {"steps": agent.progress(q.get("rid", ""))})
            if u.path == "/api/chats":
                from mailbot import chatlog
                if q.get("id"):
                    return self._send(200, chatlog.get(q["id"]) or {})
                return self._send(200, {"results": chatlog.list_(q.get("q", ""))})
            if u.path == "/api/meeting/state":
                from mailbot import meeting
                return self._send(200, meeting.state(q.get("id") or None, int(q.get("since") or 0)))
            if u.path == "/api/meeting/list":
                from mailbot import meeting
                return self._send(200, {"results": meeting.list_meetings()})
            if u.path == "/api/meeting/model":   # 받아쓰기 모델이 깔려 있는지, 내려받는 중이면 얼마나 받았는지
                from mailbot import meeting
                return self._send(200, meeting.model_status())
            if u.path == "/api/contacts":
                from mailbot import contacts
                if not q.get("q", "").strip():   # 검색어 없이 열면 전체 둘러보기
                    return self._send(200, {"results": contacts.listing(q.get("sort", "freq")), "all": True})
                return self._send(200, {"results": contacts.find(q.get("q", ""), 30)})
            if u.path == "/api/morning":
                outlook.connect()
                return self._send(200, {"brief": morning.get(), "news": morning.news_list()})
            if u.path == "/api/day":
                from mailbot import daybrief
                return self._send(200, daybrief.build())
            if u.path == "/api/widget":
                if not ready():   # 처음 설정 전: 아웃룩을 켜지 않는다
                    cfg = config.load()
                    return self._send(200, {"setup": True, "name": cfg.get("assistant_name", "모아"), "on_top": bool(cfg.get("widget_on_top"))})
                outlook.connect()
                return self._send(200, chat.widget_info())
            if u.path in ("/", "/index.html"):
                with open(os.path.join(WEB_DIR, "index.html"), "rb") as f:
                    return self._send(200, f.read(), "text/html; charset=utf-8")
            if u.path == "/api/status":
                return self._send(200, {"stats": index.stats(), "job": dict(JOB), "ai": ai.available(),
                                        "schedule": schedule("status"), "startup": startup()["on"]})
            if u.path == "/api/usage":
                return self._send(200, usage(q.get("force") == "1"))
            if u.path == "/api/search":
                return self._send(200, index.search(
                    q=q.get("q", ""), sender=q.get("sender") or None, date_from=q.get("from") or None,
                    date_to=q.get("to") or None, has_attach=q.get("attach") == "1", folder=q.get("folder") or None,
                    location=q.get("loc") or None, limit=min(int(q.get("limit") or 200), 2000)))
            if u.path == "/api/attach":
                from mailbot import attach
                return self._send(200, attach.listing(int(q["id"])))
            if u.path == "/api/mail":
                m = index.get_mail(int(q["id"]))
                return self._send(200, m or {})
            if u.path == "/api/greeting":
                outlook.connect()
                return self._send(200, chat.greeting())
            if u.path == "/api/brief":
                return self._send(200, assistant.brief())
            if u.path == "/api/settings":
                from mailbot import signature
                return self._send(200, {**config.load(), "_signatures": signature.names()})
            if u.path == "/api/log":
                lines = []
                if os.path.exists(config.LOG_PATH):
                    with open(config.LOG_PATH, encoding="utf-8") as f:
                        lines = f.read().splitlines()[-40:]
                return self._send(200, {"lines": lines[::-1]})
            return self._send(404, {"error": "없음"})
        except Exception as e:
            config.log(f"화면 요청 오류 {u.path}: {traceback.format_exc()}")
            return self._send(500, {"error": str(e)})

    def _local_only(self):
        """다른 사이트가 이 PC의 모아에게 몰래 시키지 못하게: 주소(Host)와 출처(Origin)가 모아 자신일 때만."""
        h = getattr(self, "headers", None)
        port = getattr(getattr(self, "server", None), "server_port", None)
        if h is None or not port:
            return True
        ok = {f"127.0.0.1:{port}", f"localhost:{port}"}
        host, origin = h.get("Host"), h.get("Origin")
        # 브라우저는 요청이 어디서 시작됐는지(Sec-Fetch-Site)를 알려 준다. 다른 사이트의 그림 태그·링크·숨은 창에서 온 것은
        # 읽기 요청이라도 받지 않는다 (same-origin: 모아 화면 / none: 사용자가 직접 연 것).
        site = h.get("Sec-Fetch-Site")
        return ((not isinstance(host, str) or host in ok) and (not isinstance(origin, str) or origin in {"http://" + x for x in ok})
                and (not isinstance(site, str) or site.lower() in ("same-origin", "none")))

    def do_POST(self):
        u = urlparse(self.path)
        if not Handler._local_only(self):   # (시험에서는 self 가 가짜 객체일 수 있다)
            return self._send(403, {"error": "모아에서 다시 열어 주세요."})
        try:
            if u.path == "/api/launch":   # 창을 열 때 받은 한 번짜리 표 {k} → 그 창이 할 일 {ask} / {start}
                from mailbot import safe_open
                return self._send(200, safe_open.launch_take(self._body().get("k")))
            if u.path == "/api/library-search":
                host = "127.0.0.1:" + str(self.server.server_port)
                if (self.headers.get("Host") != host or self.headers.get("Origin") != "http://" + host
                        or self.headers.get_content_type() != "application/json"
                        or not 0 < int(self.headers.get("Content-Length",0)) <= 16384):
                    return self._send(403, {"error":"모아 메일 창에서 열어 주세요."})
                from mailbot import library_search
                try:
                    result = library_search.handle(self._body())
                except ValueError as e:
                    return self._send(400, {"error":str(e) if re.search("[가-힣]", str(e)) else "검색 조건을 확인하세요."})
                except Exception as e:
                    config.log("자료 검색 요청 실패 "+type(e).__name__)
                    return self._send(500, {"error":"자료를 열지 못했어요. 폴더 접근 권한과 파일 상태를 확인하세요."})
                return self._send(200, result)
            if u.path == "/api/accounts":
                host = "127.0.0.1:" + str(self.server.server_port)
                if (self.headers.get("Host") != host or self.headers.get("Origin") != "http://" + host
                        or self.headers.get_content_type() != "application/json"
                        or not 0 < int(self.headers.get("Content-Length", 0)) <= 1024 * 1024):
                    return self._send(403, {"error":"모아 위젯에서 열어 주세요."})
                from mailbot import accounts
                try:
                    return self._send(200, accounts.handle(self._body()))
                except (TypeError, ValueError, KeyError, AttributeError) as e:
                    config.log(f"거래처 이력 요청 실패: {type(e).__name__}")
                    return self._send(400, {"error":"거래처와 프로젝트를 다시 확인해 주세요."})
            if u.path == "/api/trips":
                host = "127.0.0.1:" + str(self.server.server_port)
                if (self.headers.get("Host") != host or self.headers.get("Origin") != "http://" + host
                        or self.headers.get("X-Moa-Trip") != "1"):
                    return self._send(403, {"error":"모아에서 다시 열어 주세요."})
                if not 0 < int(self.headers.get("Content-Length", 0)) <= 29 * 1024 * 1024:
                    return self._send(413, {"error":"파일은 한 개당 20MB까지 가능해요."})
                from mailbot import trips
                request = None
                try:
                    request = self._body()
                    if request["action"] == "open":
                        webbrowser.open("http://" + host + "/trips")
                        return self._send(200, {"ok":True})
                    result = trips.handle(request)
                except ai.UsageLimitError as e:
                    return self._send(429, {"error": str(e)})
                except ai.AIError:
                    return self._send(502, {"error":"Claude 연결과 AI 설정을 확인해 주세요."})
                except ValueError as e:
                    return self._send(400, {"error":str(e) if re.search("[가-힣]", str(e)) else "날짜와 파일 형식을 확인해 주세요."})
                except (OSError, TypeError, KeyError, AttributeError) as e:
                    config.log(f"출장 보관함 요청 실패({request.get('action') if isinstance(request, dict) else '?'}): {type(e).__name__}")
                    return self._send(400, {"error":"파일이나 입력값을 확인해 주세요."})
                return self._send(200, result)
            if u.path == "/api/update":   # 한 번 클릭 업데이트 (모아 화면에서 누른 것만)
                host = "127.0.0.1:" + str(self.server.server_port)
                if self.headers.get("Host") != host or self.headers.get("Origin") != "http://" + host:
                    return self._send(403, {"error": "모아에서 다시 열어 주세요."})
                from mailbot import meeting, update
                if (self._body() or {}).get("action") != "apply":
                    return self._send(200, update.check(force=True))
                if meeting.state().get("active"):
                    return self._send(200, {**update.status(), "error": "회의 녹음 중에는 업데이트하지 않아요. 녹음을 끝낸 뒤 눌러 주세요."})
                return self._send(200, update.start(after=restart))
            if u.path in ("/api/setup", "/api/setup/outlook", "/api/setup/claude", "/api/setup/claude-status", "/api/setup/claude-login"):
                host = "127.0.0.1:" + str(self.server.server_port)
                if self.headers.get("Host") != host or self.headers.get("Origin") != "http://" + host:
                    return self._send(403, {"error": "모아에서 다시 열어 주세요."})
                if u.path == "/api/setup/outlook":
                    return self._send(200, setup_outlook())
                if u.path == "/api/setup/claude":
                    return self._send(200, setup_claude(str(self._body().get("tier") or "")))
                if u.path == "/api/setup/claude-status":
                    return self._send(200, claude_status())
                if u.path == "/api/setup/claude-login":
                    return self._send(200, claude_login())
                return self._send(200, setup_save(self._body()))
            b = self._body()
            if u.path == "/api/tasks":
                from mailbot import tasks
                import sqlite3
                try:
                    return self._send(200, tasks.handle(b))
                except sqlite3.IntegrityError:
                    return self._send(409, {"error":"같은 이름의 프로젝트가 있어요."})
                except (TypeError, ValueError, KeyError, AttributeError):
                    return self._send(400, {"error":"입력값과 날짜를 확인해 주세요."})
            if u.path == "/api/preflight":
                from mailbot import preflight
                mail = index.get_mail(int(b["id"]))
                if not mail:
                    return self._send(404, {"error":"메일을 찾지 못했어요."})
                return self._send(200, preflight.inspect(mail, b.get("draft") or ""))
            if u.path == "/api/index":
                ok = start_job("색인", lambda p: index.scan(p))
                return self._send(200, {"started": ok})
            if u.path == "/api/check":
                ok = start_job("비서 점검", lambda p: assistant.check(p, notify=False))
                return self._send(200, {"started": ok})
            if u.path == "/api/archive/preview":
                outlook.connect()
                return self._send(200, archive.preview())
            if u.path == "/api/archive/run":
                def job(p):
                    r = archive.run(p)
                    USAGE_CACHE["v"] = None
                    return r
                return self._send(200, {"started": start_job("보관", job)})
            if u.path == "/api/upload":   # 끌어다 놓은 파일 {name, data(base64)}
                from mailbot import files
                try:
                    return self._send(200, {"ok": True, "file": files.save(str(b.get("name") or "file"), b.get("data") or "")})
                except Exception as e:
                    return self._send(200, {"ok": False, "msg": str(e)})
            if u.path in ("/api/chat", "/api/assist"):   # "…기억해" / "기억 목록" / "2번 잊어"
                from mailbot import memory
                mr = memory.handle(b.get("message", ""))
                if mr:
                    _log_chat(b, "mail" if u.path == "/api/chat" else "widget", mr)
                    return self._send(200, {"target": "chat", **mr})
            if u.path in ("/api/chat", "/api/assist") and not b.get("files") and b.get("ctx_files"):
                from mailbot import files   # 앞서 준 파일에 대해 이어 묻는 말이면 그 파일을 다시 붙인다
                if files.about_files(b.get("message", "")):
                    b["files"] = b["ctx_files"]
            if u.path in ("/api/chat", "/api/assist") and b.get("files"):   # 파일 주고 묻기
                from mailbot import files
                try:
                    r = files.ask(b.get("message", ""), [str(x) for x in b["files"]][:6], b.get("history") or [])
                except ai.UsageLimitError as e:
                    r = ai.limit_reply(e)
                except Exception as e:
                    r = {"reply": f"파일을 읽다가 문제가 생겼어요: {e}"}
                _log_chat(b, "mail" if u.path == "/api/chat" else "widget", r, b.get("file_names"))
                return self._send(200, {"target": "chat", **r})
            if u.path == "/api/translate":
                mid = b.get("id")
                mail = index.get_mail(mid) if type(mid) is int and mid > 0 else None
                if not mail:
                    return self._send(404, {"error": "메일을 찾지 못했어요."})
                try:
                    return self._send(200, ai.translate_mail(mail))
                except ai.UsageLimitError as e:
                    return self._send(429, {"error": str(e)})
                except ai.AIError:
                    return self._send(502, {"error": "번역하지 못했어요. AI 설정을 확인하고 다시 눌러 주세요."})
            if u.path == "/api/chat":
                outlook.connect()
                try:
                    r = chat.handle(b.get("message", ""), b.get("history") or [], b.get("context") or {}, b.get("rid"))
                except ai.UsageLimitError as e:
                    r = ai.limit_reply(e)
                except ai.AIError as e:
                    r = {"reply": f"죄송해요, AI 연결에 문제가 있어요: {e}\n\n단어 한두 개로 말씀하시면 AI 없이 바로 찾아 드릴게요."}
                _log_chat(b, "mail", r)
                return self._send(200, r)
            if u.path == "/api/assist":
                outlook.connect()
                try:
                    r = chat.route(b.get("message", ""), b.get("history") or [], b.get("rid"))
                except ai.UsageLimitError as e:
                    r = {"target": "chat", **ai.limit_reply(e)}
                except ai.AIError as e:
                    r = {"target": "chat", "reply": f"AI 연결에 문제가 있어요: {e}"}
                if r.get("target") != "mail":
                    _log_chat(b, "widget", r)
                return self._send(200, r)
            if u.path in ("/api/voice/start", "/api/voice/stop"):   # 🎤 말로 시키기
                from mailbot import voice
                return self._send(200, voice.start() if u.path.endswith("start") else voice.stop())
            if u.path == "/api/chats/delete":
                from mailbot import chatlog
                return self._send(200, {"ok": chatlog.delete(str(b.get("id") or ""))})
            if u.path.startswith("/api/game/"):
                from mailbot import game
                act = u.path.rsplit("/", 1)[-1]
                if act == "draw":
                    return self._send(200, game.draw(b.get("count"), b.get("previous")))
                if act == "earn":
                    return self._send(200, game.earn(b.get("reason", ""), b.get("amount", 0)))
                if act == "buy":
                    return self._send(200, game.buy(b.get("id", "")))
                if act == "equip":
                    return self._send(200, game.equip(b.get("slot", ""), b.get("id")))
            if u.path == "/api/play/word":   # 끝말잇기 (AI)
                return self._send(200, chat.word_chain(b.get("word", ""), b.get("used", [])))
            if u.path == "/api/open/mail":   # 메일 창 열기 (바로가기·점검용)
                from mailbot import desktop
                desktop.Api().open_mail(mail_id=b.get("id"))
                return self._send(200, {"ok": True})
            if u.path == "/api/widget/mode":   # 위젯 접기/펴기 (바로가기·점검용)
                from mailbot import desktop
                w = desktop.STATE.get("widget")
                if w is not None:
                    w.evaluate_js("collapse()" if b.get("mini") else "expand()")
                return self._send(200, {"ok": w is not None})
            if u.path == "/api/show":
                try:
                    from mailbot import desktop
                    desktop.show_widget()
                except Exception:
                    pass
                return self._send(200, {"ok": True})
            if u.path == "/api/followup":
                chat.followup_mark(int(b["id"]), b.get("done", True))
                return self._send(200, {"ok": True})
            if u.path == "/api/morning/generate":
                return self._send(200, {"started": start_job("아침 브리핑", lambda p: morning.generate(wait=False, progress=p, force=True))})
            if u.path == "/api/news/open":
                from mailbot import safe_open
                path = os.path.abspath(str(b.get("path") or ""))
                if safe_open.inside(path, morning.NEWS_DIR) and os.path.isfile(path):
                    safe_open.open_file(path)
                    return self._send(200, {"ok": True})
                return self._send(400, {"error": "열 수 없는 파일"})
            if u.path in ("/api/work/send", "/api/work/open"):   # {session, text}
                from mailbot import work
                sid = str(b.get("session") or "")
                if sid not in work.load_notes().get("sessions", {}):
                    return self._send(400, {"ok": False, "msg": "모르는 작업 대화예요."})
                if u.path == "/api/work/open":
                    work.open_session(sid)
                    return self._send(200, {"ok": True})
                work.deliver_later(sid, str(b.get("text") or "")[:20000], delay=0.3)
                return self._send(200, {"ok": True})
            if u.path == "/api/meeting/add":
                return self._send(200, {"ok": assistant.add_suggested_meeting(int(b["id"]), b.get("action", "add"))})
            if u.path.startswith("/api/meeting/"):
                from mailbot import meeting
                act = u.path.rsplit("/", 1)[-1]
                mid = str(b.get("id") or "")
                if act == "start":
                    return self._send(200, meeting.start(str(b.get("title") or "")[:200], str(b.get("attendees") or "")[:500],
                                                         b.get("system_audio", True) is not False))
                if act in ("pause", "resume", "stop"):
                    return self._send(200, meeting.control(act))
                if act == "model":   # {action: install | asked}
                    return self._send(200, meeting.model_install() if b.get("action") == "install" else meeting.model_asked())
                if act == "upload":   # 회의 자료 올리기 {id, name, data(base64)}
                    try:
                        return self._send(200, {"ok": True, **meeting.add_material(mid, str(b.get("name") or ""), b.get("data"))})
                    except ValueError as e:
                        return self._send(200, {"ok": False, "msg": str(e)})
                if act == "material":   # 올린 자료 열기 {id, name}
                    try:
                        p = meeting.material_path(mid, b.get("name"))
                    except ValueError as e:
                        return self._send(200, {"ok": False, "msg": str(e)})
                    from mailbot import safe_open
                    if not safe_open.open_file(p):      # 실행되는 종류는 열지 않고 폴더만 보여 준다.
                        return self._send(200, {"ok": True, "blocked": True, "msg": safe_open.BLOCKED_MSG})
                    return self._send(200, {"ok": True})
                if act == "meta":
                    return self._send(200, meeting.save_meta(mid, b.get("title"), b.get("attendees")))
                if act == "notes":
                    return self._send(200, {"ok": meeting.save_notes(mid, b.get("lines") or [])})
                if act == "minutes":
                    if b.get("text") is not None:
                        return self._send(200, {"ok": meeting.save_minutes(mid, str(b["text"]))})
                    try:
                        return self._send(200, {"ok": True, "text": meeting.rewrite_minutes(mid, str(b.get("note") or "")[:500])})
                    except Exception as e:
                        return self._send(200, {"ok": False, "msg": str(e)})
                if act == "docx":
                    p = meeting.docx_path(mid)   # 손으로 고친 Word 는 덮어쓰지 않고 그 파일을 연다
                    try:
                        os.startfile(p)
                    except OSError:   # .docx 를 열 프로그램이 없는 PC
                        return self._send(200, {"ok": False, "msg": "Word 파일은 만들었지만 열 프로그램이 없어요."})
                    return self._send(200, {"ok": True, "path": p})
                if act == "mail":
                    return self._send(200, {"ok": meeting.to_mail(mid)})
                if act == "folder":
                    os.startfile(meeting._dir(mid))
                    return self._send(200, {"ok": True})
                if act == "open":   # 회의 창 열기 (위젯·대화에서)
                    from mailbot import desktop
                    desktop.Api().open_meeting(bool(b.get("autostart", True)))
                    return self._send(200, {"ok": True})
                return self._send(404, {"ok": False})
            if u.path == "/api/draft":   # {id, action: regen|drop, note}
                from mailbot import smart
                mid = int(b.get("id") or 0)
                mail = index.get_mail(mid)
                if not mail:
                    return self._send(404, {"ok": False, "msg": "메일을 찾지 못했어요."})
                if b.get("action") == "drop":
                    smart.drop_draft(mid)
                    return self._send(200, {"ok": True})
                try:
                    text = smart.make_draft(mail, str(b.get("note") or "")[:500])
                    smart.save_draft(mid, text)
                    return self._send(200, {"ok": True, "draft": text})
                except Exception as e:
                    return self._send(200, {"ok": False, "msg": str(e)})
            if u.path == "/api/smart/run":   # 분류 + 말투 + 초안을 지금 바로
                from mailbot import smart
                def job(p):
                    smart.style(force=bool(b.get("style")))
                    c = smart.classify_pending(p)
                    d = smart.draft_pending(p)
                    return f"분류 {c}통 · 초안 {d}통"
                return self._send(200, {"started": start_job("메일 정리", job)})
            if u.path == "/api/work/refresh":
                from mailbot import work
                return self._send(200, {"started": start_job("작업 노트", lambda p: work.refresh(p) and "작업 노트 새로 읽음")})
            if u.path == "/api/upload/open":   # 모아가 만든(채운) 파일 열기 {path, folder}
                from mailbot import files, safe_open
                path = os.path.abspath(str(b.get("path") or ""))
                if (safe_open.inside(path, files.ROOT) or safe_open.inside(path, files.OUT_ROOT)) and os.path.exists(path):
                    if b.get("folder"):
                        import subprocess
                        subprocess.Popen(["explorer", "/select,", path])
                    elif os.path.isdir(path):
                        os.startfile(path)
                    elif not safe_open.open_file(path):
                        return self._send(200, {"ok": True, "blocked": True, "msg": safe_open.BLOCKED_MSG})
                    return self._send(200, {"ok": True})
                return self._send(400, {"error": "열 수 없는 파일"})
            if u.path == "/api/folder/open":
                from mailbot import safe_open
                path = os.path.abspath(str(b.get("path") or ""))
                if safe_open.inside(path, chat.COLLECT_ROOT) and os.path.isdir(path):
                    os.startfile(path)
                    return self._send(200, {"ok": True})
                return self._send(400, {"error": "열 수 없는 폴더"})
            if u.path == "/api/event/undo":
                outlook.connect()
                return self._send(200, {"ok": chat.undo_event(b["id"])})
            if u.path == "/api/startup":
                return self._send(200, startup(b.get("on")))
            if u.path == "/api/reply":
                if b.get("reviewed") is not True:
                    return self._send(400, {"error":"답장 내용을 먼저 확인해 주세요."})
                chat.open_reply(b["id"], b.get("draft", ""))
                return self._send(200, {"ok": True})
            if u.path == "/api/ask":
                return self._send(200, ask(b.get("question", "")))
            if u.path == "/api/attach":   # {id, idx, action: open|save|all}
                from mailbot import attach
                act = b.get("action", "open")
                try:
                    if act == "all":
                        return self._send(200, attach.save_all(int(b["id"])))
                    if act == "save":
                        return self._send(200, attach.save_file(int(b["id"]), int(b["idx"])))
                    return self._send(200, attach.open_file(int(b["id"]), int(b["idx"])))
                except Exception as e:
                    config.log(f"첨부파일 {act} 실패: {e}")
                    return self._send(200, {"ok": False, "msg": f"첨부파일을 꺼내지 못했어요: {str(e)[:120]}"})
            if u.path == "/api/open":
                outlook_app, ns = outlook.connect()
                m = index.get_mail(int(b["id"]))
                outlook.open_item(ns, m["entry_id"], m["store_id"])
                return self._send(200, {"ok": True})
            if u.path == "/api/ai/lower":   # 한도에 걸렸을 때 "가볍게(Sonnet)로 바꾸기" 버튼
                return self._send(200, ai.lower_models())
            if u.path == "/api/settings":   # 설정 화면에 있는 것만, 값이 말이 될 때만 저장한다
                try:
                    before = config.theme()
                    saved = config.save(config.page_settings(b))
                except ValueError as e:
                    return self._send(400, {"error": str(e)})
                if config.theme(saved) != before:      # 화면 색을 바꿨으면 위젯도 새 색으로 다시 그린다
                    try:
                        from mailbot import desktop
                        desktop.retheme()
                    except Exception as e:
                        config.log(f"화면 색 바꾸기: 위젯 새로 그리기 실패 ({e})")
                return self._send(200, saved)
            if u.path == "/api/schedule":
                return self._send(200, schedule(b.get("action", "status")))
            return self._send(404, {"error": "없음"})
        except Exception as e:
            config.log(f"화면 요청 오류 {u.path}: {traceback.format_exc()}")
            return self._send(500, {"error": str(e)})


# ───────────────────────── 처음 설정 ─────────────────────────

SETUP_KEYS = ("user_name", "user_company", "user_title", "user_field")
SETUP_OPTIONS = ("auto_triage", "auto_archive", "meeting_auto_add", "auto_drafts", "outlook_contacts_sync", "morning_enabled")


def ready():
    """처음 설정을 마쳤는지. 마치기 전에는 메일함을 읽지도 건드리지도 않는다."""
    return bool(config.load().get("setup_done"))


def outlook_installed():
    """설치형(클래식) 아웃룩이 있는지. 아웃룩을 켜지 않고 등록 정보만 본다."""
    import winreg
    try:
        winreg.CloseKey(winreg.OpenKey(winreg.HKEY_CLASSES_ROOT, r"Outlook.Application\CLSID"))
        return True
    except OSError:
        return False


def setup_info():
    cfg = config.load()
    return {"done": bool(cfg.get("setup_done")), "assistant_name": cfg.get("assistant_name", "모아"),
            "outlook": outlook_installed(), "claude": os.path.isfile(config.claude_exe(cfg)),
            "me": {**{k: cfg.get(k) or "" for k in SETUP_KEYS}, "user_terms": ", ".join(cfg.get("user_terms") or [])},
            "options": {k: bool(cfg.get(k)) for k in SETUP_OPTIONS},
            "startup": startup()["on"], "model": cfg.get("ai_model"),
            "tier": config.model_tier(cfg) if cfg.get("setup_done") else ""}    # 처음에는 비워 두어 직접 고르게 한다


def setup_outlook():
    """아웃룩에 실제로 연결해 보고, 연결된 계정 이름을 알려 준다 (메일은 읽지 않는다)."""
    if not outlook_installed():
        return {"ok": False, "msg": "이 PC에서 설치형 아웃룩(클래식)을 찾지 못했어요. 웹 아웃룩이나 '새 Outlook' 앱만으로는 쓸 수 없어요."}
    try:
        _, ns = outlook.connect()
        name = str(ns.CurrentUser.Name or "")
        n = ns.Accounts.Count
    except Exception as e:
        config.log(f"처음 설정: 아웃룩 연결 실패 ({type(e).__name__})")
        return {"ok": False, "msg": "아웃룩에 연결하지 못했어요. 아웃룩을 한 번 켜서 메일 계정이 보이는지 확인한 뒤 다시 눌러 주세요."}
    if not n:
        return {"ok": False, "msg": "아웃룩에 메일 계정이 없어요. 아웃룩에서 회사 메일 계정을 먼저 추가해 주세요."}
    return {"ok": True, "name": name, "msg": f"연결됐어요. 메일 계정 {n}개를 찾았어요."}


def setup_claude(tier=""):
    """Claude 구독으로 실제로 한 번 불러 본다. 고른 묶음의 모델이 안 되면 Sonnet 으로 다시 해 본다. 설정은 바꾸지 않는다."""
    cfg = config.load()
    if not os.path.isfile(config.claude_exe(cfg)):
        return {"ok": False, "need": "install", "msg": "Claude Code가 이 PC에 없어요. 먼저 설치해 주세요."}
    if not cfg.get("ai_enabled"):
        config.save({"ai_enabled": True})
    err = ""
    picked = config.MODEL_TIERS.get(tier)
    want = max(picked.values(), key=["sonnet", "opus"].index) if picked else (cfg.get("ai_model") if cfg.get("setup_done") else "") or "sonnet"
    for model in dict.fromkeys([want, "sonnet"]):
        try:
            ai.call("묻는 말에 한 단어로만 답한다.", "'확인'이라고만 답해.", timeout=120, model=model, effort="low", with_memory=False)
        except ai.AIError as e:
            err = str(e)
            continue
        if model != want:
            return {"ok": True, "model": model, "suggest": "light",
                    "msg": f"연결은 되는데 {want.capitalize()} 모델은 응답이 없었어요. 이 구독에서는 '가볍게'를 골라 주세요."}
        return {"ok": True, "model": model, "msg": f"연결됐어요. ({model.capitalize()} 모델 확인)"}
    login = any(k in err.lower() for k in ("login", "api key", "authentic", "credential", "not logged"))
    config.log("처음 설정: Claude 연결 실패")
    return {"ok": False, "need": "login",
            "msg": ("Claude에 로그인이 안 돼 있어요. 'Claude 로그인하기'를 눌러 로그인해 주세요."
                    if login else "Claude를 부르지 못했어요. 유료 구독(Pro 이상) 계정으로 로그인돼 있는지 확인해 주세요. 무료 계정으로는 안 돼요."),
            "detail": err[:200]}


CLAUDE_INSTALL_URL = "https://claude.com/claude-code"


def claude_status():
    """Claude Code 가 깔려 있는지, 로그인돼 있는지 빨리 본다 (AI 를 부르지 않는다).
    logged 가 None 이면 알 수 없음(예전 Claude Code) → 실제로 불러 보는 확인으로 넘어간다."""
    exe = config.claude_exe()
    if not os.path.isfile(exe):
        return {"installed": False, "logged": False, "plan": ""}
    try:
        p = subprocess.run([exe, "auth", "status"], capture_output=True, text=True, encoding="utf-8", errors="replace",
                           timeout=25, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        d = json.loads(p.stdout[p.stdout.index("{"):])
        return {"installed": True, "logged": bool(d.get("loggedIn")), "plan": str(d.get("subscriptionType") or "")[:20]}
    except Exception:
        return {"installed": True, "logged": None, "plan": ""}


def claude_login():
    """Claude 로그인 창을 대신 열어 준다. Claude Code 가 없으면 설치 안내 페이지를 연다."""
    exe = config.claude_exe()
    if not os.path.isfile(exe):
        webbrowser.open(CLAUDE_INSTALL_URL)
        return {"ok": True, "need": "install",
                "msg": "설치 안내 페이지를 열었어요. 안내대로 Claude Code를 설치한 뒤 이 화면에서 '연결 확인'을 눌러 주세요."}
    # 새 창에서 로그인(브라우저가 열림). 예전 Claude Code 라 auth 명령이 없으면 claude 를 그냥 띄운다.
    cmd = (f'cmd /c "title Claude 로그인 & "{exe}" auth login || "{exe}" & echo. & '
           f'echo 로그인이 끝났으면 이 창을 닫고 모아로 돌아가세요. & pause"')
    try:
        subprocess.Popen(cmd, creationflags=getattr(subprocess, "CREATE_NEW_CONSOLE", 0))
    except OSError as e:
        config.log(f"Claude 로그인 창 열기 실패 ({type(e).__name__})")
        return {"ok": False, "need": "login", "msg": "로그인 창을 열지 못했어요. 터미널에서 claude 를 실행해 로그인해 주세요."}
    return {"ok": True, "need": "login",
            "msg": "로그인 창을 열었어요. 브라우저에서 유료 구독 계정으로 로그인하면 여기서 자동으로 다시 확인해요."}


def setup_save(b):
    tier = b.get("tier") if b.get("tier") in config.MODEL_TIERS else ""
    first = not config.load().get("setup_done")
    if first and not tier:      # 요금제에 따라 부담이 크게 달라서, 처음에는 꼭 직접 고르게 한다
        return {"error": "AI 모델을 골라 주세요."}
    clean = lambda v, n: " ".join(str(v or "").split())[:n]
    up = {k: clean(b.get(k), 60) for k in SETUP_KEYS}
    terms = b.get("user_terms") or ""
    if isinstance(terms, str):
        terms = re.split(r"[,\n]", terms)
    up["user_terms"] = [t for t in (clean(t, 30) for t in terms) if t][:20]
    for k in SETUP_OPTIONS:
        if isinstance(b.get(k), bool):
            up[k] = b[k]
    if tier and (first or tier != config.model_tier()):   # 고르지 않았거나 그대로면 모델 설정은 건드리지 않는다
        up.update(config.MODEL_TIERS[tier])
    up["setup_done"] = True
    config.save(up)
    if isinstance(b.get("startup"), bool) and b["startup"] != startup()["on"]:   # 바꾼 경우에만 손댄다
        startup(b["startup"])
    return setup_info()


def make_server():
    port = config.load()["port"]
    try:
        return ThreadingHTTPServer(("127.0.0.1", port), Handler), port
    except OSError:
        return None, port


def serve(open_browser=True):
    RUN_MODE[0] = "serve"
    httpd, port = _wait_port() if "--after-update" in sys.argv else make_server()
    url = f"http://127.0.0.1:{port}/"
    if httpd is None:
        if open_browser:
            webbrowser.open(url)  # 이미 켜져 있음
        return
    if open_browser:
        threading.Timer(0.8, lambda: webbrowser.open(url)).start()
    print("메일 화면:", url, "(이 창을 닫으면 꺼집니다)")
    httpd.serve_forever()


def widget():
    """모아 위젯 켜기. 이미 켜져 있으면 그 위젯을 앞으로."""
    # 바탕화면 아이콘(pythonw)으로 켜면 출력할 곳이 없어 오류가 나면 조용히 꺼진다 → 파일로 받는다
    if sys.stderr is None or sys.stdout is None or "pythonw" in sys.executable.lower():
        os.makedirs(config.DATA_DIR, exist_ok=True)
        f = open(os.path.join(config.DATA_DIR, "console.log"), "a", encoding="utf-8", buffering=1)
        sys.stdout = sys.stderr = f
    httpd, port = _wait_port() if "--after-update" in sys.argv else make_server()
    if httpd is None:
        import urllib.request
        try:
            urllib.request.urlopen(urllib.request.Request(f"http://127.0.0.1:{port}/api/show", data=b"{}", method="POST"), timeout=5)
        except Exception:
            pass
        return
    threading.Thread(target=httpd.serve_forever, daemon=True).start()

    def work_loop():   # 작업 노트: 켜고 1분 뒤, 그 뒤로 2시간마다 바뀐 대화만 다시 읽기
        import time as _t
        from mailbot import work
        _t.sleep(60)
        while True:
            try:
                if ready():
                    work.refresh()
            except Exception as e:
                config.log(f"작업 노트 실패: {e}")
            _t.sleep(2 * 3600)
    threading.Thread(target=work_loop, daemon=True).start()

    def profile_loop():   # 메일에서 '내 업무' 정리: 켜고 3분 뒤, 그 뒤로 1시간마다 확인해 하루 한 번
        import time as _t
        from mailbot import profile
        _t.sleep(180)
        while True:
            try:
                if ready():
                    profile.refresh()
            except Exception as e:
                config.log(f"내 업무 정리 실패: {e}")
            _t.sleep(3600)
    threading.Thread(target=profile_loop, daemon=True).start()
    from mailbot import desktop
    desktop.run(port)
    httpd.shutdown()


RUN_MODE = ["widget"]   # 어떻게 켰는지 (업데이트 뒤 같은 방식으로 다시 켠다)


def _wait_port():
    """업데이트 뒤 다시 켤 때: 예전 모아가 꺼져 자리가 날 때까지 (길게 30초) 기다린다."""
    import time as _t
    for _ in range(60):
        httpd, port = make_server()
        if httpd is not None:
            return httpd, port
        _t.sleep(0.5)
    return make_server()


def restart():
    """업데이트 뒤: 새 모아를 띄워 두고(예전 것이 꺼지길 기다림) 지금 모아를 끈다."""
    flags = getattr(subprocess, "DETACHED_PROCESS", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
    extra = ["serve", "--no-browser"] if RUN_MODE[0] == "serve" else ["widget"]
    subprocess.Popen([pythonw(), SCRIPT] + extra + ["--after-update"], cwd=APP_DIR, creationflags=flags, close_fds=True)
    if RUN_MODE[0] == "widget":
        try:
            from mailbot import desktop
            desktop.Api().quit()
        except Exception as e:
            config.log(f"업데이트 뒤 끄기 실패: {e}")
    threading.Timer(4.0 if RUN_MODE[0] == "widget" else 1.0, lambda: os._exit(0)).start()   # 창이 안 닫혀도 끝낸다


# ───────────────────────── 바로가기 ─────────────────────────

def _shortcut(lnk_path):
    # 경로·이름은 명령문에 끼워 넣지 않고 환경 변수로만 넘긴다 (경로나 비서 이름에 따옴표가 있어도 명령이 깨지거나 끼어들지 않게).
    ico = os.path.join(APP_DIR, "assets", "moa.ico")
    ps = ("$s=(New-Object -ComObject WScript.Shell).CreateShortcut($env:MOA_LNK);"
          "$s.TargetPath=$env:MOA_TARGET;$s.Arguments=('\"' + $env:MOA_SCRIPT + '\"');$s.WorkingDirectory=$env:MOA_DIR;"
          "$s.IconLocation=($env:MOA_ICO + ',0');$s.Description='AI 비서 모아';$s.Save()")
    env = {**os.environ, "MOA_LNK": lnk_path, "MOA_TARGET": pythonw(), "MOA_SCRIPT": SCRIPT, "MOA_DIR": APP_DIR, "MOA_ICO": ico}
    r = subprocess.run(["powershell", "-NoProfile", "-Command", ps], capture_output=True, text=True, env=env,
                       creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    return r.returncode == 0 and os.path.isfile(lnk_path)   # 정말 생겼는지까지 본다


def _startup_dir():
    return os.path.join(os.environ["APPDATA"], r"Microsoft\Windows\Start Menu\Programs\Startup")


def _startup_lnk():
    name = config.load().get("assistant_name", "모아")
    return os.path.join(_startup_dir(), f"{name}.lnk")


def _startup_mine():
    """시작프로그램 폴더에서 이 폴더의 모아를 가리키는 바로가기 전부 (비서 이름을 바꾸기 전 이름으로 남은 것도 찾는다)."""
    folder = os.path.dirname(_startup_lnk())
    try:
        names = os.listdir(folder)
    except OSError:
        return []
    return [p for p in (os.path.join(folder, n) for n in sorted(names) if n.lower().endswith(".lnk")) if _lnk_is_mine(p)]


def desktop_dir():
    """진짜 바탕화면 폴더. OneDrive 백업을 켠 PC 는 %USERPROFILE%\\Desktop 이 아니라서 윈도우에 물어본다."""
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                            r"Software\Microsoft\Windows\CurrentVersion\Explorer\User Shell Folders") as k:
            p = os.path.expandvars(str(winreg.QueryValueEx(k, "Desktop")[0]))
        if os.path.isdir(p):
            return p
    except OSError:
        pass
    return os.path.join(os.environ["USERPROFILE"], "Desktop")


def _lnk_is_mine(lnk):
    """그 바로가기가 이 폴더의 모아를 가리키나 (PC에 모아가 두 벌 있을 때 남의 것을 건드리지 않게)."""
    try:
        with open(lnk, "rb") as f:
            raw = f.read()
    except OSError:
        return False
    me = SCRIPT.lower()   # 바로가기 속 글자는 UTF-16 (홀수 자리에서 시작할 수도 있음) 이거나 예전 방식(ANSI)
    return any(me in raw[i:].decode(enc, "ignore").lower() for enc, i in (("utf-16-le", 0), ("utf-16-le", 1), ("mbcs", 0)))


def startup(on=None):
    """윈도우 켤 때 모아 같이 켜기. 다른 폴더의 모아가 등록돼 있으면 '꺼짐'으로 보고, 끌 때도 지우지 않는다."""
    lnk = _startup_lnk()
    mine = _startup_mine()
    if on is True and not mine:
        _shortcut(lnk)
    elif on is False:
        for p in mine:      # 옛 이름으로 남은 것까지 지운다 (안 그러면 꺼도 계속 켜진다)
            try:
                os.remove(p)
            except OSError as e:
                config.log(f"시작프로그램 바로가기 지우기 실패 ({type(e).__name__})")
    elif len(mine) == 1 and os.path.normcase(mine[0]) != os.path.normcase(lnk) and not os.path.exists(lnk):
        try:                # 비서 이름을 바꿨으면 바로가기 이름도 맞춘다
            os.rename(mine[0], lnk)
        except OSError:
            pass
    return {"on": bool(_startup_mine())}


def install(with_startup=False):
    name = config.load().get("assistant_name", "모아")
    lnk = os.path.join(desktop_dir(), f"{name}.lnk")
    ok = _shortcut(lnk)
    if with_startup:
        startup(True)
    return ok, lnk


def main():
    args = sys.argv[1:] or ["widget"]
    cmd = args[0]
    if cmd in ("morning", "index", "check", "archive") and not ready():
        print("처음 설정을 먼저 마쳐 주세요. 모아를 켜면 설정 화면이 열립니다.")
        return
    if cmd == "widget":
        widget()
    elif cmd == "morning":
        b = morning.generate(wait="--now" not in args, progress=print, force="--force" in args)
        print((b or {}).get("content") or "오늘은 만들 차례가 아니에요 (설정·요일·시각 확인).")
    elif cmd == "install":
        ok, lnk = install("--startup" in args)
        print(("바탕화면 아이콘을 만들었습니다: " if ok else "아이콘 만들기 실패: ") + lnk)
        if not ok:
            sys.exit(1)      # 설치 스크립트가 알 수 있게
    elif cmd == "serve":
        serve("--no-browser" not in args)
    elif cmd == "index":
        print(index.scan(print)["message"])
    elif cmd == "check":
        print(json.dumps(assistant.check(print), ensure_ascii=False, default=str))
    elif cmd == "archive":
        if "--run" in args:
            r = archive.run(print)
            print(r["message"])
            try:
                index.scan()
                assistant.toast("모아 · 메일 보관 완료", r["message"])
            except Exception:
                pass
        else:
            p = archive.preview()
            print(f"{p['cutoff']} 이전 메일 {p['count']}통 ({p['mb']}MB) → {p['pst_path']}")
            for g in p["groups"]:
                print(f"  {g['dest']}: {g['count']}통 {g['mb']}MB")
    elif cmd == "schedule":
        print(schedule(args[1] if len(args) > 1 else "status"))
    else:
        print(__doc__)


if __name__ == "__main__":
    main()
