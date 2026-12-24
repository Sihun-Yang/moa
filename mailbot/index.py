"""메일 색인(SQLite) 과 검색 엔진.

- 서버 메일과 PC 보관 파일(PST)을 모두 색인한다.
- 3글자 이상 단어는 전문 검색(FTS5 trigram), 2글자 이하(예: '회의', '견적')는 직접 비교.
"""
import hashlib
import os
import re
import sqlite3
import time

from . import config, outlook

SCHEMA = """
CREATE TABLE IF NOT EXISTS mails(
  id INTEGER PRIMARY KEY,
  msgid TEXT UNIQUE,
  entry_id TEXT, store_id TEXT, folder_path TEXT, folder_kind TEXT, on_server INTEGER,
  subject TEXT, sender_name TEXT, sender_email TEXT, recipients TEXT, to_me INTEGER,
  received TEXT, size INTEGER, has_attach INTEGER, attach_names TEXT, body TEXT, msg_class TEXT,
  priority INTEGER, priority_reason TEXT, triaged INTEGER DEFAULT 0, scan_id INTEGER
);
CREATE INDEX IF NOT EXISTS ix_received ON mails(received);
CREATE INDEX IF NOT EXISTS ix_entry ON mails(entry_id);
CREATE VIRTUAL TABLE IF NOT EXISTS mails_fts USING fts5(
  subject, sender_name, sender_email, recipients, attach_names, body,
  content='mails', content_rowid='id', tokenize='trigram'
);
CREATE TRIGGER IF NOT EXISTS mails_ai AFTER INSERT ON mails BEGIN
  INSERT INTO mails_fts(rowid, subject, sender_name, sender_email, recipients, attach_names, body)
  VALUES (new.id, new.subject, new.sender_name, new.sender_email, new.recipients, new.attach_names, new.body);
END;
CREATE TRIGGER IF NOT EXISTS mails_ad AFTER DELETE ON mails BEGIN
  INSERT INTO mails_fts(mails_fts, rowid, subject, sender_name, sender_email, recipients, attach_names, body)
  VALUES ('delete', old.id, old.subject, old.sender_name, old.sender_email, old.recipients, old.attach_names, old.body);
END;
CREATE TRIGGER IF NOT EXISTS mails_au AFTER UPDATE OF subject, sender_name, sender_email, recipients, attach_names, body ON mails BEGIN
  INSERT INTO mails_fts(mails_fts, rowid, subject, sender_name, sender_email, recipients, attach_names, body)
  VALUES ('delete', old.id, old.subject, old.sender_name, old.sender_email, old.recipients, old.attach_names, old.body);
  INSERT INTO mails_fts(rowid, subject, sender_name, sender_email, recipients, attach_names, body)
  VALUES (new.id, new.subject, new.sender_name, new.sender_email, new.recipients, new.attach_names, new.body);
END;
CREATE TABLE IF NOT EXISTS meetings(
  id INTEGER PRIMARY KEY, msgid TEXT UNIQUE, mail_id INTEGER, title TEXT, start TEXT, end TEXT,
  location TEXT, status TEXT, created TEXT
);
CREATE TABLE IF NOT EXISTS meta(k TEXT PRIMARY KEY, v TEXT);
CREATE TABLE IF NOT EXISTS drafts(mail_id INTEGER PRIMARY KEY, draft TEXT, created TEXT);
"""
_migrated = [False]


def db():
    con = sqlite3.connect(config.DB_PATH, timeout=30)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA journal_mode=WAL")
    con.executescript(SCHEMA)
    if not _migrated[0]:   # 분류 칸 (고객·견적 / 과제·기관 / 사내 / 공지·광고 / 기타)
        cols = {r[1] for r in con.execute("PRAGMA table_info(mails)")}
        if "category" not in cols:
            con.execute("ALTER TABLE mails ADD COLUMN category TEXT")
            con.commit()
        if "reply_to" not in cols:   # 답장 연결: In-Reply-To, References (다음 색인 때 표에서 채움)
            con.execute("ALTER TABLE mails ADD COLUMN reply_to TEXT")
            con.execute("ALTER TABLE mails ADD COLUMN refs TEXT")
            con.commit()
        if "triage_tries" not in cols:   # AI 중요도 판단에서 몇 번 빠졌는지 (assistant.TRIAGE_TRIES)
            con.execute("ALTER TABLE mails ADD COLUMN triage_tries INTEGER DEFAULT 0")
            con.commit()
        _migrated[0] = True
    return con


def meta_get(con, k, default=None):
    r = con.execute("SELECT v FROM meta WHERE k=?", (k,)).fetchone()
    return r[0] if r else default


def meta_set(con, k, v):
    con.execute("INSERT INTO meta(k,v) VALUES(?,?) ON CONFLICT(k) DO UPDATE SET v=excluded.v", (k, str(v)))
    con.commit()


