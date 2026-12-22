"""답장 안 한 메일 챙기기.

나에게 직접 온 중요 메일 중 이틀(설정: followup_days)이 지나도록 답장·전달하지 않은 것을 모은다.
- 아웃룩에서 회신/전체회신/전달한 메일은 자동으로 빠진다 (메일의 '마지막 동작' 표시).
- 같은 제목으로 내가 나중에 '그 사람에게' 보낸 메일이 있어도 빠진다 (휴대폰 등 다른 데서 답한 경우).
  제목만 같고 받는 사람이 다르면 빠지지 않는다 — 두 곳에서 같은 제목으로 물었는데 한 곳에만 답한 경우.
- 다른 사람에게 넘겼거나 답장할 필요가 없으면 위젯에서 ✓ 체크 → '처리됨'으로 빠진다.
"""
import datetime
import re
import time

from . import config, index, outlook

LAST_VERB = "http://schemas.microsoft.com/mapi/proptag/0x10810003"   # 102 회신, 103 전체회신, 104 전달
PREFIX = re.compile(r"^\s*((re|fw|fwd|회신|전달|답장)\s*[:：]\s*)+", re.I)

SCHEMA = """CREATE TABLE IF NOT EXISTS followups(
  mail_id INTEGER PRIMARY KEY, status TEXT, at TEXT
)"""


def _db():
    con = index.db()
    con.execute(SCHEMA)
    return con


def norm(subject):
    s = PREFIX.sub("", subject or "")
    return re.sub(r"\s+", "", s).lower()


def _addressed_to(recipients, name, email):
    """보낸 메일의 받는 사람(아웃룩 To·CC 글자)에 이 사람이 들어 있나.
    아웃룩 To 는 대개 표시 이름('홍길동 책임 (기관)')이고, 가끔 주소('a@example.com')다."""
    rec = (recipients or "").lower()
    if not rec:
        return False
    name = (name or "").strip().lower()
    email = (email or "").strip().lower()
    for part in re.split(r"[;\n]", rec):
        addresses = re.findall(r"""[^\s<>,;"']+@[^\s<>,;"']+""", part)
        if addresses:
            if email in addresses:
                return True
            continue
        if len(name) >= 2 and re.search(r"(?<!\w)" + re.escape(name) + r"(?!\w)", part):
            return True
    return False


def _reply_targets(sent, inbox, ns):
    """같은 제목 안에서 원문 번호 우선. 한 회신에 후보가 여럿이면 추정하지 않는다."""
    targets = set()
    for s in sent:
        before = [m for m in inbox if m["received"] < s["received"]]
        if not before:
            continue
        if ns is not None:
            try:
                item = ns.GetItemFromID(s["entry_id"], s["store_id"])
                parent = item.PropertyAccessor.GetProperty("http://schemas.microsoft.com/mapi/proptag/0x1042001F")
            except Exception:
                parent = None
            if isinstance(parent, str) and parent.strip():
                targets.update(m["id"] for m in before if m["msgid"] == parent.strip())
                continue
        for part in (s["recipients"] or "").split(";"):
            matches = [m for m in before if _addressed_to(part, m["sender_name"], m["sender_email"])]
            if len(matches) == 1:
                targets.add(matches[0]["id"])
    return targets


def pending(days=None, lookback=14, check_outlook=True):
    cfg = config.load()
    days = cfg.get("followup_days", 2) if days is None else days
    now = datetime.datetime.now()
    newest = (now - datetime.timedelta(days=days)).strftime("%Y-%m-%d %H:%M:%S")
    oldest = (now - datetime.timedelta(days=lookback)).strftime("%Y-%m-%d %H:%M:%S")
    con = _db()
    mine = [a for a in (index.meta_get(con, "my_addresses") or "").split(";") if a]
    rows = [dict(r) for r in con.execute(
        "SELECT m.id, m.entry_id, m.store_id, m.subject, m.sender_name, m.sender_email, m.received, m.priority, "
        "m.priority_reason FROM mails m LEFT JOIN followups f ON f.mail_id = m.id "
        "WHERE m.folder_kind='inbox' AND m.to_me=1 AND m.priority IN (1,2) AND m.received BETWEEN ? AND ? "
        "AND f.mail_id IS NULL ORDER BY m.received", (oldest, newest))]
    sent = [dict(r) for r in con.execute(
        "SELECT subject, recipients, received, entry_id, store_id FROM mails WHERE folder_kind='sent' AND received >= ?", (oldest,))]
    # 수동 완료·최근 수신 건도 포함해야 그 회신을 다른 문의의 답으로 오인하지 않는다.
    candidates = {norm(r["subject"]): [] for r in rows}
    for m in con.execute("SELECT id,msgid,subject,sender_name,sender_email,received FROM mails "
                         "WHERE folder_kind='inbox' AND received >= ?", (oldest,)):
        key = norm(m["subject"])
        if key in candidates:
            candidates[key].append(m)
    con.close()
    rows = [r for r in rows if (r["sender_email"] or "").lower() not in mine]
    sent_by_subject = {}
    for s in sent:
        k = norm(s["subject"])
        if k:
            sent_by_subject.setdefault(k, []).append(s)
    out = []
    ns = None
    if check_outlook and rows:
        try:
            _, ns = outlook.connect()
        except Exception:
            pass
    replied = set()
    for key, group in candidates.items():
        replied.update(_reply_targets(sent_by_subject.get(key, []), group, ns))
    for r in rows:
        if r["id"] in replied:
            continue
        if ns is not None:
            try:
                verb = ns.GetItemFromID(r["entry_id"], r["store_id"]).PropertyAccessor.GetProperty(LAST_VERB)
                if verb in (102, 103, 104):
                    continue
            except Exception:
                pass
        d = (now - datetime.datetime.strptime(r["received"], "%Y-%m-%d %H:%M:%S")).days
        out.append({"id": r["id"], "subject": r["subject"], "sender_name": r["sender_name"],
                    "received": r["received"], "days": d, "priority": r["priority"],
                    "reason": r["priority_reason"] or ""})
    out.sort(key=lambda x: (x["priority"], x["received"]))
    return out


def mark(mail_id, status="done"):
    con = _db()
    con.execute("INSERT INTO followups(mail_id, status, at) VALUES(?,?,?) ON CONFLICT(mail_id) DO UPDATE SET status=excluded.status, at=excluded.at",
                (int(mail_id), status, time.strftime("%Y-%m-%d %H:%M")))
    con.commit()
    con.close()
    return True


def unmark(mail_id):
    con = _db()
    con.execute("DELETE FROM followups WHERE mail_id=?", (int(mail_id),))
    con.commit()
    con.close()
    return True
