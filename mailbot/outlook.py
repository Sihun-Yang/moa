"""아웃룩(클래식) COM 연결 도우미.

주의: pywin32 는 아웃룩 시간(현지 시각)에 +00:00 표시를 붙여 돌려준다.
읽을 때는 tzinfo 를 떼고, 쓸 때는 반드시 "YYYY-MM-DD HH:MM" 문자열로 넘긴다.
(datetime 그대로 넘기면 9시간 밀린다.)
"""
import os
import re

import pythoncom
import win32com.client

from . import config

PR_MSGID = "http://schemas.microsoft.com/mapi/proptag/0x1035001F"
# 답장이 어느 메일에 대한 것인지 (제목을 바꿔 답해도 이어짐). 표 칸으로 읽어 메일을 열지 않는다.
PR_IN_REPLY_TO = "http://schemas.microsoft.com/mapi/proptag/0x1042001F"
PR_REFERENCES = "http://schemas.microsoft.com/mapi/proptag/0x1039001F"
SENT_NAMES = {"sent", "sent items", "sent messages", "보낸 편지함", "보낸편지함"}
INBOX_NAMES = {"inbox", "받은 편지함", "받은편지함"}
INLINE_IMG = re.compile(r"^image\d{3}\.(png|jpe?g|gif)$", re.I)


def connect():
    pythoncom.CoInitialize()
    app = win32com.client.Dispatch("Outlook.Application")
    return app, app.GetNamespace("MAPI")


def to_local(dt):
    """COM 날짜 → 'YYYY-MM-DD HH:MM:SS' (현지 시각)."""
    if dt is None:
        return None
    try:
        dt = dt.replace(tzinfo=None)
        if dt.year < 1990 or dt.year > 4000:
            return None
        return dt.strftime("%Y-%m-%d %H:%M:%S")
    except Exception:
        return None


def my_addresses(ns):
    out = []
    for acc in ns.Accounts:
        try:
            if acc.SmtpAddress:
                out.append(acc.SmtpAddress.lower())
        except Exception:
            pass
    return out


def server_stores(ns):
    """메일 계정에 연결된 저장소(=회사 서버와 동기화되는 곳)."""
    ids, out = set(), []
    for acc in ns.Accounts:
        try:
            st = acc.DeliveryStore
            if st.StoreID not in ids:
                ids.add(st.StoreID)
                out.append(st)
        except Exception:
            pass
    return out


def find_archive_store(ns, create=False):
    cfg = config.load()
    path = os.path.normcase(os.path.abspath(config.expand(cfg["pst_path"])))
    for st in ns.Stores:
        try:
            fp = st.FilePath
            if fp and os.path.normcase(os.path.abspath(fp)) == path:
                return st
        except Exception:
            pass
    if not create:
        return None
    os.makedirs(os.path.dirname(path), exist_ok=True)
    ns.AddStoreEx(path, 3)  # 3 = 유니코드 PST
    for st in ns.Stores:
        try:
            fp = st.FilePath
            if fp and os.path.normcase(os.path.abspath(fp)) == path:
                try:
                    st.GetRootFolder().Name = cfg["archive_root_name"]
                except Exception:
                    pass
                return st
        except Exception:
            pass
    raise RuntimeError("보관 파일(PST)을 아웃룩에 연결하지 못했습니다: " + path)


def is_excluded(name, cfg):
    if "(이 컴퓨터만 해당)" in name:
        return True
    base = name.strip()
    return any(base == ex or base.startswith(ex) for ex in cfg["exclude_folders"])


def mail_folders(store, cfg):
    """저장소 안의 메일 폴더를 (폴더, '경로') 로 모두 돌려준다."""
    out = []

    def walk(folder, path):
        for sub in folder.Folders:
            try:
                name = sub.Name
                if is_excluded(name, cfg) or sub.DefaultItemType != 0:
                    continue
                p = f"{path}/{name}" if path else name
                out.append((sub, p))
                walk(sub, p)
            except Exception:
                continue

    walk(store.GetRootFolder(), "")
    return out