def my_names(con):
    """내가 보낸 메일의 보낸사람 이름 (가장 많이 쓴 것)."""
    r = con.execute("SELECT sender_name, COUNT(*) n FROM mails WHERE folder_kind='sent' AND sender_name<>'' "
                    "GROUP BY sender_name ORDER BY n DESC LIMIT 1").fetchone()
    return [r[0].lower()] if r and r[1] >= 3 else []


def fix_to_me(con):
    """받는 사람(참조 제외)에 내 주소나 이름이 있으면 to_me=1."""
    mine = [a for a in (meta_get(con, "my_addresses") or "").split(";") if a] + my_names(con)
    n = 0
    for r in con.execute("SELECT id, recipients, to_me FROM mails WHERE folder_kind='inbox'").fetchall():
        to = (r["recipients"] or "").split("참조:")[0].lower()
        names = [x.strip() for x in to.split(";")]
        v = 1 if any(a and (a in to if "@" in a else a in names) for a in mine) else 0
        if v != r["to_me"]:
            con.execute("UPDATE mails SET to_me=? WHERE id=?", (v, r["id"]))
            n += 1
    con.commit()
    return n


def _key(row):
    if row["msgid"]:
        return row["msgid"]
    raw = f"{row['subject']}|{row['received']}|{row['sender_name']}"
    return "h:" + hashlib.sha1(raw.encode("utf-8")).hexdigest()


# ───────────────────────── 색인 ─────────────────────────

class _ScanLock:
    """색인은 한 번에 하나만 (위젯·예약 작업·화면 버튼이 겹치면 서로 상대가 본 메일을 '지워진 메일'로 오해해 지웠음)."""
    def __enter__(self):
        import msvcrt
        self.f = open(os.path.join(config.DATA_DIR, "scan.lock"), "a+")
        deadline = time.time() + 900
        while True:
            try:
                self.f.seek(0)
                msvcrt.locking(self.f.fileno(), msvcrt.LK_NBLCK, 1)
                return self
            except OSError:
                if time.time() > deadline:
                    self.f.close()
                    raise RuntimeError("다른 색인이 너무 오래 걸려요")
                time.sleep(1)

    def __exit__(self, *a):
        import msvcrt
        try:
            self.f.seek(0)
            msvcrt.locking(self.f.fileno(), msvcrt.LK_UNLCK, 1)
        finally:
            self.f.close()


def scan(progress=None):
    """아웃룩 전체(서버 + 보관 파일)를 훑어 새 메일만 읽어 들인다."""
    with _ScanLock():
        return _scan(progress)


_last_sync = [0.0]


def _sync(ns, wait=12):
    """아웃룩이 서버에서 새 메일을 받아 오게 한다 (자동 보내기/받기가 멈춰 있어도). 1분에 한 번까지."""
    if time.time() - _last_sync[0] < 60:
        return
    _last_sync[0] = time.time()
    try:
        inbox = ns.GetDefaultFolder(6)
        before = inbox.Items.Count
        ns.SendAndReceive(False)
        for _ in range(wait):   # 받아 오는 동안 조금 기다린다 (새 메일이 생기면 바로 진행)
            time.sleep(1)
            if inbox.Items.Count != before:
                time.sleep(2)
                break
    except Exception as e:
        config.log(f"아웃룩 보내기/받기 실패: {e}")


