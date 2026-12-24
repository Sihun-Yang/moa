"""보낸 메일에서 약속과 회신 대기를 찾아 보관한다. 외부 호출 없음."""
from contextlib import closing
from datetime import date, timedelta
import re
import sqlite3
import threading
import time
from pathlib import Path

from . import ai, config, followup, index

SCHEMA = """
CREATE TABLE IF NOT EXISTS moa_jobs(
 id INTEGER PRIMARY KEY, source TEXT NOT NULL, kind TEXT NOT NULL, line TEXT NOT NULL,
 due TEXT, state TEXT DEFAULT 'new', evidence TEXT, evidence_by TEXT, UNIQUE(source,kind,line));
CREATE TABLE IF NOT EXISTS moa_seen(source TEXT PRIMARY KEY);
CREATE TABLE IF NOT EXISTS moa_unrelated(job INTEGER, msgid TEXT, PRIMARY KEY(job,msgid));
CREATE TABLE IF NOT EXISTS moa_projects(
 id INTEGER PRIMARY KEY, name TEXT NOT NULL UNIQUE, keyword TEXT NOT NULL,
 note TEXT, updated TEXT);
"""
PROMISE = re.compile(r"(?:드리|하|보내|올리)(?:겠습니다|도록\s*하겠습니다)|(?:드릴|보낼|할)\s*예정|(?:드릴게요|보낼게요|할게요)|\b(?:i|we)(?:['’]ll| will)\s+(?:send|share|provide|submit|deliver|reply|review|confirm|follow up)\b", re.I)
REQUEST = re.compile(r"(?:회신|답변|견적|제출|전달|공유|확인|송부|검토|답장|발송|안내|연락|제공|자료|일정|견적서).{0,32}(?:부탁|요청\s*(?:드립|드려|드리오니|합니다|하오니|하니)|바랍니다|주시|주세요|주십|가능할까요)|(?:보내|알려|회신해|확인해)\s*주(?:세요|시|십)|\b(?:please|could you|can you|would you)\s+(?:kindly\s+)?(?:send|share|reply|provide|confirm|advise|review|let me know)\b", re.I)
AUTO = re.compile(r"자동\s*(?:회신|응답)|부재중|out of office|auto(?:matic)?[ -]?(?:reply|response)|undeliverable|delivery status notification|수신\s*확인", re.I)
# (Claude 검수) 실제 보낸 메일에서 오탐이 많던 맺음 인사·조건부 구절.
# "추가 문의사항이 있으시면 연락 부탁드립니다", "말씀해 주시면 반영하겠습니다", "양해 부탁드립니다"는 할 일이 아니다.
COURTESY = re.compile(r"양해|이해\s*부탁|있으시면|있을\s*경우|있다면|필요하시면|필요하실\s*경우|궁금하신|주시면|주신다면|하시면")
CLAUSE = re.compile(r"[^,.!?]*(?:있으시면|있을\s*경우|있다면|필요하시면|필요하실\s*경우|궁금하신|주시면(?!\s*감사)|주신다면)[^.!?]*")
REPLY_MARK = re.compile(r"\s*(?:re|aw|sv|回复|答复|回覆|회신|답장|답변)\s*[:：]", re.I)
DAY = timedelta(days=1)
_lock = threading.Lock()
_last = {}


# (Claude) "지난 금요일 회의에서", "오늘 통화한", "12.17에서", "1.5에" 같은 말은 기한이 아니다.
PAST = r"(?:에서|에?\s*(?:회의|미팅|통화|말씀\s*드린|말씀하신|받은|보내\s*주신|진행한|논의|방문|있었던|했던|드린))"
DUE_END = r"(?:까지|이내|내로|내에|이전|전까지|중으로|중에(?!서))"


def _ymd(y, mo, d, sent):
    year = int(y) if y else sent.year
    try:
        got = date(year if year >= 100 else year+2000, int(mo), int(d))
    except ValueError:
        if y or (int(mo), int(d)) != (2, 29):
            return None
        got = None
    if y:
        return got
    return guess_year(int(mo), int(d), sent) or got


