"""주소록: 주고받은 메일에서 이름·메일 주소를 자동으로 모은다.

- 보낸 사람(색인에 이미 있음) + 받는 사람·참조(아웃룩에서 주소를 읽음)
- 이름 일부만 쳐도 찾기 (회사 사람 먼저, 자주 주고받은 사람 먼저)
"""
import re
import time

from . import config, index, outlook

SCHEMA = """CREATE TABLE IF NOT EXISTS contacts(
  email TEXT PRIMARY KEY, name TEXT, names TEXT, company TEXT, n_from INTEGER DEFAULT 0, n_to INTEGER DEFAULT 0,
  last TEXT, internal INTEGER DEFAULT 0
)"""

PR_SMTP = "http://schemas.microsoft.com/mapi/proptag/0x39FE001F"
BAD_NAME = re.compile(r"@|^'|'$|^\"|\"$")
SKIP = re.compile(r"(no-?reply|noreply|mailer-daemon|postmaster|notification|newsletter|bounce|webmaster)", re.I)


def _db():
    con = index.db()
    con.execute(SCHEMA)
    return con


def _clean_name(name, email):
    n = (name or "").strip().strip("'\"").strip()
    if not n or "@" in n or n.lower() == email:
        return ""
    return re.sub(r"\s+", " ", n)[:60]


def _add(con, email, name, kind, when, my_domain):
    email = (email or "").strip().lower()
    if "@" not in email or SKIP.search(email) or len(email) > 120:
        return
    name = _clean_name(name, email)
    r = con.execute("SELECT name, names, n_from, n_to, last FROM contacts WHERE email=?", (email,)).fetchone()
    internal = 1 if my_domain and email.endswith("@" + my_domain) else 0
    if r is None:
        con.execute("INSERT INTO contacts(email, name, names, company, n_from, n_to, last, internal) VALUES(?,?,?,?,?,?,?,?)",
                    (email, name, name, email.split("@")[-1], 0 if kind == "to" else 1, 1 if kind == "to" else 0, when or "", internal))
        return
    names = [x for x in (r["names"] or "").split("|") if x]
    if name and name not in names:
        names.append(name)
    # 표시 이름: 한글 이름이 있으면 우선, 아니면 가장 최근 것
    best = r["name"] or name
    if name and (not best or (re.search(r"[가-힣]", name) and not re.search(r"[가-힣]", best))):
        best = name
    con.execute("UPDATE contacts SET name=?, names=?, n_from=n_from+?, n_to=n_to+?, last=MAX(last, ?) WHERE email=?",
                (best, "|".join(names[:6]), 0 if kind == "to" else 1, 1 if kind == "to" else 0, when or "", email))


def build(progress=None, full=False):
    """새로 들어온 메일만 주소록에 반영 (처음에는 전체)."""
    con = _db()
    mine = [a for a in (index.meta_get(con, "my_addresses") or "").split(";") if a]
    my_domain = mine[0].split("@")[-1] if mine else ""
    last_id = 0 if full else int(index.meta_get(con, "contacts_last_id") or 0)
    if full:
        con.execute("DELETE FROM contacts")
    rows = [dict(r) for r in con.execute(
        "SELECT id, entry_id, store_id, folder_kind, sender_name, sender_email, received FROM mails WHERE id > ? ORDER BY id", (last_id,))]
    if not rows:
        con.close()
        return 0
    _, ns = outlook.connect()
    t0 = time.time()
    for i, m in enumerate(rows, 1):
        if m["sender_email"] and m["sender_email"].lower() not in mine:
            _add(con, m["sender_email"], m["sender_name"], "from", m["received"], my_domain)
        try:
            item = ns.GetItemFromID(m["entry_id"], m["store_id"])
            for rc in item.Recipients:
                addr = ""
                try:
                    addr = rc.Address or ""
                    if "@" not in addr:
                        addr = rc.PropertyAccessor.GetProperty(PR_SMTP)
                except Exception:
                    pass
                if addr and addr.lower() not in mine:
                    _add(con, addr, rc.Name, "to" if m["folder_kind"] == "sent" else "cc", m["received"], my_domain)
        except Exception:
            pass
        if i % 100 == 0:
            con.commit()
            if progress:
                progress(f"주소록 만드는 중… {i}/{len(rows)}")
    index.meta_set(con, "contacts_last_id", rows[-1]["id"])
    con.commit()
    n = con.execute("SELECT COUNT(*) FROM contacts").fetchone()[0]
    con.close()
    config.log(f"주소록 갱신: 메일 {len(rows)}통 반영, 연락처 {n}명 ({time.time() - t0:.0f}초)")
    return len(rows)


