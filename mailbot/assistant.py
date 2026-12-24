"""비서 점검: 새 메일 색인 → 우선순위 매기기 → 회의 일정 등록 → 알림.

작업 스케줄러가 30분마다 `app.py check` 로 부른다.
"""
import base64
import datetime
import os
import re
from contextlib import closing
import subprocess
import time

from . import ai, archive, config, index, outlook

TRIAGE_DAYS = 14   # 답장 챙기기(2~14일)를 위해 2주치 중요도 판단 (처음 켰을 때 며칠 치 메일까지 판단할지)
BATCH = 15
TRIAGE_TRIES = 3   # AI 답에서 이만큼 빠지면 더 묻지 않고 '직접 확인'으로 둔다
GAVE_UP_REASON = "AI가 판단하지 못함 — 직접 확인"
CHANGE_REASON = "회의 변경·취소 가능성 — 달력 확인"
MEETING_CHECK_REASON = "회의 안내 — 날짜·시각 직접 확인"
CHECK_REASONS = (GAVE_UP_REASON, CHANGE_REASON, MEETING_CHECK_REASON)   # 위젯 '직접 확인' 목록에 보이는 이유


TOAST_PS = (
    "[Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, ContentType = WindowsRuntime] > $null;"
    "[Windows.Data.Xml.Dom.XmlDocument, Windows.Data.Xml.Dom.XmlDocument, ContentType = WindowsRuntime] > $null;"
    "$a = [System.Security.SecurityElement]::Escape([string]$env:MOA_TOAST_TITLE);"
    "$b = [System.Security.SecurityElement]::Escape([string]$env:MOA_TOAST_TEXT);"
    "$d = New-Object Windows.Data.Xml.Dom.XmlDocument;"
    "$d.LoadXml('<toast><visual><binding template=\"ToastGeneric\"><text>' + $a + '</text><text>' + $b + '</text></binding></visual></toast>');"
    "$t = New-Object Windows.UI.Notifications.ToastNotification $d;"
    "[Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier("
    "'{1AC14E77-02E7-4E5D-B744-2EB1AE5198B7}\\WindowsPowerShell\\v1.0\\powershell.exe').Show($t)"
)


def toast(title, message):
    """윈도우 알림 (오른쪽 아래).

    알림 글(메일 제목·보낸 사람 이름 등)은 남이 정하는 글이다. 명령문 안에 끼워 넣으면 따옴표(’ 같은 것도 포함)로
    빠져나와 명령으로 실행될 수 있으므로, 명령문은 늘 같은 글로 두고 알림 글은 환경 변수로만 넘긴다."""
    def clean(s):      # 환경 변수·XML 에 못 넣는 제어 문자는 빼고 길이를 줄인다
        return re.sub(r"[\x00-\x1f\x7f\ufffe\uffff]", " ", str(s or ""))[:300]
    enc = base64.b64encode(TOAST_PS.encode("utf-16-le")).decode()
    try:
        subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-EncodedCommand", enc],
                       env={**os.environ, "MOA_TOAST_TITLE": clean(title), "MOA_TOAST_TEXT": clean(message)},
                       capture_output=True, timeout=30, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except Exception:
        pass


def _valid_dt(s):
    try:
        return datetime.datetime.strptime(s.strip()[:16], "%Y-%m-%d %H:%M")
    except Exception:
        return None