def guess_year(mo, d, base):
    """연도를 안 쓴 날짜: 보낸 날에서 가장 그럴듯한 해. 12월에 쓴 '2월 10일'은 다음 해, 1월에 쓴 '12월 28일'은 지난해."""
    base = base.date() if hasattr(base, "date") else base
    best = None
    for year in (base.year, base.year + 1, base.year - 1):
        try:
            c = date(year, mo, d)
        except ValueError:
            continue
        gap = (c - base).days
        if -60 <= gap <= 300:   # 두 달 전까지는 '지난 기한', 그보다 더 전이면 다음 해로 본다
            return c
        if best is None:
            best = c
    return best


def deadline(line, sent):
    wd = r"(?:\s*\(\s*[월화수목금토일](?:요일)?\s*\))?"
    # '12월 18일(금)까지', '12월 18일에' (월·일을 적은 꼴은 '에'도 기한)
    m = re.search(r"(?<!\d)(?:(\d{2}|\d{4})년\s*)?(\d{1,2})월\s*(\d{1,2})일" + wd + r"\s*(?:" + DUE_END + r"|중|에(?!서))", line)
    if m:
        return _ymd(m[1], m[2], m[3], sent)
    # '12/21까지', '12.21(월)에' — 숫자만 쓴 꼴은 소수와 헷갈리니 '까지' 류나 요일이 붙어야 한다
    m = re.search(r"(?<![\d.])(?:(\d{2}|\d{4})[./-]\s*)?(\d{1,2})[./-]\s*(\d{1,2})(?![\d.])(?:(\s*\(\s*[월화수목금토일](?:요일)?\s*\))\s*(?:" + DUE_END + r"|중|에(?!서))?|\s*" + DUE_END + ")", line)
    if m:
        return _ymd(m[1], m[2], m[3], sent)
    m = re.search(r"(지난\s*주|저번\s*주|전주|지난|저번)?\s*(다음\s*주|차주|이번\s*주|금주)?\s*([월화수목금토일])요일(.{0,8})", line)
    if m and not m[1] and not re.match(r"\s*" + PAST, m[4]):
        delta = "월화수목금토일".index(m[3]) - sent.weekday()
        if m[2]:
            delta += 7 if m[2].startswith(("다음", "차")) else 0
        return sent + DAY * (delta if m[2] else delta % 7)
    for i, pat in enumerate(("오늘|금일|today", "내일|명일|tomorrow", "모레")):
        m = re.search(r"(?:" + pat + r")(.{0,8})", line, re.I)
        if m and not re.match(r"\s*" + PAST, m[1]):
            return sent + i*DAY


def detect(body, sent):
    head = ai.QUOTE_START.split((body or "")[:8000], maxsplit=1)[0]
    for line in re.split(r"[\r\n]+|(?<=[.!?])\s+", head):
        line = line.strip()[:500]
        if not line:
            continue
        due = deadline(line, sent)
        if (PROMISE.search(line) and not COURTESY.search(line)
                and not re.search(r"감사하겠습니다|(?:요청|부탁)\s*드리겠습니다|어렵겠습니다", line)):
            yield "promise", line, due
        core = CLAUSE.sub("", line)   # "검토 부탁드리며, 문의 있으시면 연락 부탁" → 앞 구절만 본다
        if REQUEST.search(core) and not re.search(r"양해|이해\s*부탁", core) and not re.search(r"(?:회신|답변|답장).{0,8}(?:불필요|필요\s*없|않으셔도)|참고만|참고 부탁|요청하신|요청드립니다만", line):
            yield "wait", line, due


def business_days(start, end):
    days = max(0, (end-start).days)
    return days//7*5 + sum((start.weekday()+i)%7 < 5 for i in range(1, days%7+1))