def find(q, limit=8):
    q = (q or "").strip().lower()
    if not q:
        return []
    con = _db()
    like = f"%{q}%"
    rows = [dict(r) for r in con.execute(
        "SELECT email, name, names, company, n_from, n_to, last, internal FROM contacts "
        "WHERE lower(names) LIKE ? OR email LIKE ? OR company LIKE ? "
        "ORDER BY (lower(name) = ?) DESC, (lower(name) LIKE ?) DESC, internal DESC, (n_from + n_to*2) DESC, last DESC LIMIT ?",
        (like, like, like, q, q + "%", limit))]
    con.close()
    for r in rows:
        r["count"] = r.pop("n_from") + r.pop("n_to")
        r.pop("names")
    return rows


def listing(sort="freq"):
    """주소록 전체 (검색어 없이 둘러보기). sort: freq(주고받은 메일 많은 순) | name(가나다) | recent(최근 순)."""
    order = {"name": "(name IS NULL OR name='') , lower(coalesce(nullif(name,''), email))",
             "recent": "last DESC"}.get(sort, "(n_from + n_to) DESC, last DESC")
    con = _db()
    rows = [dict(r) for r in con.execute(
        f"SELECT email, name, company, n_from, n_to, last, internal FROM contacts ORDER BY {order}")]
    con.close()
    for r in rows:
        r["count"] = r.pop("n_from") + r.pop("n_to")
    return rows


def count():
    con = _db()
    n = con.execute("SELECT COUNT(*) FROM contacts").fetchone()[0]
    con.close()
    return n


# ───────────────────────── 아웃룩 연락처로 보내기 ─────────────────────────

OL_FOLDER = "모아 주소록"


def _ol_folder(ns):
    base = ns.GetDefaultFolder(10)   # 연락처
    for f in base.Folders:   # IMAP 계정은 이름 뒤에 '(이 컴퓨터만 해당)'이 붙는다
        if f.Name == OL_FOLDER or f.Name.startswith(OL_FOLDER + "("):
            try:
                if not f.ShowAsOutlookAB:
                    f.ShowAsOutlookAB = True
            except Exception:
                pass
            return f
    f = base.Folders.Add(OL_FOLDER, 10)
    try:
        f.ShowAsOutlookAB = True   # 받는 사람 칸·주소록에서 찾을 수 있게
    except Exception:
        pass
    return f


def sync_outlook(progress=None):
    """아직 아웃룩에 없는 연락처를 '연락처 > 모아 주소록' 폴더에 추가 (이미 있는 건 건드리지 않음)."""
    if not config.load().get("outlook_contacts_sync", True):
        return 0
    con = _db()
    cols = [r[1] for r in con.execute("PRAGMA table_info(contacts)")]
    if "outlook_id" not in cols:
        con.execute("ALTER TABLE contacts ADD COLUMN outlook_id TEXT")
    rows = [dict(r) for r in con.execute("SELECT email, name, company, internal FROM contacts WHERE outlook_id IS NULL OR outlook_id=''")]
    if not rows:
        con.close()
        return 0
    _, ns = outlook.connect()
    folder = _ol_folder(ns)
    have = set()
    for it in folder.Items:   # 손으로 넣어 둔 같은 주소는 다시 만들지 않음
        try:
            have.add((it.Email1Address or "").lower())
        except Exception:
            pass
    n = 0
    for i, r in enumerate(rows, 1):
        try:
            if r["email"] in have:
                con.execute("UPDATE contacts SET outlook_id='exists' WHERE email=?", (r["email"],))
                continue
            c = folder.Items.Add(2)   # olContactItem
            name = r["name"] or r["email"].split("@")[0]
            c.FullName = name
            c.FileAs = name
            c.Email1Address = r["email"]
            c.Email1DisplayName = f"{name} ({r['email']})" if r["name"] else r["email"]
            c.CompanyName = r["company"] or ""
            c.Categories = "모아"
            c.Save()
            con.execute("UPDATE contacts SET outlook_id=? WHERE email=?", (c.EntryID, r["email"]))
            n += 1
        except Exception as e:
            config.log(f"아웃룩 연락처 추가 실패 {r['email']}: {e}")
        if i % 50 == 0:
            con.commit()
            if progress:
                progress(f"아웃룩 연락처에 넣는 중… {i}/{len(rows)}")
    con.commit()
    con.close()
    if n:
        config.log(f"아웃룩 연락처 '{OL_FOLDER}'에 {n}명 추가")
    return n