def add_meeting(con, app, mail, mt):
    """회의 정보를 아웃룩 일정에 넣는다. 이미 넣었으면 건너뛴다."""
    cfg = config.load()
    start = _valid_dt(mt.get("start") or "")
    if not start or start < datetime.datetime.now() - datetime.timedelta(hours=1):
        return None
    end = _valid_dt(mt.get("end") or "") or start + datetime.timedelta(hours=1)
    if end <= start:
        end = start + datetime.timedelta(hours=1)
    if con.execute("SELECT 1 FROM meetings WHERE msgid=?", (mail["msgid"],)).fetchone():
        return None
    title = (mt.get("title") or mail["subject"] or "회의").strip()
    loc = (mt.get("location") or "").strip()
    # 변경·취소 및 재안내는 기존 일정을 임의로 바꾸거나 하나 더 만들지 않는다.
    notice = (mail["subject"] or "") + " " + title + " " + (mail["body"] or "")[:500]
    review = bool(re.search(r"변경|취소|연기|재안내|정정|재공지|cancel[l]?ed|reschedul|postpon|updated invitation",
                            notice, re.I))
    review = review or bool(con.execute(
        "SELECT 1 FROM meetings WHERE title=? AND start=? AND status!='dismissed'",
        (title, start.strftime("%Y-%m-%d %H:%M"))).fetchone())
    auto = bool(cfg["meeting_auto_add"]) and not review
    status = "review" if review else "suggested"
    # 아웃룩에 넣기 '전에' 먼저 적어 둔다: 넣은 직후 프로그램이 멈춰도 다시 돌 때 두 번 넣지 않게.
    cur = con.execute("INSERT OR IGNORE INTO meetings(msgid, mail_id, title, start, end, location, status, created) VALUES(?,?,?,?,?,?,?,?)",
                      (mail["msgid"], mail["id"], title, start.strftime("%Y-%m-%d %H:%M"), end.strftime("%Y-%m-%d %H:%M"),
                       loc, "adding" if auto else status, time.strftime("%Y-%m-%d %H:%M")))
    con.commit()
    if not cur.rowcount:
        return None
    if auto:
        body = (f"모아가 아래 메일을 보고 자동으로 넣은 일정입니다. 내용을 꼭 확인하세요.\n\n"
                f"보낸사람: {mail['sender_name']} <{mail['sender_email']}>\n받은 시각: {mail['received']}\n제목: {mail['subject']}\n\n"
                + (mail["body"] or "")[:3000])
        try:
            outlook.create_appointment(app, "[모아] " + title, start.strftime("%Y-%m-%d %H:%M"),
                                       end.strftime("%Y-%m-%d %H:%M"), loc, body, cfg["meeting_reminder_minutes"])
            status = "added"
        except Exception:
            status = "uncertain"
            config.log("일정 저장 결과 불명 — 아웃룩 확인 필요")
        con.execute("UPDATE meetings SET status=? WHERE msgid=?", (status, mail["msgid"]))
        con.commit()
    return {"title": title, "start": start, "location": loc, "status": status}


def add_suggested_meeting(meeting_id, action="add"):
    """중복 클릭을 막고 중단·오류 건은 아웃룩 대조 후 사용자가 처리한다."""
    cfg = config.load()
    with closing(index.db()) as con:
        m = con.execute("SELECT * FROM meetings WHERE id=?", (meeting_id,)).fetchone()
        if not m or m["status"] not in ("suggested", "adding", "review", "uncertain"):
            return False
        if action == "dismiss":
            with con:
                return bool(con.execute("UPDATE meetings SET status='dismissed' WHERE id=? AND status=?",
                                        (meeting_id, m["status"])).rowcount)
        if action != "add" or m["status"] != "suggested":
            return False
        mail = con.execute("SELECT * FROM mails WHERE id=? AND msgid=?", (m["mail_id"], m["msgid"])).fetchone()
        if not mail:
            return False
        app, _ = outlook.connect()
        with con:
            if not con.execute("UPDATE meetings SET status='adding' WHERE id=? AND status='suggested'",
                               (meeting_id,)).rowcount:
                return False
        body = "모아가 메일을 보고 넣은 일정입니다.\n\n" + (mail["body"] or "")[:3000]
        try:
            outlook.create_appointment(app, "[모아] " + m["title"], m["start"], m["end"], m["location"], body, cfg["meeting_reminder_minutes"])
            status = "added"
        except Exception:
            status = "uncertain"
        with con:
            con.execute("UPDATE meetings SET status=? WHERE id=? AND status='adding'", (status, meeting_id))
        return status == "added"


def meeting_notice(status):
    return {"added": "일정에 넣었어요", "suggested": "일정에 넣을까요?"}.get(status, "아웃룩 일정과 대조해 주세요")


def triage_pending(progress=None, days=TRIAGE_DAYS):
    with closing(index.db()) as con:
        return _triage(con, progress, days)