def scan(con, today):
    since = (today - 30*DAY).isoformat()
    rows = con.execute("""SELECT msgid,body,received,subject FROM mails m WHERE folder_kind='sent'
        AND received>=? AND NOT EXISTS(SELECT 1 FROM moa_seen WHERE source=m.msgid)""", (since,)).fetchall()
    for row in rows:
        if not row["msgid"] or AUTO.search(row["subject"] or ""):
            continue
        try:
            sent = date.fromisoformat(row["received"][:10])
        except ValueError:
            continue
        best = {}
        for kind, line, due in detect(row["body"], sent):
            if kind not in best or (due and not best[kind][1]):
                best[kind] = (line, due)
        for kind, (line, due) in best.items():
            if kind == "wait" and "promise" in best and best["promise"][0] == line:
                continue   # 같은 문장을 약속과 회신 대기로 두 번 올리지 않는다
            con.execute("INSERT OR IGNORE INTO moa_jobs(source,kind,line,due) VALUES(?,?,?,?)",
                        (row["msgid"], kind, line, due.isoformat() if due else ""))
        con.execute("INSERT OR IGNORE INTO moa_seen VALUES(?)", (row["msgid"],))
    # 아직 후보가 없거나, '다른 사람 답장'만 찾은 건은 다시 본다 (받는 사람이 직접 답하면 그쪽으로 바꿈).
    opened = con.execute("""SELECT j.id,j.kind,j.source,j.evidence,m.received,m.subject,m.recipients FROM moa_jobs j
        JOIN mails m ON m.msgid=j.source WHERE j.state IN ('new','active')
        AND (j.evidence IS NULL OR j.evidence_by IN ('other','similar'))""").fetchall()
    if not opened:
        return
    ignored = set(map(tuple, con.execute("SELECT job,msgid FROM moa_unrelated")))
    by_subject, children = {}, {}
    for r in con.execute("""SELECT msgid,received,subject,folder_kind,sender_name,sender_email,recipients,reply_to,refs
        FROM mails WHERE received>? AND folder_kind IN ('sent','inbox') ORDER BY received""",
                         (min(j["received"] for j in opened),)):
        if AUTO.search(r["subject"] or ""):
            continue
        key = followup.norm(r["subject"])
        if key:
            by_subject.setdefault(key, []).append(r)
        for parent in {r["reply_to"], *(r["refs"] or "").split()} - {None, ""}:
            children.setdefault(parent, []).append(r)

    def thread(msgid):
        """이 메일에 이어진 답장들 (제목을 바꿔 답해도 In-Reply-To·References로 이어짐)."""
        found, todo = {}, [msgid]
        while todo and len(found) < 200:
            for r in children.get(todo.pop(), []):
                if r["msgid"] not in found:
                    found[r["msgid"]] = r
                    todo.append(r["msgid"])
        return found

    def words(subject):
        return set(re.findall(r"[0-9a-z가-힣]{2,}", followup.PREFIX.sub("", subject or "").lower()))

    # 제목 비슷한 답장을 보려고 받은 메일은 전부 (같은 제목 묶음 밖에 있어도)
    inbox_all = [r for rows in by_subject.values() for r in rows if r["folder_kind"] == "inbox"]

    for job in opened:
        to = (job["recipients"] or "").split("; 참조:")[0]
        linked = thread(job["source"])
        pool = {r["msgid"]: r for r in by_subject.get(followup.norm(job["subject"]), [])}
        pool.update(linked)
        cands = sorted((r for r in pool.values() if r["received"] > job["received"]
                        and (job["id"], r["msgid"]) not in ignored), key=lambda r: r["received"])
        best = by = None
        if job["kind"] == "wait":
            inbox = [r for r in cands if r["folder_kind"] == "inbox"]
            direct = [r for r in inbox if to.strip() and followup._addressed_to(to, r["sender_name"], r["sender_email"])]
            # 받는 사람이 아닌 다른 담당자 답장: 답장 연결로 이어졌거나, 같은 제목에 RE:/回复: 같은 답장 표시가 있을 때만
            other = [r for r in inbox if r["msgid"] in linked or REPLY_MARK.match(r["subject"] or "")]
            # 제목을 바꿔 답한 경우: 받는 사람 본인이 30일 안에 보낸, 제목 낱말이 60% 이상 겹치는 메일
            # (회사 메일이 외부 발송 서버를 거쳐 보낸 메일의 메일 ID로는 답장을 이을 수 없을 때 대비)
            mine = words(job["subject"])
            limit = (date.fromisoformat(job["received"][:10]) + 30*DAY).isoformat()
            similar = [r for r in sorted(inbox_all, key=lambda r: r["received"])
                       if job["received"] < r["received"] <= limit and (job["id"], r["msgid"]) not in ignored
                       and mine and len(mine & words(r["subject"])) / len(mine | words(r["subject"])) >= .6
                       and to.strip() and followup._addressed_to(to, r["sender_name"], r["sender_email"])]
            if direct:
                best, by = direct[0], "to"
            elif similar:
                best, by = similar[0], "similar"
            elif other:
                best, by = other[0], "other"
        else:
            sent = [r for r in cands if r["folder_kind"] == "sent" and (r["msgid"] in linked or (
                to.strip() and to.casefold() == (r["recipients"] or "").split("; 참조:")[0].casefold()))]
            if sent:
                best, by = sent[0], "to"
        if best and best["msgid"] != job["evidence"]:
            con.execute("UPDATE moa_jobs SET evidence=?, evidence_by=? WHERE id=?", (best["msgid"], by, job["id"]))