def folder_kind(path):
    first = path.split("/")[0].strip().lower()
    last = path.split("/")[-1].strip().lower()
    if first in SENT_NAMES or last in SENT_NAMES:
        return "sent"
    return "inbox"


def display_folder_name(path):
    """서버 폴더 경로를 보관 폴더 안에서 쓸 이름으로 (Sent → 보낸 편지함)."""
    parts = path.split("/")
    head = parts[0].strip().lower()
    if head in SENT_NAMES:
        parts[0] = "보낸 편지함"
    elif head in INBOX_NAMES:
        parts[0] = "받은 편지함"
    return parts


def table_rows(folder, extra=()):
    """폴더 목록을 빠르게 훑는다 (항목을 하나씩 열지 않음)."""
    t = folder.GetTable()
    t.Columns.RemoveAll()
    cols = ["EntryID", "ReceivedTime", "Subject", "SenderName", "Size", "MessageClass", PR_MSGID] + list(extra)
    for c in cols:
        t.Columns.Add(c)
    links = 0
    for c in (PR_IN_REPLY_TO, PR_REFERENCES):   # 못 읽는 메일함이어도 목록 읽기는 계속
        try:
            t.Columns.Add(c)
            links += 1
        except Exception:
            break
    base = len(cols)
    while not t.EndOfTable:
        r = t.GetNextRow()
        if r is None:
            break
        v = r.GetValues()
        yield {
            "entry_id": v[0],
            "received": to_local(v[1]),
            "subject": v[2] or "",
            "sender_name": v[3] or "",
            "size": int(v[4] or 0),
            "msg_class": v[5] or "",
            "msgid": (v[6] or "").strip(),
            "reply_to": (v[base] or "").strip() if links > 0 else None,
            "refs": " ".join((v[base + 1] or "").split()) if links > 1 else None,
        }


def read_item(item):
    """메일 하나에서 검색에 쓸 내용을 뽑는다."""
    def g(attr, default=""):
        try:
            v = getattr(item, attr)
            return v if v is not None else default
        except Exception:
            return default

    names = []
    has_attach = 0
    try:
        for a in item.Attachments:
            try:
                n = a.FileName or a.DisplayName or ""
            except Exception:
                n = ""
            if not n:
                continue
            if INLINE_IMG.match(n):
                continue
            names.append(n)
            has_attach = 1
    except Exception:
        pass
    to = g("To")
    cc = g("CC")
    rec = to + (("; 참조: " + cc) if cc else "")
    received = to_local(g("ReceivedTime", None)) or to_local(g("SentOn", None)) or to_local(g("CreationTime", None))
    body = g("Body")
    if len(body) > 120000:
        body = body[:120000]
    return {
        "subject": g("Subject"),
        "sender_name": g("SenderName"),
        "sender_email": g("SenderEmailAddress"),
        "recipients": rec,
        "to_text": to,
        "received": received,
        "size": int(g("Size", 0) or 0),
        "has_attach": has_attach,
        "attach_names": "; ".join(names),
        "body": body,
        "msg_class": g("MessageClass"),
    }


def ensure_path(root, parts):
    f = root
    for p in parts:
        found = None
        for sub in f.Folders:
            if sub.Name == p:
                found = sub
                break
        f = found if found is not None else f.Folders.Add(p)
    return f


def create_appointment(app, title, start, end, location, body, reminder_min, allday=False):
    appt = app.CreateItem(1)
    appt.Subject = title
    if allday:
        appt.AllDayEvent = True
    appt.Start = start  # 'YYYY-MM-DD HH:MM' 문자열
    appt.End = end
    if location:
        appt.Location = location
    appt.Body = body
    appt.ReminderSet = True
    appt.ReminderMinutesBeforeStart = int(reminder_min)
    appt.Categories = "모아"
    appt.Save()
    return appt.EntryID


def open_item(ns, entry_id, store_id):
    item = ns.GetItemFromID(entry_id, store_id)
    item.Display()