def _triage(con, progress, days):
    """아직 판단하지 않은 최근 받은 메일에 우선순위를 매기고 회의를 찾는다."""
    since = (datetime.datetime.now() - datetime.timedelta(days=days)).strftime("%Y-%m-%d %H:%M:%S")
    pending = [dict(r) for r in con.execute(
        "SELECT * FROM mails WHERE triaged=0 AND folder_kind='inbox' AND received >= ? ORDER BY received DESC LIMIT 90", (since,))]
    if not pending:
        return {"triaged": 0, "urgent": [], "meetings": [], "missed": [], "gave_up": []}
    app, ns = outlook.connect()
    urgent, meetings, missed, gave_up = [], [], [], []
    done = asked = 0
    for i in range(0, len(pending), BATCH):
        batch = pending[i:i + BATCH]
        if progress:
            progress(f"AI가 새 메일 {asked + 1}~{asked + len(batch)}통을 읽는 중…")
        asked += len(batch)
        try:
            result = ai.triage(batch)
        except ai.AIError as e:   # AI 자체가 안 됨 (연결·한도·시간 초과): 횟수를 세지 않고 다음 점검 때 다시
            config.log(f"우선순위 판단 실패: {e}")
            break
        except ValueError:   # AI 는 답했는데 읽을 수 없는 답: 빈 답으로 보고 횟수를 센다 (같은 묶음을 끝없이 다시 묻지 않게)
            config.log(f"우선순위 판단: AI 답을 읽지 못함 ({len(batch)}통)")
            result = []
        except Exception as e:
            config.log(f"우선순위 판단 실패: {e}")
            break
        by_id = {m["id"]: m for m in batch}
        answered = set()
        for r in result if isinstance(result, list) else []:
            try:
                raw = str(r.get("id"))
                if not raw.isdecimal():
                    continue
                mid = int(raw)
            except Exception:
                continue
            mail = by_id.get(mid)
            if not mail or mid in answered:   # 요청하지 않은 번호·같은 번호 두 번은 무시
                continue
            pr = r.get("priority")
            if isinstance(pr, str) and pr.strip() in ("1", "2", "3"):   # "2"처럼 따옴표로 와도 받는다
                pr = int(pr.strip())
            mt = r.get("meeting")
            if type(pr) is not int or pr not in (1, 2, 3):
                continue
            answered.add(mid)
            reason = str(r.get("reason") or "")[:60]
            if mt is not None and (not isinstance(mt, dict) or not _valid_dt(mt.get("start") or "")
                                   or any(mt.get(k) is not None and not isinstance(mt[k], str)
                                          for k in ("title", "location", "end"))):
                # 중요도는 맞게 왔는데 회의 시각만 못 읽은 경우: 분류는 살리고 일정은 사람이 확인
                mt = None
                r = {**r, "meeting": None}
                reason = MEETING_CHECK_REASON
            subject = mail["subject"] or ""
            if mt is None and re.search(r"회의|미팅|일정|meeting|invitation", subject, re.I) and re.search(
                    r"취소|변경|연기|정정|cancel|reschedul|postpon", subject, re.I):
                reason = CHANGE_REASON
            if not con.execute("UPDATE mails SET priority=?, priority_reason=?, triaged=1 "
                               "WHERE id=? AND msgid=? AND triaged=0",
                               (pr, reason, mid, mail["msgid"])).rowcount:
                continue
            done += 1
            if pr == 1:
                urgent.append(mail)
            if r.get("meeting"):
                try:
                    got = add_meeting(con, app, mail, r["meeting"])
                    if got:
                        meetings.append(got)
                except Exception:
                    con.execute("UPDATE mails SET priority_reason=? WHERE id=?", (GAVE_UP_REASON, mid))
                    config.log("일정 확인 실패 — 직접 확인 필요")
        # AI 가 빠뜨린 메일: 다음 점검 때 그 메일만 다시 묻는다. 계속 빠지면 놓치지 않게 '직접 확인'으로.
        # 호출 예외와 달리 빈 응답도 횟수를 센다. 한 통만 남은 경우도 무한 반복하지 않는다.
        if not answered:
            config.log(f"우선순위 판단: AI 답에서 메일을 하나도 못 읽음 ({len(batch)}통)")
        for m in batch:
            if m["id"] in answered:
                continue
            if not con.execute("UPDATE mails SET triage_tries=triage_tries+1 "
                               "WHERE id=? AND msgid=? AND triaged=0 AND triage_tries=?",
                               (m["id"], m["msgid"], m["triage_tries"])).rowcount:
                continue
            tries = (m.get("triage_tries") or 0) + 1
            if tries >= TRIAGE_TRIES:
                con.execute("UPDATE mails SET triaged=1, triage_tries=?, priority=?, priority_reason=? WHERE id=?",
                            (tries, 2 if m.get("to_me") else 3, GAVE_UP_REASON, m["id"]))
                gave_up.append(m["id"])
            else:
                missed.append(m["id"])
        con.commit()
    if missed or gave_up:
        config.log(f"우선순위 판단: AI가 빠뜨린 메일 {len(missed)}통은 다음에 다시, {len(gave_up)}통은 '직접 확인'으로 표시")
    return {"triaged": done, "urgent": urgent, "meetings": meetings, "missed": missed, "gave_up": gave_up}