def jobs(con, today):
    rows = con.execute("""SELECT j.id,j.kind,j.line,j.due,j.state,m.id mid,m.subject,m.received,
        m.recipients,e.id evidence,j.evidence_by FROM moa_jobs j LEFT JOIN mails m ON j.source=m.msgid
        LEFT JOIN mails e ON e.msgid=j.evidence ORDER BY j.id DESC""")
    result = []
    for row in rows:
        j = dict(row)
        age = business_days(date.fromisoformat(j["received"][:10]), today) if j["received"] else 0
        due = j["due"] or ""
        j["age"] = age
        j["urgent"] = bool(j["state"] in ("new","active") and
                           (due <= today.isoformat() if due else j["kind"] == "wait" and age >= 3))
        result.append(j)
    return sorted(result, key=lambda j: (not j["urgent"], j["due"] or "9999", not j["evidence"]))


def project(con, p):
    token = p["keyword"].lower()
    rows = con.execute("""SELECT id,subject,received,folder_kind,attach_names FROM mails
        WHERE instr(lower(subject),?) OR instr(lower(attach_names),?) ORDER BY received DESC LIMIT 50""",
                       (token, token))
    return {**dict(p), "mails": [dict(r) for r in rows]}


def change(con, b):
    op = b.get("op")
    if op == "state":
        if b["state"] not in ("active", "done", "skip"):
            raise ValueError
        con.execute("UPDATE moa_jobs SET state=? WHERE id=?", (b["state"], b["id"]))
    elif op == "unrelated":
        con.execute("""INSERT OR IGNORE INTO moa_unrelated SELECT j.id,j.evidence FROM moa_jobs j
            JOIN mails m ON m.msgid=j.evidence WHERE j.id=? AND m.id=?""", (b["id"], b["mid"]))
        con.execute("""UPDATE moa_jobs SET evidence=NULL,evidence_by=NULL WHERE id=? AND evidence IN
            (SELECT msgid FROM moa_unrelated WHERE job=?)""", (b["id"], b["id"]))
    elif op == "due":
        due = date.fromisoformat(b["due"]).isoformat() if b["due"] else ""
        con.execute("UPDATE moa_jobs SET due=?,state='active' WHERE id=?", (due, b["id"]))
    elif op == "add":
        m = con.execute("SELECT msgid FROM mails WHERE id=?", (b["mid"],)).fetchone()
        line = b["line"].strip()
        if not m or not line or len(line)>500 or b["kind"] not in ("promise","wait"):
            raise ValueError
        due = date.fromisoformat(b["due"]).isoformat() if b["due"] else ""
        con.execute("""INSERT INTO moa_jobs(source,kind,line,due,state) VALUES(?,?,?,?,'active')
            ON CONFLICT(source,kind,line) DO UPDATE SET due=excluded.due,state='active'""",
                    (m[0], b["kind"], line, due))
    elif op == "project":
        name, keyword, note = (b[k].strip() for k in ("name","keyword","note"))
        if not name or not keyword or len(name)>80 or len(keyword)>100 or len(note)>5000:
            raise ValueError
        if b.get("id"):
            con.execute("UPDATE moa_projects SET name=?,keyword=?,note=?,updated=datetime('now','localtime') WHERE id=?",
                        (name,keyword,note,b["id"]))
        else:
            con.execute("INSERT INTO moa_projects(name,keyword,note,updated) VALUES(?,?,?,datetime('now','localtime'))",
                        (name,keyword,note))
    elif op == "forget":
        con.execute("DELETE FROM moa_projects WHERE id=?", (b["id"],))
    elif op not in ("list","summary"):
        raise ValueError