def _scan(progress=None):
    cfg = config.load()
    app, ns = outlook.connect()
    if progress:
        progress("아웃룩에서 새 메일 받아 오는 중…")
    _sync(ns)
    con = db()
    mine = outlook.my_addresses(ns)
    meta_set(con, "my_addresses", ";".join(mine))
    mine = mine + my_names(con)   # 받는 사람이 이름으로만 적힌 메일도 '나에게 온 메일'로
    scan_id = int(time.time())
    stores = [(st, 1) for st in outlook.server_stores(ns)]
    arc = outlook.find_archive_store(ns)
    if arc is not None:
        stores.append((arc, 0))

    known = {r["msgid"]: (r["id"], r["entry_id"], r["folder_path"]) for r in con.execute("SELECT id,msgid,entry_id,folder_path FROM mails")}
    unlinked = {r["id"] for r in con.execute("SELECT id FROM mails WHERE reply_to IS NULL")}
    # 메일 번호는 다시 쓰지 않는다. (가장 새 메일이 지워진 뒤 온 메일이 같은 번호를 받으면, 그 번호에 달린 답장 초안·할 일이 엉뚱한 메일에 붙는다.)
    top = con.execute("SELECT COALESCE(MAX(id), 0) FROM mails").fetchone()[0]
    high = max(top, int(meta_get(con, "mail_id_max", 0) or 0))
    meta_set(con, "mail_id_max", high)
    force_id = high + 1 if top < high else None
    added = moved = 0
    seen = set()
    errors = []
    scanned_stores = []
    for st, on_server in stores:
        sid = st.StoreID
        store_ok = True
        prefix = "" if on_server else cfg["archive_root_name"] + "/"
        for folder, path in outlook.mail_folders(st, cfg):
            fpath = prefix + path
            kind = outlook.folder_kind(path if on_server else "/".join(path.split("/")[1:]) or path)
            try:
                rows = list(outlook.table_rows(folder))
            except Exception as e:
                errors.append(f"{fpath}: {e}")
                store_ok = False
                continue
            for i, row in enumerate(rows):
                k = _key(row)
                if k in seen:      # 같은 메일이 두 폴더에 있으면 처음 본 곳만
                    continue
                seen.add(k)
                if k in known:
                    mid, eid, fp = known[k]
                    if eid != row["entry_id"] or fp != fpath:
                        con.execute("UPDATE mails SET entry_id=?, store_id=?, folder_path=?, folder_kind=?, on_server=?, scan_id=? WHERE id=?",
                                    (row["entry_id"], sid, fpath, kind, on_server, scan_id, mid))
                        moved += 1
                    else:
                        con.execute("UPDATE mails SET scan_id=? WHERE id=?", (scan_id, mid))
                    if mid in unlinked and row.get("reply_to") is not None:   # 예전에 색인한 메일도 답장 연결 채우기
                        con.execute("UPDATE mails SET reply_to=?, refs=? WHERE id=?", (row["reply_to"], row["refs"] or "", mid))
                        unlinked.discard(mid)
                    continue
                try:
                    item = ns.GetItemFromID(row["entry_id"], sid)
                    d = outlook.read_item(item)
                except Exception as e:
                    errors.append(f"{fpath} 메일 읽기 실패: {e}")
                    continue
                to_l = (d["to_text"] or "").lower()
                to_me = 1 if any(a and (a in to_l if "@" in a else a in [x.strip() for x in to_l.split(";")]) for a in mine) else 0
                cur = con.execute(
                    """INSERT INTO mails(id, msgid, entry_id, store_id, folder_path, folder_kind, on_server, subject, sender_name,
                       sender_email, recipients, to_me, received, size, has_attach, attach_names, body, msg_class, scan_id,
                       reply_to, refs)
                       VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                    (force_id, k, row["entry_id"], sid, fpath, kind, on_server, d["subject"], d["sender_name"], d["sender_email"],
                     d["recipients"], to_me, d["received"] or row["received"], d["size"] or row["size"], d["has_attach"],
                     d["attach_names"], d["body"], d["msg_class"], scan_id, row.get("reply_to"), row.get("refs")))
                force_id = None   # 한 번 건너뛰면 그 뒤로는 저절로 이어진다
                known[k] = (cur.lastrowid, row["entry_id"], fpath)
                added += 1
                if added % 50 == 0:
                    con.commit()
                    if progress:
                        progress(f"새 메일 {added}통 읽는 중… ({fpath})")
            con.commit()
        if store_ok:
            scanned_stores.append(sid)

    removed = 0
    if scanned_stores and not errors:
        q = ",".join("?" * len(scanned_stores))
        cond = f"store_id IN ({q}) AND (scan_id IS NULL OR scan_id != ?)"
        gone = con.execute(f"SELECT COUNT(*) FROM mails WHERE {cond}", (*scanned_stores, scan_id)).fetchone()[0]
        allc = con.execute(f"SELECT COUNT(*) FROM mails WHERE store_id IN ({q})", scanned_stores).fetchone()[0]
        if gone > 30 and gone > allc * 0.05:   # 한꺼번에 많이 사라졌다면 아웃룩이 일부만 보여 준 것일 수 있음 → 지우지 않음
            config.log(f"색인: 메일 {gone}통이 안 보였지만 한꺼번에 너무 많아 지우지 않았어요 (아웃룩이 바쁜 중일 수 있음)")
        else:
            removed = con.execute(f"DELETE FROM mails WHERE {cond}", (*scanned_stores, scan_id)).rowcount
            if removed:   # 없어진 메일에 써 둔 답장 초안도 치운다
                con.execute("DELETE FROM drafts WHERE mail_id NOT IN (SELECT id FROM mails)")
    con.commit()
    total = con.execute("SELECT COUNT(*) FROM mails").fetchone()[0]
    meta_set(con, "last_scan", time.strftime("%Y-%m-%d %H:%M:%S"))
    con.close()
    msg = f"색인 완료: 새 메일 {added}통, 위치 바뀐 메일 {moved}통, 지워진 메일 {removed}통 정리, 전체 {total}통"
    if errors:
        msg += f" (문제 {len(errors)}건: {errors[0]})"
    config.log(msg)
    return {"added": added, "moved": moved, "removed": removed, "total": total, "errors": errors[:10], "message": msg}


# ───────────────────────── 검색 ─────────────────────────

TOKEN = re.compile(r'"([^"]+)"|(\S+)')


def split_terms(q):
    out = []
    for a, b in TOKEN.findall(q or ""):
        t = (a or b).strip()
        if t:
            out.append(t)
    return out


def _term_clause(term):
    """단어 하나에 대한 SQL 조건."""
    t = term.lower()
    if len(t) >= 3:
        return "m.id IN (SELECT rowid FROM mails_fts WHERE mails_fts MATCH ?)", ['"' + t.replace('"', '""') + '"']
    cols = ["subject", "sender_name", "sender_email", "recipients", "attach_names", "body"]
    return "(" + " OR ".join(f"instr(lower(coalesce(m.{c},'')), ?) > 0" for c in cols) + ")", [t] * len(cols)


def search(q="", any_terms=None, sender=None, recipient=None, date_from=None, date_to=None,
           has_attach=None, folder=None, location=None, limit=200):
    where, args = [], []
    terms = split_terms(q)
    for t in terms:
        c, a = _term_clause(t)
        where.append(c)
        args += a
    any_terms = [t for t in (any_terms or []) if t and t.strip()]
    if any_terms:
        parts = []
        for t in any_terms:
            c, a = _term_clause(t.strip())
            parts.append(c)
            args += a
        where.append("(" + " OR ".join(parts) + ")")
    if sender:
        where.append("(instr(lower(coalesce(m.sender_name,'')), ?) > 0 OR instr(lower(coalesce(m.sender_email,'')), ?) > 0)")
        args += [sender.lower(), sender.lower()]
    if recipient:
        where.append("instr(lower(coalesce(m.recipients,'')), ?) > 0")
        args.append(recipient.lower())
    if date_from:
        where.append("m.received >= ?")
        args.append(date_from[:10] + " 00:00:00")
    if date_to:
        where.append("m.received <= ?")
        args.append(date_to[:10] + " 23:59:59")
    if has_attach:
        where.append("m.has_attach = 1")
    if folder in ("inbox", "sent"):
        where.append("m.folder_kind = ?")
        args.append(folder)
    if location == "server":
        where.append("m.on_server = 1")
    elif location == "archive":
        where.append("m.on_server = 0")
    sql = ("SELECT m.id, m.subject, m.sender_name, m.sender_email, m.recipients, m.received, m.folder_path, m.folder_kind, "
           "m.on_server, m.has_attach, m.attach_names, m.size, m.priority, m.priority_reason, m.category, "
           "EXISTS(SELECT 1 FROM drafts d WHERE d.mail_id=m.id) AS has_draft, substr(m.body,1,20000) AS body "
           "FROM mails m" + (" WHERE " + " AND ".join(where) if where else "") +
           " ORDER BY m.received DESC LIMIT ?")
    args.append(int(limit))
    con = db()
    rows = [dict(r) for r in con.execute(sql, args)]
    total = con.execute("SELECT COUNT(*) FROM mails m" + (" WHERE " + " AND ".join(where) if where else ""), args[:-1]).fetchone()[0]
    con.close()
    hl = terms + any_terms
    for r in rows:
        r["snippet"] = make_snippet(r.pop("body") or "", hl)
    return {"total": total, "results": rows, "terms": hl}


def make_snippet(body, terms, width=90):
    text = re.sub(r"\s+", " ", body).strip()
    low = text.lower()
    best = -1
    for t in terms:
        i = low.find(t.lower())
        if i >= 0 and (best < 0 or i < best):
            best = i
    if best < 0:
        return text[:width * 2]
    s = max(0, best - width)
    return ("…" if s else "") + text[s:best + width] + ("…" if best + width < len(text) else "")


def get_mail(mail_id):
    con = db()
    r = con.execute("SELECT m.*, d.draft AS draft FROM mails m LEFT JOIN drafts d ON d.mail_id=m.id WHERE m.id=?", (mail_id,)).fetchone()
    con.close()
    return dict(r) if r else None


def stats():
    con = db()
    r = con.execute("""SELECT COUNT(*) AS total, SUM(on_server) AS server, SUM(CASE WHEN on_server=0 THEN 1 ELSE 0 END) AS archived,
                       MIN(received) AS oldest, MAX(received) AS newest FROM mails""").fetchone()
    out = dict(r)
    out["last_scan"] = meta_get(con, "last_scan")
    out["last_archive"] = meta_get(con, "last_archive")
    out["last_check"] = meta_get(con, "last_check")
    con.close()
    return out