def check(progress=None, notify=True):
    """자동 점검 (작업 스케줄러가 1시간마다).
    - 새 메일 색인 (AI 안 씀)
    - 서버 용량이 기준(기본 80%)을 넘으면 자동 정리 + 알림
    - 설정에서 켠 경우에만 AI 우선순위·회의 일정
    """
    cfg = config.load()
    out = {}
    r = index.scan(progress)
    out["scan"] = r["message"]
    try:
        from . import contacts
        contacts.build()
        contacts.sync_outlook()
    except Exception as e:
        config.log(f"주소록 갱신 실패: {e}")
    con = index.db()
    first_run = index.meta_get(con, "last_check") is None
    con.close()
    if cfg.get("auto_triage") and ai.available():
        t = triage_pending(progress)
        out["triaged"] = t["triaged"]
        try:   # 분류 탭 + 내 말투 답장 초안 미리 써 두기
            from . import smart
            out["classified"] = smart.classify_pending(progress, limit=300)
            out["drafts"] = smart.draft_pending(progress)
        except Exception as e:
            config.log(f"분류·초안 실패: {e}")
        if notify and not first_run:
            if cfg["notify_urgent"] and t["urgent"]:
                names = ", ".join(f"{m['sender_name']}: {m['subject'][:25]}" for m in t["urgent"][:3])
                toast(f"긴급 메일 {len(t['urgent'])}통", names)
            for m in t["meetings"]:
                what = meeting_notice(m["status"])
                toast(f"회의 소집 메일 · {what}", f"{m['title']} — {m['start']:%m월 %d일 %H:%M}" + (f" · {m['location']}" if m["location"] else ""))
    try:
        u = archive.server_usage()
        out["usage"] = u["percent"]
        if cfg.get("auto_archive") and u["percent"] >= cfg.get("auto_archive_percent", 80):
            res = archive.run(progress)
            index.scan()
            out["archived"] = res["moved"]
            u2 = archive.server_usage()
            if notify:
                toast("모아가 서버 메일을 정리했어요",
                      f"용량 {u['percent']:.0f}% → {u2['percent']:.0f}% · {res['moved']}통을 PC 보관 파일로 옮겼어요.")
        elif notify and u["percent"] >= cfg["warn_percent"]:
            con = index.db()
            today = time.strftime("%Y-%m-%d")
            if index.meta_get(con, "usage_warned") != today:      # 하루 한 번만
                index.meta_set(con, "usage_warned", today)
                toast("회사 메일 용량이 차고 있어요",
                      f"서버 메일 약 {u['used_mb']:.0f}MB / {cfg['quota_mb']}MB ({u['percent']:.0f}%). 모아에게 '메일 정리해줘'라고 말해 주세요.")
            con.close()
    except Exception as e:
        config.log(f"용량 확인 실패: {e}")
    con = index.db()
    index.meta_set(con, "last_check", time.strftime("%Y-%m-%d %H:%M:%S"))
    con.close()
    config.log("점검: " + str(out))
    return out


def brief(days=7):
    """비서 브리핑 화면용 데이터."""
    con = index.db()
    since = (datetime.datetime.now() - datetime.timedelta(days=days)).strftime("%Y-%m-%d %H:%M:%S")
    rows = [dict(r) for r in con.execute(
        "SELECT id, subject, sender_name, received, priority, priority_reason, has_attach, to_me FROM mails "
        "WHERE folder_kind='inbox' AND received >= ? ORDER BY received DESC", (since,))]
    now = (datetime.datetime.now() - datetime.timedelta(hours=1)).strftime("%Y-%m-%d %H:%M")
    meetings = [dict(r) for r in con.execute("SELECT * FROM meetings WHERE start >= ? ORDER BY start", (now,))]
    con.close()
    return {"mails": rows, "meetings": meetings, "ai": ai.available()}