def handle(b):
    today = date.today()
    with _lock, closing(index.db()) as con, con:
        con.executescript(SCHEMA)
        if "evidence_by" not in {r[1] for r in con.execute("PRAGMA table_info(moa_jobs)")}:
            con.execute("ALTER TABLE moa_jobs ADD COLUMN evidence_by TEXT")
        change(con, b)
        if b["op"] != "summary" or time.monotonic()-_last.get(config.DB_PATH, -1000)>110:
            scan(con, today)
            _last[config.DB_PATH] = time.monotonic()
        items = jobs(con, today)
        if b["op"] == "summary":
            return {"urgent":sum(j["urgent"] and not j["evidence"] for j in items),
                    "review":sum(bool(j["evidence"]) for j in items if j["state"] in ("new","active"))}
        return {"items":items, "today":today.isoformat(),
                "projects":[project(con,p) for p in con.execute("SELECT * FROM moa_projects ORDER BY updated DESC")]}


def report(a, ids=None):
    """생각 단계에서는 테이블을 만들거나 상태를 바꾸지 않는다."""
    q = (a.get("query") or "").strip().casefold()
    with closing(sqlite3.connect(Path(config.DB_PATH).resolve().as_uri()+"?mode=ro", uri=True)) as con:
        con.row_factory = sqlite3.Row
        if not con.execute("SELECT 1 FROM sqlite_master WHERE name='moa_jobs'").fetchone():
            return "업무판을 먼저 열어 주세요."
        lines, keywords, linked = [], [], set()
        for p in con.execute("SELECT * FROM moa_projects"):
            if q and q not in (p["name"]+" "+p["keyword"]+" "+p["note"]).casefold():
                continue
            lines.append(f"프로젝트 {p['name']} · 메모 {p['note'][:1200]}")
            keywords.append(p["keyword"].casefold())
            recent = project(con,p)["mails"]
            linked.update(r["id"] for r in recent)
            for r in recent[:8]:
                lines.append(f"[#{r['id']}] {r['received']} {r['subject']}")
                if ids is not None:
                    ids.append(r["id"])
        for j in jobs(con,date.today()):
            if j["state"] in ("done","skip"):
                continue
            if (q and q not in f"{j['subject']} {j['line']}".casefold() and j["mid"] not in linked
                    and not any(k in (j['subject'] or "").casefold() for k in keywords)):
                continue
            if ids is not None:
                ids.extend(i for i in (j['mid'],j['evidence']) if i)
            lines.append(f"{'내 약속' if j['kind']=='promise' else '회신 대기'} ({'추정' if j['state']=='new' else '확인됨'}) "
                         f"{j['due'] or '기한 미정'} {j['line']} " + (f"[#{j['mid']}]" if j["mid"] else "")
                         + (f" 후속 메일 후보{ {'other': '(받는 사람이 아닌 다른 담당자)', 'similar': '(제목이 비슷한 답장)'}.get(j.get('evidence_by'), '')} [#{j['evidence']}]" if j["evidence"] else ""))
        return "\n".join(lines)[:10000] or "조건에 맞는 프로젝트나 미결 업무가 없습니다."
